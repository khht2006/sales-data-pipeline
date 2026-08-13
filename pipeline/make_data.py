"""Creates the fake data this project reads from.

In a real job these would be someone else's systems. Here we make them up so
the project actually runs when you clone it.

We deliberately put mistakes in the data (missing values, duplicates, a weird
spike). That's the point - the pipeline is supposed to find them.
"""

import os
import random
import sqlite3
import time
from datetime import date, datetime, timedelta

import pandas as pd

# Where this project lives (one folder up from this file)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CATEGORIES = ["Apparel", "Footwear", "Accessories", "Outerwear", "Home"]
CURRENCIES = ["USD", "CAD", "EUR", "GBP"]


def make_products(rng, n=40):
    """Build the product list."""
    rows = []
    for i in range(1, n + 1):
        rows.append({
            "sku": f"SKU-{i:04d}",
            "product_name": f"Product {i:03d}",
            "category": rng.choice(CATEGORIES),
            "cost": round(rng.uniform(5, 90), 2),
        })
    return pd.DataFrame(rows)


def make_orders(rng, products, days):
    """Build orders and the line items that belong to them."""
    orders = []
    items = []
    order_number = 0
    item_number = 0
    today = date.today()
    skus = list(products["sku"])

    # Pick one day to be weirdly busy so the anomaly check has something to find
    spike_day = today - timedelta(days=rng.randint(3, 8))

    for days_ago in range(days, -1, -1):
        day = today - timedelta(days=days_ago)

        # Fewer orders on weekends
        count = 50 if day.weekday() < 5 else 30
        count = int(rng.gauss(count, 5))
        if day == spike_day:
            count = count * 6          # MISTAKE 5: a huge spike

        for _ in range(max(count, 1)):
            order_number += 1
            order_id = f"ORD-{order_number:06d}"
            customer = f"C{rng.randint(1, 800):04d}"

            if rng.random() < 0.01:
                customer = None        # MISTAKE 1: missing customer

            orders.append({
                "order_id": order_id,
                "customer_id": customer,
                "order_date": day.isoformat(),
                "currency": rng.choice(CURRENCIES),
                "status": rng.choice(["completed"] * 9 + ["cancelled"]),
            })

            for _ in range(rng.randint(1, 3)):
                item_number += 1
                sku = rng.choice(skus)
                if rng.random() < 0.003:
                    sku = "SKU-9999"   # MISTAKE 3: product that doesn't exist

                quantity = rng.randint(1, 3)
                if rng.random() < 0.003:
                    quantity = -quantity   # MISTAKE 4: negative quantity

                cost = float(products.loc[products.sku == sku, "cost"].iloc[0]) \
                    if sku in skus else 20.0

                items.append({
                    "item_id": f"ITEM-{item_number:07d}",
                    "order_id": order_id,
                    "sku": sku,
                    "quantity": quantity,
                    "price": round(cost * rng.uniform(1.8, 2.5), 2),
                })

    orders = pd.DataFrame(orders)
    items = pd.DataFrame(items)

    # MISTAKE 2: the source system sometimes sends the same order twice
    duplicates = orders.sample(n=5, random_state=1)
    orders = pd.concat([orders, duplicates], ignore_index=True)

    return orders, items


def build(seed=42, days=45, quiet=False):
    """Create everything: the store database and the products CSV."""
    rng = random.Random(seed)

    products = make_products(rng)
    orders, items = make_orders(rng, products, days)

    # --- 1. The store's database (orders live here) ---
    db_path = os.path.join(ROOT, "data", "store.db")
    if os.path.exists(db_path):
        os.remove(db_path)

    con = sqlite3.connect(db_path)
    orders.to_sql("orders", con, index=False)
    items.to_sql("order_items", con, index=False)
    con.commit()
    con.close()

    # --- 2. A CSV file, like one the finance team would email you ---
    input_dir = os.path.join(ROOT, "data", "input")
    os.makedirs(input_dir, exist_ok=True)

    csv_products = products.copy()
    csv_products.loc[3, "cost"] = None                      # MISTAKE 6: no cost
    csv_products = pd.concat(                               # MISTAKE 7: duplicate row
        [csv_products, csv_products.iloc[[7]]], ignore_index=True
    )
    csv_path = os.path.join(input_dir, "products.csv")
    csv_products.to_csv(csv_path, index=False)

    if not quiet:
        print("Created the fake source systems:")
        print(f"  {db_path}")
        print(f"    orders:      {len(orders):,}")
        print(f"    order_items: {len(items):,}")
        print(f"  {csv_path}")
        print(f"    products:    {len(csv_products):,}")
        print()
        print("Mistakes we put in on purpose (the pipeline should catch these):")
        print("  1. Some orders have no customer_id")
        print("  2. A few orders appear twice")
        print("  3. Some items use a SKU that isn't in the product list")
        print("  4. A few negative quantities")
        print("  5. One day has about 6x the normal sales")
        print("  6. One product in the CSV has no cost")
        print("  7. One product appears twice in the CSV")

    return {"orders": len(orders), "items": len(items), "products": len(csv_products)}


if __name__ == "__main__":
    build()
