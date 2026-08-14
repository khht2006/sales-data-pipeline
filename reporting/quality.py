"""Data quality checks on the CMHC warehouse.

Reads the rules from config/checks.yml, turns each one into a SQL query, and
records whether it passed.

Every check works the same way: count the bad rows, work out what percentage
that is, and compare it to the limit in the config file. Keeping them all to
one shape is what makes this file short.
"""

import numpy as np
import yaml

from reporting import config, warehouse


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


def load_rules(path=None):
    with open(path or config.CHECKS_FILE, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


# ------------------------------------------------------------- the checks

def check_min_rows(con, rule):
    """Is the table big enough? An almost-empty table means a partial load,
    not a quiet month."""
    rows = warehouse.count_rows(con, rule["table"])
    limit = rule["limit"]
    return Result(
        rule["name"], rows >= limit, rule["severity"],
        f"{rows:,} rows (need at least {limit:,})",
    )


def check_not_null(con, rule):
    """What percentage of this column is empty?"""
    table, column = rule["table"], rule["column"]
    total = warehouse.count_rows(con, table)
    empty = warehouse.scalar(
        con, f"SELECT count(*) FROM {table} WHERE {column} IS NULL")

    percent = (empty / total * 100) if total else 0
    return Result(
        rule["name"], percent <= rule["limit"], rule["severity"],
        f"{empty:,} of {total:,} rows are empty ({percent:.2f}%, limit {rule['limit']}%)",
        empty,
    )


def check_unique(con, rule):
    """Does any value show up more than once?

    On a dimension table this is critical: a duplicated key silently doubles
    every fact that joins to it.
    """
    table, column = rule["table"], rule["column"]
    duplicates = warehouse.scalar(con, f"""
        SELECT count(*) FROM (
            SELECT {column} FROM {table} WHERE {column} IS NOT NULL
            GROUP BY {column} HAVING count(*) > 1)""")

    return Result(
        rule["name"], duplicates <= rule["limit"], rule["severity"],
        "every value appears once" if duplicates == 0
        else f"{duplicates:,} value(s) appear more than once",
        duplicates,
    )


def check_range(con, rule):
    """Are the numbers between the min and max we expect?"""
    table, column = rule["table"], rule["column"]
    low, high = rule["min"], rule["max"]

    total = warehouse.count_rows(con, table)
    bad = warehouse.scalar(con, f"""
        SELECT count(*) FROM {table}
        WHERE {column} IS NOT NULL AND ({column} < ? OR {column} > ?)""", [low, high])

    percent = (bad / total * 100) if total else 0
    return Result(
        rule["name"], percent <= rule["limit"], rule["severity"],
        f"{bad:,} of {total:,} rows are outside {low:,} to {high:,} ({percent:.2f}%)",
        bad,
    )


def check_matches(con, rule):
    """Does every key in the fact table exist in its dimension?

    This is the one that catches a broken join. If a fact points at a
    dimension row that isn't there, that fact disappears from the report and
    nothing errors - the total is just quietly lower.
    """
    table, column = rule["table"], rule["column"]
    other_table, other_column = rule["other_table"], rule["other_column"]

    total = warehouse.count_rows(con, table)
    missing = warehouse.scalar(con, f"""
        SELECT count(*) FROM {table} t
        WHERE t.{column} IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM {other_table} o
                          WHERE o.{other_column} = t.{column})""")

    percent = (missing / total * 100) if total else 0
    return Result(
        rule["name"], percent <= rule["limit"], rule["severity"],
        f"{missing:,} of {total:,} rows point at a missing "
        f"{other_table} row ({percent:.2f}%)",
        missing,
    )


def check_no_unknown_key(con, rule):
    """How many facts landed on the '-1 = Unknown' dimension row?

    CMHC adds an Unknown row to every dimension so no fact is ever orphaned.
    That's good practice. But if lots of facts land there, the place-name
    matching upstream has gone wrong - the facts are kept but they're
    unusable.
    """
    table, column = rule["table"], rule["column"]
    total = warehouse.count_rows(con, table)
    unknown = warehouse.scalar(
        con, f"SELECT count(*) FROM {table} WHERE {column} = -1")

    percent = (unknown / total * 100) if total else 0
    return Result(
        rule["name"], percent <= rule["limit"], rule["severity"],
        f"{unknown:,} of {total:,} rows have an unknown {column} ({percent:.2f}%)",
        unknown,
    )


def check_series_current(con, rule):
    """Does this column still have data near the end of the table's history?

    Written after a real bug. `under_construction` looked fine - no nulls in
    the fact table, every join intact, every other check green - but at that
    coverage the series stopped in June 2002. The dashboard would have shown
    a 24-year-old number as today's figure.

    Nothing else catches this. The rows aren't wrong, they simply stop, and a
    column that stops is invisible to a null check or a range check. You have
    to compare where THIS column ends against where the table ends.
    """
    table, column = rule["table"], rule["column"]
    date_column = rule.get("date_column", "year_month")
    limit = rule.get("limit", 3)          # how many periods behind is tolerable

    newest_overall = warehouse.scalar(con, f"SELECT max({date_column}) FROM {table}")
    newest_with_data = warehouse.scalar(
        con, f"SELECT max({date_column}) FROM {table} WHERE {column} IS NOT NULL")

    if newest_with_data is None:
        return Result(rule["name"], False, rule["severity"],
                      f"{column} has no data at all", 0)

    behind = warehouse.scalar(con, f"""
        SELECT count(*) FROM (
            SELECT DISTINCT {date_column} FROM {table}
            WHERE {date_column} > ?)""", [newest_with_data])

    return Result(
        rule["name"], behind <= limit, rule["severity"],
        f"{column} ends at {newest_with_data}, table ends at {newest_overall} "
        f"({behind} period(s) behind, limit {limit})",
        behind,
    )


CHECK_TYPES = {
    "min_rows": check_min_rows,
    "series_current": check_series_current,
    "not_null": check_not_null,
    "unique": check_unique,
    "range": check_range,
    "matches": check_matches,
    "no_unknown_key": check_no_unknown_key,
}


# --------------------------------------------------------- anomaly finding

def find_anomalies(values):
    """Find values that are way out of line with the rest.

    We use the median (middle value) instead of the average. Here's why:
    if one month is 6x normal, that huge number drags the average up and
    makes itself look almost normal. The median barely moves, so the odd
    month still stands out.

    Returns a list of positions (0, 1, 2...) that look wrong.
    """
    values = np.array(values, dtype=float)
    if len(values) < 12:
        return []          # need a year of history before we judge

    middle = np.median(values)
    typical_gap = np.median(np.abs(values - middle))

    if typical_gap > 0:
        # 0.6745 rescales this so that 3 means roughly the same thing as
        # 3 standard deviations does.
        scores = 0.6745 * (values - middle) / typical_gap
    else:
        # More than half the values are identical, so the usual maths
        # divides by zero. Fall back to the spread.
        spread = values.std()
        if spread == 0:
            return []
        scores = (values - middle) / spread

    return [i for i, score in enumerate(scores) if abs(score) > 4]


def check_anomalies(con, settings):
    """Look for unusual months, and for months missing entirely."""
    results = []
    table = settings["table"]
    date_column = settings["date_column"]

    if not warehouse.table_exists(con, table):
        return results

    data = warehouse.read(con, f"SELECT * FROM {table} ORDER BY {date_column}")
    if len(data) == 0:
        return results

    # A missing month can't be an outlier - there's no row to be one. So we
    # have to go looking for the absence on purpose.
    months = list(data[date_column])
    gaps = find_gaps(months)
    results.append(Result(
        "no_months_missing", len(gaps) == 0, "warning",
        f"{len(months)} months, none missing" if not gaps
        else f"{len(gaps)} month(s) missing: {', '.join(gaps[:4])}",
        len(gaps),
    ))

    for column in settings["columns"]:
        series = data[column].fillna(0).tolist()
        odd = find_anomalies(series)

        if not odd:
            message = f"{column}: all {len(series)} months look normal"
        else:
            details = ", ".join(
                f"{data[date_column].iloc[i]} = {series[i]:,.0f}" for i in odd[:3])
            message = f"{column}: {len(odd)} unusual month(s) - {details}"

        results.append(Result(
            f"unusual_{column}", len(odd) == 0, "warning", message, len(odd)))

    return results


def find_gaps(months):
    """Given ['1990-01', '1990-02', '1990-04'], return the missing ones."""
    if len(months) < 2:
        return []
    present = set(months)
    expected = []
    year, month = (int(x) for x in months[0].split("-"))
    last_year, last_month = (int(x) for x in months[-1].split("-"))

    while (year, month) <= (last_year, last_month):
        expected.append(f"{year:04d}-{month:02d}")
        month += 1
        if month > 12:
            year, month = year + 1, 1

    return [m for m in expected if m not in present]


# ------------------------------------------------------------------ runner

def run_all_checks(con, rules=None, include_anomalies=True):
    """Run every check and return the results."""
    rules = rules or load_rules()
    results = []

    for rule in rules.get("checks", []):
        check_function = CHECK_TYPES.get(rule["type"])

        if check_function is None:
            results.append(Result(
                rule["name"], False, "error",
                f"Unknown check type '{rule['type']}'"))
            continue

        try:
            results.append(check_function(con, rule))
        except Exception as error:
            # If one check breaks, the rest must still run. A monitor that
            # crashes is worse than one that reports a problem.
            results.append(Result(
                rule["name"], False, "error",
                f"This check couldn't run: {error}"))

    if include_anomalies and "watch_for_anomalies" in rules:
        results.extend(check_anomalies(con, rules["watch_for_anomalies"]))

    return results


def run_anomaly_checks(con, rules=None):
    """Just the anomaly checks. Run after the report tables are built."""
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
