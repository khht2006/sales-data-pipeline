"""Small helpers for our DuckDB database.

DuckDB is used because it's what the CMHC project uses, it reads parquet
files directly, and it's fast at the kind of grouping this report does.
Like SQLite, it's a single file with no server to run.
"""

import os

import duckdb

from reporting import config


def connect(path=None, read_only=False):
    """Open our reporting database, creating it if needed."""
    path = path or config.WAREHOUSE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return duckdb.connect(path, read_only=read_only)


def read(con, query, params=None):
    """Run a SELECT and get a pandas DataFrame back."""
    return con.execute(query, params or []).fetchdf()


def scalar(con, query, params=None):
    """Run a query that returns one value."""
    row = con.execute(query, params or []).fetchone()
    return row[0] if row else None


def count_rows(con, table):
    """How many rows in this table? 0 if it doesn't exist."""
    if not table_exists(con, table):
        return 0
    return con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def table_exists(con, table):
    found = con.execute(
        "SELECT count(*) FROM information_schema.tables WHERE table_name = ?",
        [table],
    ).fetchone()[0]
    return found > 0


def run_sql_file(con, path):
    """Run a .sql file made of statements separated by semicolons."""
    with open(path, "r", encoding="utf-8") as f:
        con.execute(f.read())
