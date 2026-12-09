"""Sample data for demo mode and screenshots.

Everything here is made up: product names, SKUs, costs and the supplier. Real store data
lives only in your private Azure SQL database and is never committed to GitHub.
"""
import random
from datetime import date, datetime, timedelta

import db
import importer

SUPPLIER = ("Sample Supplier Co.", "orders@example.com", 7)

# sku, name, unit_cost, case_pack, min_level, avg units/day, ending on_hand
PRODUCTS = [
    ("SAMPLE-DISH-32", "Lemon Dish Soap 32 oz", 2.10, 12, 10, 4.0, 30),
    ("SAMPLE-ALLP-64", "All-Purpose Cleaner 64 oz", 3.45, 6, 8, 2.5, 22),
    ("SAMPLE-LAUN-100", "Laundry Detergent 100 oz", 6.80, 4, 6, 1.6, 40),
    ("SAMPLE-HAND-12", "Hand Soap Refill 12 oz", 1.25, 24, 12, 3.0, 160),
    ("SAMPLE-BLCH-81", "Bleach 81 oz", 2.95, 6, 6, 1.2, 15),
    ("SAMPLE-SPNG-6PK", "Scrub Sponges 6 pack", 1.60, 24, 10, 0.4, 210),
]


def build_report(days: int = 90, today: date | None = None, seed: int = 7) -> str:
    """Make a tab-delimited file shaped like Amazon's All Orders report."""
    rng = random.Random(seed)
    today = today or date.today()
    start = today - timedelta(days=days)
    header = "amazon-order-id\tpurchase-date\torder-status\tsku\tquantity"
    lines = [header]
    n = 0
    for d in range(days):
        day = start + timedelta(days=d)
        trend = 1 + 0.5 * d / days          # demand rising into the holidays
        weekend = 1.3 if day.weekday() >= 5 else 1.0
        for sku, _, _, _, _, rate, _ in PRODUCTS:
            units = sum(1 for _ in range(12) if rng.random() < rate * trend * weekend / 12)
            for _ in range(units):
                n += 1
                ts = datetime(day.year, day.month, day.day, rng.randint(6, 22), rng.randint(0, 59))
                status = "Cancelled" if rng.random() < 0.02 else "Shipped"
                lines.append(f"114-{n:07d}-SAMPLE\t{ts.isoformat()}+00:00\t{status}\t{sku}\t1")
    return "\n".join(lines) + "\n"


def seed(today: date | None = None):
    if db.backend() != "sqlite":
        raise SystemExit("seed-demo only runs in demo mode (DB_BACKEND=sqlite).")
    db.init_sqlite_schema()
    with db.transaction() as conn:
        for table in ("recommendations", "receipts", "sales", "products", "suppliers"):
            db.execute(conn, f"DELETE FROM {table}")
        db.execute(conn, "INSERT INTO suppliers (name, email, default_lead_time_days) VALUES (?, ?, ?)", SUPPLIER)
        supplier_id = db.query_one(conn, "SELECT supplier_id FROM suppliers")["supplier_id"]
        for sku, name, cost, case, min_level, _, _ in PRODUCTS:
            db.execute(
                conn,
                """INSERT INTO products (sku, name, supplier_id, unit_cost, case_pack, min_level, on_hand)
                   VALUES (?, ?, ?, ?, ?, ?, 100000)""",
                (sku, name, supplier_id, cost, case, min_level),
            )
    importer.import_report(build_report(today=today).encode())
    with db.transaction() as conn:  # set today's shelf counts
        for sku, *_, ending in PRODUCTS:
            db.execute(conn, "UPDATE products SET on_hand = ? WHERE sku = ?", (ending, sku))
