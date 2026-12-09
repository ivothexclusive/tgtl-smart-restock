"""Daily reorder planning.

Step 1  Formula baseline (always runs, fully explainable):
          daily velocity  = units sold in the last 30 days / 30  (90-day average if no recent sales)
          safety stock    = max(min_level, velocity x SAFETY_DAYS)
          reorder point   = velocity x lead time + safety stock
          reorder qty     = enough to cover lead time + REVIEW_DAYS, rounded up to the case pack
Step 2  Azure OpenAI review (optional): the model sees the baseline plus 90 days of daily
        sales and may adjust quantity, date and urgency for trends and seasonal peaks.
Step 3  Guardrails: every AI field is validated; anything out of range falls back to the
        formula for that SKU. If the AI call fails, the whole run uses the formula.
"""
import json
import logging
import math
import os
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta

import db

log = logging.getLogger(__name__)

SAFETY_DAYS = int(os.environ.get("SAFETY_DAYS", "5"))
REVIEW_DAYS = int(os.environ.get("REVIEW_DAYS", "30"))
HISTORY_DAYS = 90
SLOW_MOVER_DAYS = 90
AI_MAX_MULTIPLIER = 3  # AI quantity may not exceed 3x the formula quantity


@dataclass
class Rec:
    sku: str
    name: str
    on_hand: int
    lead_time_days: int
    case_pack: int
    velocity: float
    reorder_point: int
    days_of_stock_left: float | None
    reorder_qty: int
    order_by: str
    urgency: str
    reason: str
    source: str = "formula"


def as_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return datetime.fromisoformat(str(value)).date()


def round_up_to_case(qty: float, case_pack: int) -> int:
    case_pack = max(1, int(case_pack or 1))
    if qty <= 0:
        return 0
    return int(math.ceil(qty / case_pack) * case_pack)


def load_inputs(conn, today: date):
    """Products with lead time plus a 90-day daily sales series per SKU."""
    products = db.query(
        conn,
        """SELECT p.sku, p.name, p.on_hand, p.min_level, p.case_pack,
                  COALESCE(p.lead_time_days, s.default_lead_time_days, 7) AS lead_time_days
           FROM products p LEFT JOIN suppliers s ON s.supplier_id = p.supplier_id
           ORDER BY p.sku""",
    )
    start = today - timedelta(days=HISTORY_DAYS)
    sales = db.query(
        conn,
        "SELECT sku, qty, sold_at FROM sales WHERE sold_at >= ? AND sold_at < ?",
        (start.isoformat(), (today + timedelta(days=1)).isoformat()),
    )
    series = {p["sku"]: [0] * HISTORY_DAYS for p in products}
    for s in sales:
        idx = (as_date(s["sold_at"]) - start).days
        if s["sku"] in series and 0 <= idx < HISTORY_DAYS:
            series[s["sku"]][idx] += int(s["qty"])
    return products, series


def baseline(product: dict, daily: list[int], today: date) -> Rec:
    last30 = sum(daily[-30:])
    velocity = last30 / 30 if last30 else sum(daily) / HISTORY_DAYS
    lead = int(product["lead_time_days"])
    case = int(product["case_pack"] or 1)
    on_hand = int(product["on_hand"])
    safety = max(int(product["min_level"] or 0), math.ceil(velocity * SAFETY_DAYS))
    reorder_point = math.ceil(velocity * lead) + safety

    if velocity > 0:
        days_left = round(max(on_hand, 0) / velocity, 1)
        days_until_rop = (on_hand - reorder_point) / velocity
        order_by = today + timedelta(days=max(0, math.floor(days_until_rop)))
    else:
        days_left = None
        order_by = today + timedelta(days=REVIEW_DAYS)

    if on_hand <= reorder_point:
        target = velocity * (lead + REVIEW_DAYS) + safety
        qty = round_up_to_case(target - on_hand, case)
        urgency = "high"
        reason = f"At or below reorder point ({on_hand} on hand vs {reorder_point}). Order now."
    elif (order_by - today).days <= 7:
        target = velocity * (lead + REVIEW_DAYS) + safety
        qty = round_up_to_case(target - reorder_point, case)
        urgency = "medium"
        reason = f"Reaches reorder point in about {(order_by - today).days} days."
    else:
        qty = 0
        urgency = "low"
        reason = "Stock covers lead time and safety stock."
        if days_left is not None and days_left > SLOW_MOVER_DAYS:
            reason = f"Slow mover: about {int(days_left)} days of stock. Consider a promotion."
        elif velocity == 0:
            reason = "No sales in 90 days. Check the listing or consider clearing stock."

    return Rec(
        sku=product["sku"], name=product["name"], on_hand=on_hand, lead_time_days=lead,
        case_pack=case, velocity=round(velocity, 2), reorder_point=reorder_point,
        days_of_stock_left=days_left, reorder_qty=qty, order_by=order_by.isoformat(),
        urgency=urgency, reason=reason,
    )


def build_ai_payload(recs: list[Rec], series: dict, today: date) -> dict:
    return {
        "today": today.isoformat(),
        "skus": [
            {
                "sku": r.sku, "name": r.name, "on_hand": r.on_hand,
                "lead_time_days": r.lead_time_days, "case_pack": r.case_pack,
                "formula": {"reorder_point": r.reorder_point, "reorder_qty": r.reorder_qty,
                            "order_by": r.order_by, "urgency": r.urgency},
                "daily_units_last_90_days": series[r.sku],
            }
            for r in recs
        ],
    }


def apply_ai(recs: list[Rec], ai_items: list, today: date) -> list[Rec]:
    """Merge validated AI suggestions into the baseline. Invalid items are ignored."""
    by_sku = {r.sku: r for r in recs}
    for item in ai_items or []:
        if not isinstance(item, dict):
            continue
        rec = by_sku.get(item.get("sku"))
        if rec is None:
            continue
        try:
            qty = int(item["reorder_qty"])
            order_by = as_date(item["order_by"])
            urgency = str(item["urgency"]).lower()
            reason = str(item.get("reason", ""))[:200]
            days_left = item.get("days_of_stock_left")
            days_left = None if days_left is None else float(days_left)
        except (KeyError, TypeError, ValueError):
            log.warning("AI item for %s rejected: bad shape", rec.sku)
            continue
        covered = rec.days_of_stock_left is None or rec.days_of_stock_left > rec.lead_time_days + REVIEW_DAYS
        if rec.reorder_qty == 0 and covered:
            ceiling = 0  # stock already covers lead time + the review period: no order
        else:
            ceiling = max(rec.reorder_qty * AI_MAX_MULTIPLIER,
                          round_up_to_case(rec.velocity * (rec.lead_time_days + REVIEW_DAYS), rec.case_pack))
        if qty < 0 or qty > ceiling or urgency not in ("high", "medium", "low") or order_by < today:
            log.warning("AI item for %s rejected: out of range", rec.sku)
            continue
        rec.reorder_qty = round_up_to_case(qty, rec.case_pack)
        rec.order_by = order_by.isoformat()
        rec.urgency = urgency
        rec.reason = reason or rec.reason
        if days_left is not None and days_left >= 0:
            rec.days_of_stock_left = round(days_left, 1)
        rec.source = "ai"
    return recs


def save(conn, recs: list[Rec], today: date):
    db.execute(conn, "DELETE FROM recommendations WHERE run_date = ?", (today.isoformat(),))
    for r in recs:
        db.execute(
            conn,
            """INSERT INTO recommendations
               (run_date, sku, days_of_stock_left, reorder_qty, order_by, urgency, reason, source)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (today.isoformat(), r.sku, r.days_of_stock_left, r.reorder_qty, r.order_by,
             r.urgency, r.reason, r.source),
        )


URGENCY_ORDER = {"high": 0, "medium": 1, "low": 2}


def run(today: date | None = None, ai_client=None) -> dict:
    """Run the full daily plan. ai_client is a callable(payload) -> list of dicts, or None."""
    today = today or date.today()
    with db.transaction() as conn:
        products, series = load_inputs(conn, today)
        recs = [baseline(p, series[p["sku"]], today) for p in products]
        ai_status = "off"
        if ai_client is not None and recs:
            try:
                recs = apply_ai(recs, ai_client(build_ai_payload(recs, series, today)), today)
                ai_status = "ok"
            except Exception as exc:  # network, auth, bad JSON: fall back to formula
                log.exception("AI step failed; using formula only")
                ai_status = f"failed ({type(exc).__name__}); formula used"
        recs.sort(key=lambda r: (URGENCY_ORDER[r.urgency], r.order_by, r.sku))
        save(conn, recs, today)

    high = [r for r in recs if r.urgency == "high"]
    medium = [r for r in recs if r.urgency == "medium"]
    if high:
        subject = f"Reorder today: {len(high)} item{'s' if len(high) != 1 else ''}"
    elif medium:
        subject = f"Reorder this week: {len(medium)} item{'s' if len(medium) != 1 else ''}"
    else:
        subject = "Stock check: all good"
    return {
        "run_date": today.isoformat(),
        "ai_status": ai_status,
        "high_count": len(high),
        "medium_count": len(medium),
        "subject": subject,
        "slow_movers": [r.name for r in recs
                        if r.velocity == 0 or (r.days_of_stock_left or 0) > SLOW_MOVER_DAYS],
        "recommendations": [asdict(r) for r in recs],
    }


def ai_items_from_text(text: str) -> list:
    """Parse the model's JSON reply: {"recommendations": [...]}."""
    data = json.loads(text)
    items = data.get("recommendations") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("AI reply has no recommendations list")
    return items
