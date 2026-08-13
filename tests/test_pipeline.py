"""Tests for the pipeline.

Run them with:  python run.py test

Most of these check that the quality checks actually FIND problems. That
matters more than checking they pass on good data - a check that can never
fail looks perfectly healthy and protects nothing.
"""

import os
import sqlite3
import sys

import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline import database, quality  # noqa: E402
from pipeline.quality import find_anomalies  # noqa: E402


@pytest.fixture
def con(tmp_path):
    """A fresh empty database for each test."""
    connection = sqlite3.connect(tmp_path / "test.db")
    yield connection
    connection.close()


def make_table(con, name, rows):
    """Helper: put some rows into a table."""
    pd.DataFrame(rows).to_sql(name, con, if_exists="replace", index=False)


# ------------------------------------------------------- the quality checks

def test_not_null_finds_empty_values(con):
    make_table(con, "t", [{"c": 1}, {"c": None}, {"c": 3}, {"c": 4}])
    rule = {"name": "x", "type": "not_null", "table": "t", "column": "c",
            "limit": 10, "severity": "error"}

    result = quality.check_not_null(con, rule)

    assert result.passed is False       # 25% empty is over the 10% limit
    assert result.bad_rows == 1


def test_not_null_allows_a_small_amount(con):
    """Some empty values are normal, so we set a limit instead of demanding 0."""
    make_table(con, "t", [{"c": 1}] * 99 + [{"c": None}])
    rule = {"name": "x", "type": "not_null", "table": "t", "column": "c",
            "limit": 2, "severity": "warning"}

    result = quality.check_not_null(con, rule)

    assert result.passed is True        # 1% is under the 2% limit
    assert result.bad_rows == 1         # but we still report the count


def test_unique_finds_duplicates(con):
    make_table(con, "t", [{"id": "a"}, {"id": "b"}, {"id": "a"}])
    rule = {"name": "x", "type": "unique", "table": "t", "column": "id",
            "limit": 0, "severity": "error"}

    result = quality.check_unique(con, rule)

    assert result.passed is False
    assert result.bad_rows == 1         # one value ("a") is duplicated


def test_unique_passes_when_everything_is_different(con):
    make_table(con, "t", [{"id": "a"}, {"id": "b"}, {"id": "c"}])
    rule = {"name": "x", "type": "unique", "table": "t", "column": "id",
            "limit": 0, "severity": "error"}

    assert quality.check_unique(con, rule).passed is True


def test_in_set_finds_unexpected_values(con):
    make_table(con, "t", [{"cur": "USD"}, {"cur": "CAD"}, {"cur": "XYZ"}])
    rule = {"name": "x", "type": "in_set", "table": "t", "column": "cur",
            "values": ["USD", "CAD"], "limit": 0, "severity": "warning"}

    result = quality.check_in_set(con, rule)

    assert result.passed is False
    assert result.bad_rows == 1


def test_range_finds_numbers_that_are_too_big_or_too_small(con):
    make_table(con, "t", [{"q": 1}, {"q": 5}, {"q": -2}, {"q": 99999}])
    rule = {"name": "x", "type": "range", "table": "t", "column": "q",
            "min": 1, "max": 1000, "limit": 0, "severity": "warning"}

    result = quality.check_range(con, rule)

    assert result.passed is False
    assert result.bad_rows == 2         # the -2 and the 99999


def test_matches_finds_rows_pointing_at_nothing(con):
    """Every item should belong to an order that actually exists."""
    make_table(con, "items", [{"order_id": "A"}, {"order_id": "B"},
                              {"order_id": "GHOST"}])
    make_table(con, "orders", [{"order_id": "A"}, {"order_id": "B"}])
    rule = {"name": "x", "type": "matches", "table": "items", "column": "order_id",
            "other_table": "orders", "other_column": "order_id",
            "limit": 0, "severity": "error"}

    result = quality.check_matches(con, rule)

    assert result.passed is False
    assert result.bad_rows == 1


def test_min_rows_catches_an_almost_empty_table(con):
    make_table(con, "t", [{"a": 1}, {"a": 2}])
    rule = {"name": "x", "type": "min_rows", "table": "t", "limit": 100,
            "severity": "error"}

    assert quality.check_min_rows(con, rule).passed is False


def test_a_broken_check_does_not_stop_the_others(con):
    """If one check is misconfigured, the rest should still run."""
    make_table(con, "t", [{"a": 1}])
    rules = {"checks": [
        {"name": "broken", "type": "not_null", "table": "t",
         "column": "column_that_does_not_exist", "limit": 0, "severity": "error"},
        {"name": "fine", "type": "min_rows", "table": "t", "limit": 1,
         "severity": "error"},
    ]}

    results = quality.run_all_checks(con, rules, include_anomalies=False)

    assert len(results) == 2
    assert results[0].passed is False   # the broken one is reported...
    assert results[1].passed is True    # ...and the next one still ran


# ----------------------------------------------------------- anomaly finder

# 20 normal days that wobble a bit, like real sales data does
NORMAL_DAYS = [95, 105, 98, 102, 100, 97, 103, 99, 101, 100] * 2


def test_anomaly_finder_spots_a_spike():
    values = NORMAL_DAYS + [600]        # one very unusual day at the end

    odd = find_anomalies(values)

    assert odd == [20]                  # position 20 is the spike


def test_anomaly_finder_works_when_every_normal_day_is_identical():
    """If most days are exactly the same the usual maths divides by zero,
    so there is a fallback. This is the case it covers."""
    values = [100] * 20 + [600]

    assert find_anomalies(values) == [20]


def test_anomaly_finder_ignores_normal_wobble():
    values = [100, 105, 98, 102, 99, 101, 103, 97, 104, 100]

    assert find_anomalies(values) == []


def test_anomaly_finder_needs_enough_history():
    """Don't cry wolf on day 3 - we don't know what normal looks like yet."""
    assert find_anomalies([100, 100, 5000]) == []


def test_median_beats_average_for_finding_spikes():
    """This is why we use the median instead of the average.

    The average gets dragged up by the spike, so the spike ends up looking
    almost normal. The median barely moves, so the spike stands out.
    """
    import numpy as np

    values = np.array(NORMAL_DAYS + [600.0])

    average_based = abs(values[-1] - values.mean()) / values.std()
    assert average_based < 5            # the average barely notices the spike

    assert find_anomalies(values) == [20]   # our method finds it easily


# ------------------------------------------------------------ the SQL steps

def test_cleaning_removes_duplicate_orders(con):
    """The source sends some orders twice. Cleaning should keep one copy."""
    make_table(con, "raw_orders", [
        {"order_id": "A", "customer_id": "C1", "order_date": "2026-01-01",
         "currency": "USD", "status": "completed"},
        {"order_id": "A", "customer_id": "C1", "order_date": "2026-01-01",
         "currency": "USD", "status": "completed"},
        {"order_id": "B", "customer_id": "C2", "order_date": "2026-01-01",
         "currency": "usd", "status": "completed"},
    ])
    make_table(con, "raw_items", [
        {"item_id": "I1", "order_id": "A", "sku": "sku-1",
         "quantity": 2, "price": 10.0},
    ])
    make_table(con, "raw_products", [
        {"sku": "SKU-1", "product_name": "Thing", "category": "Home", "cost": 4.0},
    ])

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    database.run_sql_file(con, os.path.join(root, "sql", "01_clean.sql"))

    assert database.count_rows(con, "clean_orders") == 2      # not 3
    # Lowercase "usd" should have been tidied up to "USD"
    currencies = [r[0] for r in con.execute("SELECT currency FROM clean_orders")]
    assert set(currencies) == {"USD"}
    # And "sku-1" should now match the product list
    assert con.execute("SELECT sku FROM clean_items").fetchone()[0] == "SKU-1"


def test_cleaning_keeps_bad_rows_and_flags_them(con):
    """We never delete bad rows - we mark them. If we deleted them, the
    checks would see a clean table and say everything is fine."""
    make_table(con, "raw_orders", [
        {"order_id": "A", "customer_id": None, "order_date": "2026-01-01",
         "currency": "USD", "status": "completed"},
    ])
    # Empty tables still need their columns, so the SQL has something to read
    make_table(con, "raw_items", [{"item_id": None, "order_id": None, "sku": None,
                                   "quantity": None, "price": None}])
    con.execute("DELETE FROM raw_items")
    make_table(con, "raw_products", [{"sku": None, "product_name": None,
                                      "category": None, "cost": None}])
    con.execute("DELETE FROM raw_products")

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    database.run_sql_file(con, os.path.join(root, "sql", "01_clean.sql"))

    assert database.count_rows(con, "clean_orders") == 1      # still there
    flag = con.execute("SELECT is_missing_customer FROM clean_orders").fetchone()[0]
    assert flag == 1                                          # and marked


def test_running_twice_gives_the_same_answer(con):
    """This is what makes it safe to just run the pipeline again."""
    rows = [{"a": 1}, {"a": 2}, {"a": 3}]

    database.save_table(con, pd.DataFrame(rows), "thing")
    database.save_table(con, pd.DataFrame(rows), "thing")
    database.save_table(con, pd.DataFrame(rows), "thing")

    assert database.count_rows(con, "thing") == 3      # not 9
