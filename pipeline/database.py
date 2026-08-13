"""Small helpers for talking to our SQLite warehouse.

SQLite comes built into Python, so there's nothing to install and no server
to run. The whole warehouse is one file: data/warehouse.db
"""

import os
import sqlite3

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WAREHOUSE = os.path.join(ROOT, "data", "warehouse.db")


def connect(path=WAREHOUSE):
    """Open the warehouse. Creates the file if it doesn't exist yet."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return sqlite3.connect(path)


def save_table(con, df, table_name):
    """Write a DataFrame into the warehouse, replacing whatever was there.

    'replace' is what makes this pipeline safe to run twice. Every run starts
    from the source data again, so running it 5 times gives the same answer as
    running it once.
    """
    df.to_sql(table_name, con, if_exists="replace", index=False)
    con.commit()
    return len(df)


def read(con, query, params=None):
    """Run a SELECT and get the results back as a DataFrame."""
    return pd.read_sql_query(query, con, params=params or [])


def count_rows(con, table_name):
    """How many rows are in this table? Returns 0 if the table is missing."""
    if not table_exists(con, table_name):
        return 0
    return con.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]


def table_exists(con, table_name):
    row = con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
        [table_name],
    ).fetchone()
    return row is not None


def run_sql_file(con, path):
    """Run a .sql file. Used for our transformation steps."""
    with open(path, "r", encoding="utf-8") as f:
        con.executescript(f.read())
    con.commit()
