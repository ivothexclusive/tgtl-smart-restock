"""Import an Amazon Seller Central order report into the sales table.

Accepts the tab-delimited 'All Orders' report (or a CSV with the same headers).
Only five columns are used: amazon-order-id, purchase-date, order-status, sku, quantity.

Rules
  * Cancelled orders are skipped.
  * SKUs not in the products table are skipped and reported so you can add them.
  * The same order + SKU is never counted twice, so re-uploading a file is safe.
  * Each new sale subtracts from on_hand in the same transaction as the insert.
"""
import csv
import io
from dataclasses import dataclass, field
from datetime import datetime, timezone

import db

REQUIRED = ("amazon-order-id", "purchase-date", "sku", "quantity")
STATUS_COLUMNS = ("order-status", "item-status")


@dataclass
class ImportResult:
    imported: int = 0
    units: int = 0
    duplicates: int = 0
    cancelled: int = 0
    bad_rows: int = 0
    unknown_skus: set = field(default_factory=set)


def _parse_date(text: str) -> str:
    """Return a naive UTC ISO timestamp string."""
    text = text.strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.isoformat(sep=" ", timespec="seconds")


def parse_report(raw: bytes) -> tuple[list[dict], ImportResult]:
    """Read the report and aggregate units per (order, sku)."""
    text = raw.decode("utf-8-sig", errors="replace")
    first_line = text.splitlines()[0] if text else ""
    delimiter = "\t" if "\t" in first_line else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    headers = [h.strip().lower() for h in (reader.fieldnames or [])]
    missing = [c for c in REQUIRED if c not in headers]
    if missing:
        raise ValueError(f"Report is missing column(s): {', '.join(missing)}")

    result = ImportResult()
    lines: dict[tuple[str, str], dict] = {}
    for row in reader:
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        status = next((row[c] for c in STATUS_COLUMNS if row.get(c)), "")
        if "cancel" in status.lower():
            result.cancelled += 1
            continue
        try:
            qty = int(float(row["quantity"]))
            sold_at = _parse_date(row["purchase-date"])
            order_id, sku = row["amazon-order-id"], row["sku"]
            if not order_id or not sku or qty <= 0:
                raise ValueError("empty field")
        except (ValueError, KeyError):
            result.bad_rows += 1
            continue
        key = (order_id, sku)
        if key in lines:
            lines[key]["qty"] += qty
        else:
            lines[key] = {"amazon_order_id": order_id, "sku": sku, "qty": qty, "sold_at": sold_at}
    return list(lines.values()), result


def import_report(raw: bytes) -> ImportResult:
    """Set-based import: a handful of queries per file, not several per row.

    Important on Azure, where every query is a network round trip.
    """
    lines, result = parse_report(raw)
    if not lines:
        return result
    earliest = min(line["sold_at"] for line in lines)
    with db.transaction() as conn:
        known = {r["sku"] for r in db.query(conn, "SELECT sku FROM products")}
        already = {
            (r["amazon_order_id"], r["sku"])
            for r in db.query(
                conn, "SELECT amazon_order_id, sku FROM sales WHERE sold_at >= ?", (earliest,)
            )
        }
        new_lines, units_by_sku = [], {}
        for line in lines:
            if line["sku"] not in known:
                result.unknown_skus.add(line["sku"])
            elif (line["amazon_order_id"], line["sku"]) in already:
                result.duplicates += 1
            else:
                new_lines.append(line)
                units_by_sku[line["sku"]] = units_by_sku.get(line["sku"], 0) + line["qty"]
        db.execute_many(
            conn,
            "INSERT INTO sales (amazon_order_id, sku, qty, sold_at) VALUES (?, ?, ?, ?)",
            [(l["amazon_order_id"], l["sku"], l["qty"], l["sold_at"]) for l in new_lines],
        )
        for sku, units in units_by_sku.items():
            db.execute(conn, "UPDATE products SET on_hand = on_hand - ? WHERE sku = ?", (units, sku))
        result.imported = len(new_lines)
        result.units = sum(units_by_sku.values())
    return result
