from datetime import date

import forecast

TODAY = date(2026, 12, 9)


def product(on_hand, min_level=0, case=6, lead=7):
    return {"sku": "A", "name": "Test", "on_hand": on_hand, "min_level": min_level,
            "case_pack": case, "lead_time_days": lead}


def test_reorder_point_math():
    daily = [4] * 90                     # 4 a day, lead 7, safety 5 days -> ROP 28 + 20 = 48
    rec = forecast.baseline(product(on_hand=40), daily, TODAY)
    assert rec.velocity == 4 and rec.reorder_point == 48
    assert rec.urgency == "high"
    # target = 4 x (7 + 30) + 20 = 168; need 128; rounded up to case of 6 = 132
    assert rec.reorder_qty == 132
    assert rec.reorder_qty % 6 == 0


def test_medium_and_low():
    daily = [4] * 90
    medium = forecast.baseline(product(on_hand=60), daily, TODAY)   # 3 days to ROP
    low = forecast.baseline(product(on_hand=400), daily, TODAY)
    assert medium.urgency == "medium" and medium.reorder_qty > 0
    assert low.urgency == "low" and low.reorder_qty == 0


def test_slow_and_dead_stock():
    slow = forecast.baseline(product(on_hand=500), [1] * 90, TODAY)
    dead = forecast.baseline(product(on_hand=20), [0] * 90, TODAY)
    assert "Slow mover" in slow.reason
    assert dead.days_of_stock_left is None and "No sales" in dead.reason


def test_ai_guardrails():
    rec = forecast.baseline(product(on_hand=40), [4] * 90, TODAY)
    good = {"sku": "A", "reorder_qty": 140, "order_by": "2026-12-09", "urgency": "high",
            "reason": "Holiday demand rising.", "days_of_stock_left": 9.5}
    out = forecast.apply_ai([rec], [good], TODAY)[0]
    assert out.source == "ai" and out.reorder_qty == 144  # rounded up to the case pack

    for bad in (
        {**good, "reorder_qty": 99999},          # way above 3x formula
        {**good, "reorder_qty": -5},
        {**good, "order_by": "2020-01-01"},      # in the past
        {**good, "urgency": "panic"},
        {"sku": "A", "reorder_qty": "lots"},     # wrong shape
        {**good, "sku": "NOT-REAL"},
    ):
        r = forecast.baseline(product(on_hand=40), [4] * 90, TODAY)
        assert forecast.apply_ai([r], [bad], TODAY)[0].source == "formula"


def test_ai_reply_parsing():
    assert forecast.ai_items_from_text('{"recommendations": [{"sku": "A"}]}') == [{"sku": "A"}]


def test_ai_cannot_order_when_stock_already_covers_the_period():
    rec = forecast.baseline(product(on_hand=1500), [4] * 90, TODAY)   # ~375 days of stock
    assert rec.reorder_qty == 0
    suggestion = {"sku": "A", "reorder_qty": 48, "order_by": "2026-12-16", "urgency": "low",
                  "reason": "Stable sales.", "days_of_stock_left": 375}
    out = forecast.apply_ai([rec], [suggestion], TODAY)[0]
    assert out.source == "formula" and out.reorder_qty == 0
