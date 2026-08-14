# CMHC Reporting

A reporting and data-quality layer on top of
[cmhc-housing-analytics](https://github.com/khht2006/cmhc-housing-analytics).

That project builds a warehouse of Canadian housing data — 610,722 rows from
CMHC, Statistics Canada, the Bank of Canada and the CBA, going back to 1990.
**This project reports on it**: it reads what that pipeline publishes, checks
the shape of the data, and builds a dashboard you can open in a browser
without needing Power BI.

Python, SQL (DuckDB), pandas, matplotlib. Tested on Python 3.12.

---

## How the two projects fit together

```
   cmhc-housing-analytics                    cmhc-reporting  (this one)
   ──────────────────────                    ──────────────────────────
   downloads 7 public sources
   builds a star schema
   runs 21,245 checks
   if they pass  ─────────►  parquet   ────►  reads the exports
   exports parquet            files           builds report tables
                                              runs 22 structural checks
                                              if they pass ──► dashboard.html
```

Reading the **exports** rather than the other project's database is
deliberate. CMHC only writes those files if its own checks pass — so this
project can only ever report on data that project was willing to publish. The
gate carries across automatically, and the two stay loosely joined: this one
needs a folder of files, not the other project's code.

---

## Run it

```bash
# 1. Build the warehouse (the other project)
cd cmhc-housing-analytics
pip install -r requirements.txt
python run_all.py

# 2. Report on it (this project)
cd ../cmhc-reporting
pip install -r requirements.txt
python run.py
python run.py open
```

| Command | What it does |
|---|---|
| `python run.py` | Build the report |
| `python run.py open` | Open the dashboard |
| `python run.py where` | Show where it's looking for the CMHC data |
| `python run.py test` | Run the tests (20) |

If the CMHC project lives somewhere else:

```bash
set CMHC_EXPORTS=D:\path\to\cmhc-housing-analytics\data\exports
```

---

## What the dashboard shows

Four headline figures for the last 12 months of data, then charts for housing
starts since 1990, starts by province, the construction backlog, and mortgage
arrears — plus every quality check, passing and failing.

The numbers it produces for June 2026, computed independently from the
parquet files, match the CMHC project's own published figures exactly:

| | This project | CMHC's README |
|---|---:|---:|
| Homes started (12m) | 204,969 | 204,969 |
| Homes finished (12m) | 196,221 | 196,221 |
| Under construction | 356,751 | 356,751 |
| Backlog months | 21.8 | 21.8 |

That agreement is the real test. Two different pieces of code, reading the
same data by different routes, landing on the same number.

---

## What this adds that CMHC doesn't already do

CMHC runs 21,245 checks, but they all ask **one** question: *do our totals
match what Statistics Canada published?* That catches arithmetic errors and
is genuinely hard to do well.

It doesn't catch structural problems. These checks do:

| Check | What it catches |
|---|---|
| `unique` on dimension keys | A duplicated key silently doubles every fact joined to it |
| `matches` (foreign keys) | A fact pointing at a missing dimension row vanishes from the report |
| `range` | Impossible values — negative homes, a 200% arrears rate |
| `series_current` | **A column that quietly stopped years ago** |
| `no_unknown_key` | Facts parked on the "Unknown" dimension row |
| anomaly / gap detection | A month that's wildly unusual, or missing entirely |

The two sets complement each other: CMHC checks the *arithmetic*, this checks
the *shape*.

---

## Three traps in this data

All three are the kind that don't throw an error — they just give you a wrong
number. Each is handled in [`sql/01_report_tables.sql`](sql/01_report_tables.sql)
and pinned by a test.

**1. The same units appear several times.** The fact table holds a row per
dwelling type *and* a "Total units" row; two different coverages; every
province *and* a "Canada" row that sums them. A plain `SUM(units)` counts
everything two or three times over. Every query filters to one level of each.

**2. Some geography rows are themselves totals.** Of the 64 CMA rows, one is
an aggregate of the others. Summing all 64 counts those homes twice. Filtering
on `NOT is_aggregate` is what makes the figures above match exactly.

**3. Stocks and flows are different kinds of number.** "Starts" and
"completions" are *flows* — things that happened during a month — so adding up
12 months means something. "Under construction" is a *stock*: how many are in
progress right now. Adding up 12 months of it counts the same house twelve
times.

> My first attempt did exactly that and reported **4.4 million** homes under
> construction instead of 356,751. Nothing errored. The number was just
> nonsense, and only looked wrong because I happened to know roughly what the
> real figure should be. That's why `backlog_is_plausible` exists as a check.

---

## A bug worth keeping

While building this, every check passed on the first run — 18 of 18 green. The
numbers were still wrong.

`under_construction` looked perfect: no nulls, joins intact, values in range.
But at the national coverage that series **stops in June 2002**. The dashboard
would have shown a 24-year-old number as today's figure, and nothing would
have complained.

No null check catches this, because the rows aren't null — they don't exist.
No range check catches it, because the values are fine. The only way to see it
is to compare where *this column* ends against where the *table* ends. That's
what `series_current` does, and it immediately found a second one: national
completions stop in December 2022.

A row count had actually hidden this from me — there *are* rows for 2023–2025,
they just have no value in them, so `count(*)` looked healthy.

---

## Files

```
run.py                       start here
config/checks.yml            the quality rules, in config not code
sql/01_report_tables.sql     turns the star schema into report tables
reporting/
  main.py                    the four steps, in order  <- read this first
  source.py                  finding and reading the CMHC exports
  warehouse.py               small DuckDB helpers
  quality.py                 the checks and the anomaly finder
  report.py                  builds the dashboard
  config.py                  paths
tests/test_reporting.py      20 tests
```

The tests don't need the CMHC project. They build a tiny fake star schema
containing every trap above, then assert the SQL returns 100 rather than 200,
400 or 1600.

---

## Notes

**Two coverages, and the dashboard says which is which.** The headline figures
cover big metro areas, where all three construction stages run to the same
month. The charts cover towns of 10,000 and over — a wider area with a longer
history but no current under-construction series. Mixing them in one row of
numbers would put figures side by side that count different places over
different periods.

**Power BI isn't gone.** The CMHC project still generates a `.pbip` model from
the same exports. This dashboard is the version you can email to someone who
doesn't have Power BI installed.

**Not deployed.** It runs locally. Scheduling it in the cloud would mean a
container on a timer, storage for the output, and an alert on failure — but
none of that is built here.
