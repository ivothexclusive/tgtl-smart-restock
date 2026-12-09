# AI design: formula first, AI second, code has the last word

## Why not let the AI decide alone?

A language model can spot a holiday ramp or a weekday pattern a fixed formula misses. It can also return a number that's wrong. Inventory errors cost real money, so the design is:

1. **Formula baseline**: deterministic, explainable, always available.
2. **AI review**: may adjust the baseline, using only the numbers it is given.
3. **Validation in code**: anything implausible is thrown away, per SKU.

## The formula (`app/forecast.py`)

| Term | Definition |
| --- | --- |
| Daily velocity | Units sold in the last 30 days / 30 (90-day average if there were no recent sales) |
| Lead time | Product lead time, else the supplier's default |
| Safety stock | max(product minimum level, velocity x 5 days) (`SAFETY_DAYS`) |
| Reorder point | velocity x lead time + safety stock |
| Reorder quantity | Enough to cover lead time + 30 days (`REVIEW_DAYS`) + safety stock, minus stock on hand, **rounded up to the case pack** |
| Urgency | **high**: at or below the reorder point now. **medium**: reaches it within 7 days. **low**: otherwise |
| Slow mover | More than 90 days of stock, or no sales in 90 days |

Example: 4 units a day, 7-day lead time, 5 safety days, 40 on hand.
Reorder point = 4 x 7 + 20 = 48, so the item is high urgency. Target = 4 x 37 + 20 = 168, so it needs 128, rounded up to a 6-pack case = **132**. This is the first test in `tests/test_forecast.py`.

## What the model receives

For each SKU: on hand, lead time, case pack, the formula's answer, and **90 numbers**, the daily units sold, oldest first. Nothing else: no customer data, no prices, no supplier names. The prompt is in [`app/prompt.txt`](../app/prompt.txt) and asks for JSON only (`response_format: json_object`).

## Guardrails (`apply_ai`)

An AI suggestion for a SKU is **rejected** (that SKU keeps the formula answer) when:

- the SKU isn't one we sent,
- a field is missing or the wrong type,
- `reorder_qty` is negative, or more than **3x the formula quantity** (or more than lead time + 30 days of demand when the formula says 0),
- `reorder_qty` is above 0 for a SKU whose stock already covers lead time + 30 days (added after the live system suggested ordering items with 250+ days of stock),
- `order_by` is in the past,
- `urgency` isn't high, medium or low.

Accepted quantities are still rounded up to the case pack. If the call fails (timeout, auth, bad JSON), the whole run falls back to the formula and the email says so. Every saved row has `source = ai` or `formula`, so you can measure how often the model changes the plan (`sql/04_useful_queries.sql`).

## Cost

One call a day. The payload is about 6 SKUs x 90 numbers in demo mode, a few thousand tokens. Even at 100 SKUs that is cents a month on a small model.
