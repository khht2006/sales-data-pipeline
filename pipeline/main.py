"""The pipeline itself. This is the file to read first.

It does five things in order:

  1. EXTRACT   - read from the database, the CSV, and the API
  2. LOAD      - save all of it into our warehouse as raw_* tables
  3. TRANSFORM - run the SQL files to clean and combine it
  4. CHECK     - run the data quality checks
  5. REPORT    - build the dashboard (unless a serious check failed)

The important idea: if a check fails badly, we do NOT update the dashboard.
An old number that's labelled "old" is safe. A new number that's wrong is not,
because someone will make a decision with it.
"""

import os
import time

from pipeline import database, quality, report, sources

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SQL_FOLDER = os.path.join(ROOT, "sql")

# What the pipeline returns when it finishes, so other programs can react
OK = 0
FAILED = 1
OK_WITH_WARNINGS = 2


def line(text=""):
    print(text, flush=True)


def heading(text):
    line()
    line(text)
    line("-" * len(text))


def extract_and_load(con):
    """Steps 1 and 2: read the sources and save them into the warehouse."""
    heading("1. Reading the sources")

    orders, items = sources.read_orders()
    line(f"  Database: {len(orders):,} orders, {len(items):,} order items")

    products = sources.read_products()
    line(f"  CSV file: {len(products):,} products")

    # The API is the one that might not answer. If it doesn't, we fall back
    # to the rates we saved last time rather than giving up on the whole run.
    try:
        rates = sources.read_exchange_rates()
        line(f"  API:      {len(rates)} exchange rates (live)")
    except sources.SourceError as error:
        rates = sources.get_backup_rates(con)
        if rates is None:
            raise
        line(f"  API:      using saved rates from last time ({error})")

    heading("2. Saving to the warehouse")
    for name, table in [
        ("raw_orders", orders), ("raw_items", items),
        ("raw_products", products), ("raw_rates", rates),
    ]:
        rows = database.save_table(con, table, name)
        line(f"  {name:<14} {rows:,} rows")

    return len(orders) + len(items) + len(products) + len(rates)


def run_sql(con, filename):
    database.run_sql_file(con, os.path.join(SQL_FOLDER, filename))
    line(f"  ran {filename}")


def transform(con):
    """Step 3: clean the raw tables and join them into one 'sales' table."""
    heading("3. Cleaning and combining (SQL)")
    run_sql(con, "01_clean.sql")
    run_sql(con, "02_combine.sql")
    line(f"  sales table now has {database.count_rows(con, 'sales'):,} rows")


def build_summary(con):
    """Build the tables the dashboard reads.

    This runs AFTER the checks on purpose. If a serious check fails we never
    get here, so the old summary tables stay exactly as they were and the
    dashboard keeps showing the last numbers we trusted.
    """
    run_sql(con, "03_summary.sql")


def check_quality(con, include_anomalies=True):
    """Step 4: run the checks and print what happened."""
    results = quality.run_all_checks(con, include_anomalies=include_anomalies)
    errors, warnings = quality.count_failures(results)

    for result in results:
        if result.passed:
            label = "  ok  "
        elif result.severity == "error":
            label = " FAIL "
        else:
            label = " warn "
        line(f"  [{label}] {result.name:<34} {result.message}")

    return results, errors, warnings


def print_summary_line(results, errors, warnings):
    line()
    line(f"  {len(results) - len(errors) - len(warnings)} passed, "
         f"{len(errors)} failed, {len(warnings)} warnings")


def run():
    """Run the whole pipeline. Returns 0, 1 or 2 (see the top of this file)."""
    started = time.time()

    line("=" * 62)
    line("Sales data pipeline")
    line("=" * 62)

    con = database.connect()
    try:
        extract_and_load(con)
        transform(con)

        # Check the cleaned data BEFORE we build the summary tables the
        # dashboard reads. That ordering is what makes the next bit honest.
        heading("4. Checking data quality")
        results, errors, warnings = check_quality(con, include_anomalies=False)

        if errors:
            print_summary_line(results, errors, warnings)
            heading("5. Building the dashboard")
            line("  Stopped - a serious check failed, so we did NOT rebuild")
            line("  the summary tables. The old numbers are still there.")

            if not database.table_exists(con, "daily_sales"):
                line("  There are no previous numbers yet, so no dashboard was made.")
            else:
                path = report.build_dashboard(con, results, published=False)
                line(f"  Wrote {path} (it says the numbers weren't updated)")

            line()
            line("RESULT: FAILED. Fix the errors above and run it again.")
            line("Running it again is safe - it starts from the sources each time.")
            return FAILED

        # Checks passed, so now it's safe to build the numbers people read.
        build_summary(con)

        # The anomaly check needs daily_sales, which only exists now, so it
        # runs here instead of with the others.
        for result in quality.run_anomaly_checks(con):
            results.append(result)
            line(f"  [{'  ok  ' if result.passed else ' warn '}] "
                 f"{result.name:<34} {result.message}")

        errors, warnings = quality.count_failures(results)
        print_summary_line(results, errors, warnings)

        heading("5. Building the dashboard")
        path = report.build_dashboard(con, results, published=True)
        line(f"  Wrote {path}")

        seconds = time.time() - started
        line()
        if warnings:
            line(f"RESULT: Done with {len(warnings)} warning(s), in {seconds:.1f}s")
            return OK_WITH_WARNINGS

        line(f"RESULT: Everything passed, in {seconds:.1f}s")
        return OK

    except sources.SourceError as error:
        line()
        line(f"RESULT: Couldn't read a source: {error}")
        return FAILED

    finally:
        con.close()


if __name__ == "__main__":
    raise SystemExit(run())
