"""Data quality checks.

Reads the rules from config/checks.yml, turns each one into a SQL query, and
records whether it passed.

Every check works the same way: count the bad rows, work out what percentage
that is, and compare it to the limit in the config file.
"""

import os

import numpy as np
import yaml

from pipeline import database

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHECKS_FILE = os.path.join(ROOT, "config", "checks.yml")


class Result:
    """The outcome of one check."""

    def __init__(self, name, passed, severity, message, bad_rows=0):
        self.name = name
        self.passed = passed
        self.severity = severity
        self.message = message
        self.bad_rows = bad_rows

    def __repr__(self):
        return f"<{self.name}: {'pass' if self.passed else 'FAIL'}>"


def load_rules(path=CHECKS_FILE):
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


# ------------------------------------------------------------ the checks

def check_min_rows(con, rule):
    """Is the table big enough? An almost-empty table usually means the
    load failed, not that it was a quiet day."""
    rows = database.count_rows(con, rule["table"])
    limit = rule["limit"]
    return Result(
        rule["name"], rows >= limit, rule["severity"],
        f"{rows:,} rows (need at least {limit:,})",
    )


def check_not_null(con, rule):
    """What percentage of this column is empty?"""
    table, column = rule["table"], rule["column"]
    total = database.count_rows(con, table)
    empty = con.execute(
        f"SELECT COUNT(*) FROM {table} WHERE {column} IS NULL OR {column} = ''"
    ).fetchone()[0]

    percent = (empty / total * 100) if total else 0
    return Result(
        rule["name"], percent <= rule["limit"], rule["severity"],
        f"{empty:,} of {total:,} rows are empty ({percent:.1f}%, limit {rule['limit']}%)",
        empty,
    )


def check_unique(con, rule):
    """Does any value show up more than once?"""
    table, column = rule["table"], rule["column"]
    duplicates = con.execute(
        f"SELECT COUNT(*) FROM ("
        f"  SELECT {column} FROM {table} WHERE {column} IS NOT NULL"
        f"  GROUP BY {column} HAVING COUNT(*) > 1)"
    ).fetchone()[0]

    return Result(
        rule["name"], duplicates <= rule["limit"], rule["severity"],
        "all values are unique" if duplicates == 0
        else f"{duplicates:,} value(s) appear more than once",
        duplicates,
    )


def check_in_set(con, rule):
    """Are all the values ones we expect? (e.g. currency codes)"""
    table, column = rule["table"], rule["column"]
    allowed = rule["values"]
    placeholders = ",".join("?" * len(allowed))

    total = database.count_rows(con, table)
    bad = con.execute(
        f"SELECT COUNT(*) FROM {table} "
        f"WHERE {column} IS NOT NULL AND {column} NOT IN ({placeholders})",
        allowed,
    ).fetchone()[0]

    percent = (bad / total * 100) if total else 0
    return Result(
        rule["name"], percent <= rule["limit"], rule["severity"],
        f"{bad:,} of {total:,} rows aren't in {allowed} ({percent:.1f}%)",
        bad,
    )


def check_range(con, rule):
    """Are the numbers between the min and max we expect?"""
    table, column = rule["table"], rule["column"]
    low, high = rule["min"], rule["max"]

    total = database.count_rows(con, table)
    bad = con.execute(
        f"SELECT COUNT(*) FROM {table} "
        f"WHERE {column} IS NOT NULL AND ({column} < ? OR {column} > ?)",
        [low, high],
    ).fetchone()[0]

    percent = (bad / total * 100) if total else 0
    return Result(
        rule["name"], percent <= rule["limit"], rule["severity"],
        f"{bad:,} of {total:,} rows are outside {low} to {high} ({percent:.1f}%)",
        bad,
    )


def check_matches(con, rule):
    """Does every value here exist in the other table?

    For example: every order_id in the items table should exist in the
    orders table. If it doesn't, something got lost.
    """
    table, column = rule["table"], rule["column"]
    other_table, other_column = rule["other_table"], rule["other_column"]

    total = database.count_rows(con, table)
    missing = con.execute(
        f"SELECT COUNT(*) FROM {table} t "
        f"WHERE t.{column} IS NOT NULL AND t.{column} NOT IN "
        f"(SELECT {other_column} FROM {other_table})"
    ).fetchone()[0]

    percent = (missing / total * 100) if total else 0
    return Result(
        rule["name"], percent <= rule["limit"], rule["severity"],
        f"{missing:,} of {total:,} rows point to something missing from "
        f"{other_table} ({percent:.1f}%)",
        missing,
    )


CHECK_TYPES = {
    "min_rows": check_min_rows,
    "not_null": check_not_null,
    "unique": check_unique,
    "in_set": check_in_set,
    "range": check_range,
    "matches": check_matches,
}


# --------------------------------------------------------- anomaly finding

def find_anomalies(values):
    """Find values that are way out of line with the rest.

    We use the median (middle value) instead of the average. Here's why:
    if one day has 6x the normal sales, that huge number drags the average
    up and makes itself look almost normal. The median barely moves, so the
    weird day still stands out.

    Returns a list of positions (0, 1, 2...) that look wrong.
    """
    values = np.array(values, dtype=float)
    if len(values) < 7:
        return []          # not enough history to know what "normal" is

    middle = np.median(values)
    # Typical distance from the middle
    typical_gap = np.median(np.abs(values - middle))

    if typical_gap > 0:
        # How many "typical gaps" away is each value?
        # 0.6745 is a standard scaling number so that 3 here means roughly
        # the same thing as 3 standard deviations.
        scores = 0.6745 * (values - middle) / typical_gap
    else:
        # typical_gap is 0 when more than half the values are identical
        # (e.g. 20 quiet days that are all exactly the same, then one spike).
        # Dividing by 0 would break, and returning "nothing found" would miss
        # the most obvious spike there is, so fall back to the spread.
        spread = values.std()
        if spread == 0:
            return []          # every value is the same - nothing to find
        scores = (values - middle) / spread

    return [i for i, score in enumerate(scores) if abs(score) > 3]


def check_anomalies(con, settings):
    """Look for unusual days in the daily summary."""
    results = []
    table = settings["table"]
    date_column = settings["date_column"]

    if not database.table_exists(con, table):
        return results

    data = database.read(con, f"SELECT * FROM {table} ORDER BY {date_column}")
    if len(data) == 0:
        return results

    for column in settings["columns"]:
        odd_positions = find_anomalies(data[column].fillna(0).tolist())

        if not odd_positions:
            message = f"{column}: all {len(data)} days look normal"
        else:
            details = ", ".join(
                f"{data[date_column].iloc[i]} = {data[column].iloc[i]:,.0f}"
                for i in odd_positions[:3]
            )
            message = f"{column}: {len(odd_positions)} unusual day(s) - {details}"

        results.append(Result(
            f"unusual_{column}", len(odd_positions) == 0, "warning",
            message, len(odd_positions),
        ))

    return results


# ------------------------------------------------------------------ runner

def run_all_checks(con, rules=None, include_anomalies=True):
    """Run every check and return the results.

    include_anomalies is False the first time we run, because the anomaly
    check reads the daily_sales table and we haven't built that yet - we
    check the data first, then build the summary only if it looks fine.
    """
    rules = rules or load_rules()
    results = []

    for rule in rules.get("checks", []):
        check_function = CHECK_TYPES.get(rule["type"])

        if check_function is None:
            results.append(Result(
                rule["name"], False, "error",
                f"Unknown check type '{rule['type']}'",
            ))
            continue

        try:
            results.append(check_function(con, rule))
        except Exception as error:
            # If one check breaks, we still want the other checks to run.
            # A monitor that crashes is worse than one that reports a problem.
            results.append(Result(
                rule["name"], False, "error",
                f"This check couldn't run: {error}",
            ))

    if include_anomalies and "watch_for_anomalies" in rules:
        results.extend(check_anomalies(con, rules["watch_for_anomalies"]))

    return results


def run_anomaly_checks(con, rules=None):
    """Just the anomaly checks. Run after the summary table is built."""
    rules = rules or load_rules()
    if "watch_for_anomalies" not in rules:
        return []
    return check_anomalies(con, rules["watch_for_anomalies"])


def count_failures(results):
    """How many checks failed, split by how serious they are."""
    failed = [r for r in results if not r.passed]
    errors = [r for r in failed if r.severity == "error"]
    warnings = [r for r in failed if r.severity == "warning"]
    return errors, warnings
