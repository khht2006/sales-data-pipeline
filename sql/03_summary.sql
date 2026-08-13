-- Step 3: the summary tables the dashboard shows.

-- ---- One row per day ----------------------------------------------------
DROP TABLE IF EXISTS daily_sales;

CREATE TABLE daily_sales AS
SELECT
    order_date,
    COUNT(DISTINCT CASE WHEN counts_in_totals THEN order_id END) AS orders,
    SUM(CASE WHEN counts_in_totals THEN quantity ELSE 0 END)     AS items_sold,
    ROUND(SUM(CASE WHEN counts_in_totals THEN total_usd ELSE 0 END), 2)  AS revenue_usd,
    ROUND(SUM(CASE WHEN counts_in_totals THEN profit_usd ELSE 0 END), 2) AS profit_usd,

    -- Show what we left out, right next to what we counted. If someone
    -- compares our number to the source system and it's off, this explains
    -- why instead of starting an argument.
    SUM(CASE WHEN counts_in_totals THEN 0 ELSE 1 END) AS rows_skipped
FROM sales
GROUP BY order_date
ORDER BY order_date;


-- ---- One row per category -----------------------------------------------
DROP TABLE IF EXISTS category_sales;

CREATE TABLE category_sales AS
SELECT
    category,
    COUNT(DISTINCT order_id) AS orders,
    SUM(quantity)            AS items_sold,
    ROUND(SUM(total_usd), 2) AS revenue_usd
FROM sales
WHERE counts_in_totals
GROUP BY category
ORDER BY revenue_usd DESC;
