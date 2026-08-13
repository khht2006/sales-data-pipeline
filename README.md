# Sales Data Pipeline

A data pipeline that pulls sales data from three places, checks it for
mistakes, and builds a dashboard — but **refuses to publish numbers it doesn't
trust**.

Built with Python, SQL (SQLite), pandas and matplotlib.

![Python](https://img.shields.io/badge/python-3.9+-blue)
![Tests](https://img.shields.io/badge/tests-17%20passing-green)

---

## Try it

```bash
git clone https://github.com/khht2006/sales-data-pipeline.git
cd sales-data-pipeline
pip install -r requirements.txt

python run.py setup     # create the fake source data
python run.py           # run the pipeline  -> this FAILS on purpose
python run.py fix       # pretend finance sends a corrected file
python run.py           # run again -> now it works
python run.py open      # look at the dashboard
```

The first run failing is the whole point. The products file has a duplicate
row and a missing cost, so the pipeline stops and refuses to update the
dashboard. Fix the file, run it again, and it publishes.

| Command | What it does |
|---|---|
| `python run.py setup` | Make the fake source data |
| `python run.py` | Run the pipeline |
| `python run.py fix` | Write a corrected products.csv |
| `python run.py open` | Open the dashboard |
| `python run.py test` | Run the tests |

---

## What it actually does

```
  THREE SOURCES              WAREHOUSE (SQLite)              DASHBOARD

  store.db      ─┐         raw_orders                       ┌──────────┐
  (a database)   │         raw_items      →  clean_*  →     │  charts  │
                 ├──→      raw_products      (tidy)    →    │  tables  │
  products.csv  ─┤         raw_rates          ↓             │  checks  │
  (a file)       │                          sales           └──────────┘
                 │                            ↓
  exchange rate ─┘                     daily_sales
  API (live)                           category_sales
```

Five steps, all in [`pipeline/main.py`](pipeline/main.py):

1. **Extract** — read from the database, the CSV, and the API
2. **Load** — save it all into the warehouse as `raw_*` tables
3. **Transform** — run SQL files to clean it and join it together
4. **Check** — run 14 data quality checks
5. **Report** — build the dashboard, *if* the checks passed

---

## The three ideas worth knowing

### 1. Bad numbers are worse than late numbers

If a serious check fails, the pipeline stops **before** rebuilding the tables
the dashboard reads. The old numbers stay, and the dashboard says it wasn't
updated.

Why: nobody double-checks a number on a dashboard. They just use it. So an
old number labelled "old" is safe, and a new number that's wrong is not.

The order in `main.py` is what makes this work — check first, build second:

```python
transform(con)                      # clean and join
results, errors, _ = check_quality(con)

if errors:
    return FAILED                   # we never reach build_summary()

build_summary(con)                  # only now do we rebuild the numbers
```

### 2. Cleaning never deletes bad rows — it flags them

In [`sql/01_clean.sql`](sql/01_clean.sql) a row with a missing customer gets a
flag, not a deletion:

```sql
(customer_id IS NULL OR customer_id = '') AS is_missing_customer
```

Why: if we deleted those rows, the quality checks afterwards would look at a
perfectly clean table, report "all good", and the total on the dashboard would
quietly be too low with nothing to explain it.

The dashboard shows a **"rows skipped"** number next to the revenue for the
same reason — so if someone compares our total to the source system, the
difference explains itself.

### 3. Finding weird days with the median, not the average

A fixed rule like "revenue must be under $50,000" can't catch "today is 6x
normal but still under the limit". So we compare each day to the other days.

We use the **median** (middle value) instead of the average, and this is the
neat part:

> If one day has 6× the normal sales, that huge number drags the **average**
> up and makes itself look almost normal. The **median** barely moves, so the
> weird day still sticks out.

There's a test that proves this — `test_median_beats_average_for_finding_spikes`
in [`tests/test_pipeline.py`](tests/test_pipeline.py).

---

## The checks

The 14 checks live in [`config/checks.yml`](config/checks.yml), not in the
Python code, so you can add one without programming:

```yaml
- name: every_product_has_a_cost
  type: not_null
  table: clean_products
  column: cost
  limit: 0              # 0% of rows may be empty
  severity: error       # error = stop.  warning = keep going.
```

Types available: `min_rows`, `not_null`, `unique`, `in_set`, `range`,
`matches` (checks one table's values exist in another).

**One thing I got wrong at first:** I checked for duplicate orders on the
`clean_orders` table. But the cleaning step already removes duplicates, so
that check could *never* fail — it looked like it was protecting something
and wasn't. Now there are two separate checks:

| Check | Table | Question | Severity |
|---|---|---|---|
| `source_sent_duplicate_orders` | `raw_orders` | Is the source sending duplicates? | warning (expected) |
| `cleaning_removed_all_duplicates` | `clean_orders` | Did my cleaning code work? | error (must hold) |

---

## Files

```
run.py                    start here
config/checks.yml         the data quality rules
sql/
  01_clean.sql            tidy up the raw tables
  02_combine.sql          join everything into one 'sales' table
  03_summary.sql          the tables the dashboard reads
pipeline/
  main.py                 the 5 steps, in order  <- read this first
  sources.py              reading the database, CSV and API
  database.py             small SQLite helpers
  quality.py              the checks and the anomaly finder
  report.py               builds the dashboard HTML
  make_data.py            creates the fake source data
tests/test_pipeline.py    17 tests
```

---

## Notes

**The data is fake, on purpose.** `make_data.py` generates it with 7 mistakes
planted in it (missing values, duplicates, a 6× spike) so you can see the
checks actually catching things. A monitor you've never seen catch anything
isn't really tested.

**The exchange rate API is real** — it calls
[frankfurter.dev](https://frankfurter.dev), a free service with no API key. If
it's down, the pipeline reuses the rates it saved last time instead of giving
up, because slightly old exchange rates beat no report at all.

> Small thing I learned: the API returned **403 Forbidden** until I added a
> `User-Agent` header. That failure looks exactly like the site being down,
> which is a confusing way to lose an afternoon.

**Running it twice is safe.** Every run reloads everything from the sources
and uses `if_exists="replace"`, so running it five times gives the same
answer as running it once. There's a test for that.

**Money is rounded to 2 decimal places** in SQL with `ROUND(...)`. For a real
finance system you'd use a proper decimal type instead of floats, because
floats can drift by tiny amounts when you add up a lot of them.

**If I deployed this** (I haven't), the plan would be: put it in a Docker
container, run it once a day with a scheduler like Azure Container Apps Jobs
or a cron job, keep the database on a mounted volume so it survives restarts,
and send the failure alerts to a Slack or Teams webhook instead of just
printing them.
