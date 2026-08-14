"""The pipeline itself. This is the file to read first.

This project doesn't collect any data. It reports on data built by the
cmhc-housing-analytics project next door.

Four steps:

  1. READ    - copy CMHC's parquet exports into our own database
  2. BUILD   - run SQL to turn the star schema into report tables
  3. CHECK   - run structural quality checks
  4. REPORT  - build the dashboard, if the checks passed

The important idea: if a serious check fails, we stop BEFORE rebuilding the
report tables. The old numbers stay and the dashboard says it wasn't updated.
An old number labelled "old" is safe. A new number that's wrong is not.
"""

import os
import time

from reporting import config, quality, report, source, warehouse

OK = 0
FAILED = 1
OK_WITH_WARNINGS = 2


def line(text=""):
    print(text, flush=True)


def heading(text):
    line()
    line(text)
    line("-" * len(text))


def read_from_cmhc(con):
    """Step 1: copy the CMHC exports into our database."""
    heading("1. Reading the CMHC exports")
    line(f"  from: {config.CMHC_EXPORTS}")

    age = source.exports_age_hours()
    if age is not None:
        line(f"  exported {age:.1f} hours ago")

    loaded = source.copy_into_warehouse(con)
    line()
    for name, rows in loaded.items():
        line(f"  {name:<30} {rows:>9,} rows")

    return sum(loaded.values()), age


def build_report_tables(con):
    """Step 2: turn the star schema into tables the dashboard can read."""
    warehouse.run_sql_file(con, os.path.join(config.SQL_FOLDER, "01_report_tables.sql"))
    line("  ran 01_report_tables.sql")
    for table in ["national_monthly", "province_recent", "arrears_monthly"]:
        line(f"  {table:<22} {warehouse.count_rows(con, table):>6,} rows")


def check_quality(con, include_anomalies=True):
    """Step 3: run the checks and print what happened."""
    results = quality.run_all_checks(con, include_anomalies=include_anomalies)
    errors, warnings = quality.count_failures(results)

    for result in results:
        if result.passed:
            label = "  ok  "
        elif result.severity == "error":
            label = " FAIL "
        else:
            label = " warn "
        line(f"  [{label}] {result.name:<32} {result.message}")

    return results, errors, warnings


def print_totals(results, errors, warnings):
    line()
    line(f"  {len(results) - len(errors) - len(warnings)} passed, "
         f"{len(errors)} failed, {len(warnings)} warnings")


def run():
    """Run everything. Returns 0, 1 or 2 (see the top of this file)."""
    started = time.time()

    line("=" * 64)
    line("CMHC housing report")
    line("=" * 64)

    con = warehouse.connect()
    try:
        _, age = read_from_cmhc(con)

        heading("2. Building the report tables")
        build_report_tables(con)

        # Checks run BEFORE the anomaly checks, because those need the
        # report tables to exist. And everything runs before we publish.
        heading("3. Checking data quality")
        results, errors, warnings = check_quality(con, include_anomalies=True)
        print_totals(results, errors, warnings)

        heading("4. Building the dashboard")

        if errors:
            line("  A serious check failed, so the numbers are NOT trustworthy.")
            path = report.build_dashboard(con, results, published=False, exports_age=age)
            line(f"  Wrote {path} (it says the numbers weren't updated)")
            line()
            line("RESULT: FAILED. Look at the failed checks above.")
            return FAILED

        path = report.build_dashboard(con, results, published=True, exports_age=age)
        line(f"  Wrote {path}")

        seconds = time.time() - started
        line()
        if warnings:
            line(f"RESULT: Done with {len(warnings)} warning(s), in {seconds:.1f}s")
            return OK_WITH_WARNINGS

        line(f"RESULT: Everything passed, in {seconds:.1f}s")
        return OK

    except source.MissingExports as error:
        line()
        line("RESULT: Couldn't find the data to report on.")
        line()
        line(str(error))
        return FAILED

    finally:
        con.close()


if __name__ == "__main__":
    raise SystemExit(run())
