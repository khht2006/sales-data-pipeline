"""Reading data from our three sources.

  1. store.db      - a database (like a real app's database)
  2. products.csv  - a file someone drops in a folder
  3. an API        - live exchange rates from the internet

Each function returns a pandas DataFrame.
"""

import os
import sqlite3

import pandas as pd
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FX_URL = "https://api.frankfurter.dev/v1/latest"

# Some APIs block requests that don't say who they are - you get a 403 that
# looks exactly like the site being down. This one does, so we set a name.
HEADERS = {"User-Agent": "sales-data-pipeline"}


class SourceError(Exception):
    """Raised when we can't read a source."""


# ---------------------------------------------------------------- database

def read_orders():
    """Read the orders and order_items tables out of the store database."""
    db_path = os.path.join(ROOT, "data", "store.db")
    if not os.path.exists(db_path):
        raise SourceError(
            f"Can't find the store database at {db_path}. "
            f"Run 'python run.py setup' first."
        )

    con = sqlite3.connect(db_path)
    try:
        orders = pd.read_sql_query("SELECT * FROM orders", con)
        items = pd.read_sql_query("SELECT * FROM order_items", con)
    finally:
        con.close()

    return orders, items


# --------------------------------------------------------------------- csv

def read_products():
    """Read the products CSV that finance gives us."""
    csv_path = os.path.join(ROOT, "data", "input", "products.csv")
    if not os.path.exists(csv_path):
        raise SourceError(
            f"Can't find {csv_path}. Run 'python run.py setup' first."
        )

    products = pd.read_csv(csv_path)

    # Check the file has the columns we expect before we use it. Better to
    # stop here with a clear message than to crash further down.
    needed = ["sku", "product_name", "category", "cost"]
    missing = [c for c in needed if c not in products.columns]
    if missing:
        raise SourceError(f"products.csv is missing these columns: {missing}")

    return products


# --------------------------------------------------------------------- api

def read_exchange_rates():
    """Get today's exchange rates from a free public API.

    We try up to 3 times because APIs fail for boring reasons (slow network,
    server restarting) and trying again usually just works.
    """
    last_error = None

    for attempt in range(1, 4):
        try:
            response = requests.get(
                FX_URL,
                params={"base": "USD", "symbols": "CAD,EUR,GBP"},
                headers=HEADERS,
                timeout=10,
            )
            response.raise_for_status()
            data = response.json()

            # The API gives us {"rates": {"CAD": 1.39, ...}}.
            # We want one row per currency instead.
            rows = [
                {"currency": currency, "rate_from_usd": rate}
                for currency, rate in data["rates"].items()
            ]
            # USD to USD is always 1. The API leaves it out, so we add it -
            # that way every currency works the same way later on.
            rows.append({"currency": "USD", "rate_from_usd": 1.0})

            return pd.DataFrame(rows)

        except Exception as error:
            last_error = error
            print(f"  Exchange rate API failed (try {attempt} of 3): {error}")

    raise SourceError(f"Couldn't reach the exchange rate API: {last_error}")


def get_backup_rates(con):
    """If the API is down, reuse the rates we saved last time.

    Slightly old exchange rates are much better than no report at all.
    """
    from pipeline import database

    if not database.table_exists(con, "raw_rates"):
        return None
    rates = database.read(con, "SELECT * FROM raw_rates")
    return rates if len(rates) > 0 else None
