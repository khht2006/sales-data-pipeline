"""Tests for the reporting layer.

Run them with:  python run.py test

These don't need the CMHC project to be present. They build a tiny fake star
schema in memory, which is enough to prove the SQL doesn't double-count.

Most tests check that the quality checks actually FIND problems. A check that
can never fail looks perfectly healthy and protects nothing.
"""

import os
import sys

import duckdb
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from reporting import config, quality, source  # noqa: E402
from reporting.quality import find_anomalies, find_gaps  # noqa: E402


@pytest.fixture
def con():
    """A fresh in-memory database for each test."""
    connection = duckdb.connect(":memory:")
    yield connection
    connection.close()


def make_table(con, name, columns, rows):
    """Helper: build a small table from a list of tuples."""
    con.execute(f"CREATE OR REPLACE TABLE {name} ({columns})")
    if rows:
        placeholders = ", ".join(["?"] * len(rows[0]))
        con.executemany(f"INSERT INTO {name} VALUES ({placeholders})", rows)


# ------------------------------------------------------- the quality checks

def test_unique_finds_a_duplicated_key(con):
    """A duplicated dimension key silently doubles every fact joined to it."""
    make_table(con, "dim_thing", "thing_key INTEGER", [(1,), (2,), (2,)])
    rule = {"name": "x", "type": "unique", "table": "dim_thing",
            "column": "thing_key", "limit": 0, "severity": "error"}

    result = quality.check_unique(con, rule)

    assert result.passed is False
    assert result.bad_rows == 1


def test_unique_passes_on_a_clean_dimension(con):
    make_table(con, "dim_thing", "thing_key INTEGER", [(1,), (2,), (3,)])
    rule = {"name": "x", "type": "unique", "table": "dim_thing",
            "column": "thing_key", "limit": 0, "severity": "error"}

    assert quality.check_unique(con, rule).passed is True


def test_matches_finds_a_broken_join(con):
    """A fact pointing at a missing dimension row vanishes from the report."""
    make_table(con, "facts", "geo_key INTEGER", [(1,), (2,), (99,)])
    make_table(con, "dim_geo", "geography_key INTEGER", [(1,), (2,)])
    rule = {"name": "x", "type": "matches", "table": "facts", "column": "geo_key",
            "other_table": "dim_geo", "other_column": "geography_key",
            "limit": 0, "severity": "error"}

    result = quality.check_matches(con, rule)

    assert result.passed is False
    assert result.bad_rows == 1


def test_range_finds_impossible_values(con):
    make_table(con, "facts", "units DOUBLE", [(100,), (200,), (-5,)])
    rule = {"name": "x", "type": "range", "table": "facts", "column": "units",
            "min": 0, "max": 1000, "limit": 0, "severity": "error"}

    result = quality.check_range(con, rule)

    assert result.passed is False
    assert result.bad_rows == 1


def test_min_rows_catches_a_partial_load(con):
    make_table(con, "facts", "units DOUBLE", [(1,), (2,)])
    rule = {"name": "x", "type": "min_rows", "table": "facts",
            "limit": 1000, "severity": "error"}

    assert quality.check_min_rows(con, rule).passed is False


def test_no_unknown_key_counts_facts_on_the_unknown_row(con):
    """CMHC parks unmatched facts on a '-1 = Unknown' dimension row."""
    make_table(con, "facts", "geo_key INTEGER",
               [(1,), (2,), (-1,), (-1,)])
    rule = {"name": "x", "type": "no_unknown_key", "table": "facts",
            "column": "geo_key", "limit": 1, "severity": "warning"}

    result = quality.check_no_unknown_key(con, rule)

    assert result.passed is False       # 50% is over the 1% limit
    assert result.bad_rows == 2


# --- the check written after a real bug ------------------------------------

def test_series_current_catches_a_column_that_stopped(con):
    """The bug this was written for.

    Every value is valid, nothing is null, nothing is out of range - the
    column just stops years before the rest of the table. No other check
    can see that.
    """
    make_table(con, "monthly", "year_month VARCHAR, starts DOUBLE, old_series DOUBLE",
               [("2026-01", 100.0, 5.0),
                ("2026-02", 110.0, None),
                ("2026-03", 120.0, None),
                ("2026-04", 130.0, None)])

    fine = quality.check_series_current(con, {
        "name": "a", "table": "monthly", "column": "starts",
        "date_column": "year_month", "limit": 2, "severity": "error"})
    stale = quality.check_series_current(con, {
        "name": "b", "table": "monthly", "column": "old_series",
        "date_column": "year_month", "limit": 2, "severity": "error"})

    assert fine.passed is True
    assert stale.passed is False
    assert "2026-01" in stale.message


def test_series_current_reports_an_empty_column(con):
    make_table(con, "monthly", "year_month VARCHAR, thing DOUBLE",
               [("2026-01", None), ("2026-02", None)])

    result = quality.check_series_current(con, {
        "name": "x", "table": "monthly", "column": "thing",
        "date_column": "year_month", "limit": 2, "severity": "error"})

    assert result.passed is False
    assert "no data at all" in result.message


def test_a_broken_check_does_not_stop_the_others(con):
    make_table(con, "facts", "units DOUBLE", [(1,)])
    rules = {"checks": [
        {"name": "broken", "type": "range", "table": "facts",
         "column": "column_that_is_not_there", "min": 0, "max": 1,
         "limit": 0, "severity": "error"},
        {"name": "fine", "type": "min_rows", "table": "facts",
         "limit": 1, "severity": "error"},
    ]}

    results = quality.run_all_checks(con, rules, include_anomalies=False)

    assert len(results) == 2
    assert results[0].passed is False
    assert results[1].passed is True


# ----------------------------------------------------------- anomaly finder

NORMAL_MONTHS = [95, 105, 98, 102, 100, 97, 103, 99, 101, 100, 96, 104]


def test_anomaly_finder_spots_a_spike():
    assert find_anomalies(NORMAL_MONTHS + [600]) == [12]


def test_anomaly_finder_ignores_normal_wobble():
    assert find_anomalies(NORMAL_MONTHS) == []


def test_anomaly_finder_needs_a_year_of_history():
    """Don't cry wolf before we know what normal looks like."""
    assert find_anomalies([100, 100, 5000]) == []


def test_median_beats_average_for_finding_spikes():
    """Why we use the median: the average gets dragged up by the spike and
    then the spike looks almost normal."""
    import numpy as np

    values = np.array(NORMAL_MONTHS + [600.0], dtype=float)
    average_based = abs(values[-1] - values.mean()) / values.std()

    assert average_based < 5             # the average barely notices
    assert find_anomalies(values) == [12]


def test_find_gaps_spots_a_missing_month():
    months = ["2026-01", "2026-02", "2026-04"]
    assert find_gaps(months) == ["2026-03"]


def test_find_gaps_handles_a_year_boundary():
    assert find_gaps(["2025-11", "2025-12", "2026-01"]) == []


# ------------------------------------------------ the SQL, on a fake schema

def build_fake_warehouse(con):
    """A tiny star schema with every double-counting trap in it.

    - two dwelling types: a total and one of its parts
    - two coverages
    - Canada plus a province
    - a CMA that is really an aggregate of the other CMAs
    """
    make_table(con, "dim_date",
               "date_key INTEGER, date DATE, year_month VARCHAR, year INTEGER",
               [(20260101, "2026-01-01", "2026-01", 2026),
                (20260201, "2026-02-01", "2026-02", 2026)])
    make_table(con, "dim_geography",
               "geography_key INTEGER, geo_name VARCHAR, geo_level VARCHAR, "
               "province_name VARCHAR, is_aggregate BOOLEAN",
               [(1, "Canada", "Country", None, True),
                (2, "Ontario", "Province", "Ontario", False),
                (3, "Toronto", "CMA", "Ontario", False),
                (4, "All CMAs", "CMA", None, True)])
    make_table(con, "dim_construction_stage",
               "stage_key INTEGER, stage_short VARCHAR", [(1, "Starts")])
    make_table(con, "dim_dwelling_type",
               "dwelling_type_key INTEGER, is_total BOOLEAN",
               [(1, True), (2, False)])
    make_table(con, "dim_coverage",
               "coverage_key INTEGER, coverage_name VARCHAR, is_default BOOLEAN",
               [(1, "Towns of 10,000 and over", True),
                (2, "Big metro areas only", False)])

    rows = []
    for date_key in (20260101, 20260201):
        for geo in (1, 2, 3, 4):
            for dwelling in (1, 2):
                for coverage in (1, 2):
                    rows.append((date_key, geo, dwelling, 1, coverage, 100.0))
    make_table(con, "fact_housing_activity",
               "date_key INTEGER, geography_key INTEGER, dwelling_type_key INTEGER, "
               "stage_key INTEGER, coverage_key INTEGER, units DOUBLE", rows)

    # Tables the SQL file also builds, but that these assertions don't use.
    make_table(con, "fact_mortgage_arrears",
               "date_key INTEGER, arrears_region_key INTEGER, total_mortgages BIGINT, "
               "mortgages_in_arrears BIGINT, arrears_rate DOUBLE, is_hidden BOOLEAN",
               [(20260101, 1, 1000, 10, 1.0, False)])
    make_table(con, "dim_arrears_region",
               "arrears_region_key INTEGER, is_national BOOLEAN", [(1, True)])
    make_table(con, "check_results",
               "check_name VARCHAR, passed BOOLEAN, checked_at TIMESTAMP",
               [("something", True, "2026-01-01 00:00:00")])


def test_national_query_does_not_double_count(con):
    """The heart of it.

    Each month has 16 fact rows for Canada-and-friends, all worth 100 units.
    Only ONE of them should count nationally: Canada + total dwelling type +
    default coverage. So the answer must be 100, not 200, 400 or 1600.
    """
    build_fake_warehouse(con)
    from reporting import warehouse
    warehouse.run_sql_file(con, os.path.join(config.SQL_FOLDER, "01_report_tables.sql"))

    starts = con.execute(
        "SELECT starts FROM national_monthly WHERE year_month = '2026-01'").fetchone()[0]

    assert starts == 100, f"expected 100, got {starts} - something is double-counting"


def test_metro_query_excludes_the_aggregate_geography(con):
    """'All CMAs' is a total of the other CMAs. Including it counts twice."""
    build_fake_warehouse(con)
    from reporting import warehouse
    warehouse.run_sql_file(con, os.path.join(config.SQL_FOLDER, "01_report_tables.sql"))

    # Only Toronto qualifies: CMA level, not an aggregate, metro coverage,
    # total dwelling type. So 100 units, not 200.
    starts = con.execute(
        "SELECT starts FROM metro_pipeline WHERE year_month = '2026-01'").fetchone()[0]

    assert starts == 100, f"expected 100, got {starts} - the aggregate CMA got counted"


def test_rolling_totals_are_blank_until_a_full_year_exists(con):
    """A '12-month total' built from 2 months is not a 12-month total."""
    build_fake_warehouse(con)
    from reporting import warehouse
    warehouse.run_sql_file(con, os.path.join(config.SQL_FOLDER, "01_report_tables.sql"))

    values = [r[0] for r in con.execute(
        "SELECT starts_12m FROM metro_pipeline ORDER BY date_key").fetchall()]

    assert all(v is None for v in values), "short windows should be blank, not published"


# ------------------------------------------------------------ helpful errors

def test_missing_exports_explains_what_to_do(tmp_path):
    with pytest.raises(source.MissingExports) as error:
        source.find_exports(str(tmp_path / "nope"))

    message = str(error.value)
    assert "cmhc-housing-analytics" in message
    assert "run_all.py" in message           # tells you the command to run


def test_missing_exports_names_the_missing_files(tmp_path):
    """A folder that exists but is empty is a different problem."""
    folder = tmp_path / "exports"
    folder.mkdir()

    with pytest.raises(source.MissingExports) as error:
        source.find_exports(str(folder))

    assert "fact_housing_activity.parquet" in str(error.value)
