-- Build the tables the dashboard reads, out of CMHC's star schema.
--
-- A "star schema" means one big table of things that happened
-- (fact_housing_activity: 311,118 rows) surrounded by small tables that
-- describe them (which month, which place, which stage of construction).
--
--
-- THREE TRAPS IN THIS DATA, AND HOW EACH IS HANDLED
--
-- 1. THE SAME UNITS APPEAR SEVERAL TIMES, BROKEN DOWN DIFFERENT WAYS
--    The fact table holds a row per dwelling type AND a "Total units" row;
--    two different coverages; each province AND a "Canada" row that sums
--    them. A plain SUM(units) counts everything two or three times over.
--    Handled by always filtering to ONE level of each:
--      dwelling_type.is_total   the total row only, never the parts
--      coverage                 pick one, never both
--      geography                Canada, or provinces, or CMAs - never mixed
--    This never errors. It just silently doubles your numbers.
--
-- 2. SOME GEOGRAPHY ROWS ARE THEMSELVES TOTALS
--    Of the 64 CMA rows, one is an aggregate of the others. Summing all 64
--    counts those homes twice. Handled with `NOT g.is_aggregate`.
--    Getting this right is what makes the number below match CMHC's own
--    published figure exactly (356,751 under construction, June 2026).
--
-- 3. STOCKS AND FLOWS ARE NOT THE SAME KIND OF NUMBER
--    "Starts" and "completions" are FLOWS - things that happened during a
--    month - so adding up 12 months is meaningful.
--    "Under construction" is a STOCK - how many are in progress right now.
--    Adding up 12 months of it counts the same house 12 times. (First
--    attempt at this file did exactly that and produced 4.4 million homes
--    under construction instead of 356,751.)
--    Handled by only ever taking the LATEST value of a stock.


-- ---------------------------------------------------------------------------
-- National picture: one row per month, towns of 10,000 and over.
--
-- Only starts and completions live here. "Under construction" is deliberately
-- absent: at this coverage that series stops in June 2002, so showing it as a
-- current figure would be showing a number that's 24 years out of date. The
-- metro table below has a version that's actually current.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE national_monthly AS
SELECT
    d.date_key,
    d.year_month,
    d.date  AS month_start,
    d.year,
    SUM(CASE WHEN s.stage_short = 'Starts'      THEN f.units END) AS starts,
    SUM(CASE WHEN s.stage_short = 'Completions' THEN f.units END) AS completions
FROM fact_housing_activity   f
JOIN dim_date                d USING (date_key)
JOIN dim_geography           g USING (geography_key)
JOIN dim_construction_stage  s USING (stage_key)
JOIN dim_dwelling_type       t USING (dwelling_type_key)
JOIN dim_coverage            c USING (coverage_key)
WHERE g.geo_name = 'Canada'
  AND t.is_total
  AND c.is_default            -- towns of 10,000+, not the metro-only view
GROUP BY 1, 2, 3, 4
ORDER BY 1;


-- ---------------------------------------------------------------------------
-- The building pipeline across big metro areas, where all three stages run
-- right up to the present.
--
-- "Backlog months" is the interesting number: at the rate we are currently
-- finishing homes, how many months would it take to finish everything that
-- is under construction right now? It has roughly doubled since 2015.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE metro_pipeline AS
WITH monthly AS (
    SELECT
        d.date_key,
        d.year_month,
        d.year,
        SUM(CASE WHEN s.stage_short = 'Starts'             THEN f.units END) AS starts,
        SUM(CASE WHEN s.stage_short = 'Completions'        THEN f.units END) AS completions,
        SUM(CASE WHEN s.stage_short = 'Under construction' THEN f.units END) AS under_construction
    FROM fact_housing_activity   f
    JOIN dim_date                d USING (date_key)
    JOIN dim_geography           g USING (geography_key)
    JOIN dim_construction_stage  s USING (stage_key)
    JOIN dim_dwelling_type       t USING (dwelling_type_key)
    JOIN dim_coverage            c USING (coverage_key)
    WHERE c.coverage_name = 'Big metro areas only'
      AND t.is_total
      AND g.geo_level = 'CMA'
      AND NOT g.is_aggregate    -- trap 2: one CMA row is a total of the others
    GROUP BY 1, 2, 3
)
SELECT
    date_key,
    year_month,
    year,
    starts,
    completions,
    under_construction,         -- a stock: never summed, only ever the latest
    -- A rolling 12-month total is only meaningful once 12 months exist.
    -- For the first 11 rows the window is short, so the "12-month" figure is
    -- really a 1- or 2-month figure - which made backlog_months come out at
    -- 98 for January 1990. We blank those rows instead of publishing them.
    CASE WHEN COUNT(*) OVER (ORDER BY date_key ROWS BETWEEN 11 PRECEDING AND CURRENT ROW) = 12
         THEN SUM(starts) OVER (ORDER BY date_key ROWS BETWEEN 11 PRECEDING AND CURRENT ROW)
    END AS starts_12m,

    CASE WHEN COUNT(*) OVER (ORDER BY date_key ROWS BETWEEN 11 PRECEDING AND CURRENT ROW) = 12
         THEN SUM(completions) OVER (ORDER BY date_key ROWS BETWEEN 11 PRECEDING AND CURRENT ROW)
    END AS completions_12m,

    CASE WHEN COUNT(*) OVER (ORDER BY date_key ROWS BETWEEN 11 PRECEDING AND CURRENT ROW) = 12
         THEN ROUND(
             under_construction
             / NULLIF(SUM(completions) OVER (
                   ORDER BY date_key ROWS BETWEEN 11 PRECEDING AND CURRENT ROW) / 12.0, 0)
         , 1)
    END AS backlog_months
FROM monthly
ORDER BY date_key;


-- ---------------------------------------------------------------------------
-- Housing starts per province, most recent 12 months vs the 12 before.
--
-- The window comes from the newest month IN THE DATA, not from today's date,
-- so re-running next week gives the same answer instead of quietly sliding.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE province_recent AS
WITH bounds AS (
    SELECT
        max(date_key)          AS newest,
        max(date_key) - 10000  AS one_year_ago,   -- date_key is 20260601
        max(date_key) - 20000  AS two_years_ago
    FROM national_monthly
    WHERE starts IS NOT NULL
),
per_province AS (
    SELECT
        g.province_name,
        CASE
            WHEN d.date_key > b.one_year_ago  THEN 'recent'
            WHEN d.date_key > b.two_years_ago THEN 'previous'
        END AS period,
        f.units
    FROM fact_housing_activity   f
    JOIN dim_date                d USING (date_key)
    JOIN dim_geography           g USING (geography_key)
    JOIN dim_construction_stage  s USING (stage_key)
    JOIN dim_dwelling_type       t USING (dwelling_type_key)
    JOIN dim_coverage            c USING (coverage_key)
    CROSS JOIN bounds b
    WHERE g.geo_level = 'Province'
      AND NOT g.is_aggregate
      AND s.stage_short = 'Starts'
      AND t.is_total
      AND c.is_default
      AND d.date_key > b.two_years_ago
)
SELECT
    province_name,
    SUM(CASE WHEN period = 'recent'   THEN units ELSE 0 END) AS starts_12m,
    SUM(CASE WHEN period = 'previous' THEN units ELSE 0 END) AS starts_prev_12m,
    ROUND(
        100.0 * (SUM(CASE WHEN period = 'recent'   THEN units ELSE 0 END)
               - SUM(CASE WHEN period = 'previous' THEN units ELSE 0 END))
        / NULLIF(SUM(CASE WHEN period = 'previous' THEN units ELSE 0 END), 0)
    , 1) AS change_pct
FROM per_province
WHERE period IS NOT NULL AND province_name IS NOT NULL
GROUP BY 1
ORDER BY starts_12m DESC;


-- ---------------------------------------------------------------------------
-- Mortgage arrears nationally: what share of mortgages are 90+ days behind.
-- Slow-moving, and a good early warning sign for housing stress.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE arrears_monthly AS
SELECT
    d.date_key,
    d.year_month,
    d.year,
    a.total_mortgages,
    a.mortgages_in_arrears,
    a.arrears_rate
FROM fact_mortgage_arrears a
JOIN dim_date              d USING (date_key)
JOIN dim_arrears_region    r USING (arrears_region_key)
WHERE r.is_national
  AND NOT a.is_hidden       -- some regions are suppressed for privacy
ORDER BY 1;


-- ---------------------------------------------------------------------------
-- A summary of the CMHC project's OWN checks, so this dashboard reports on
-- the health of the pipeline feeding it, not just on housing.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE upstream_checks AS
SELECT
    check_name,
    count(*)                                AS checks_run,
    sum(CASE WHEN passed THEN 0 ELSE 1 END) AS checks_failed,
    max(checked_at)                         AS last_checked
FROM check_results
GROUP BY 1
ORDER BY checks_run DESC;
