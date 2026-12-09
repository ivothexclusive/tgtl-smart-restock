# Runbook: running TGTL Smart Restock day to day

## Daily (2 minutes)
1. Read the 6:30 AM email. **High** = place the order today; **medium** = this week.
2. Seller Central > Reports > Fulfillment > **All Orders**, last 2 days > upload on **Import orders**.
   (Overlapping days are fine: duplicates are skipped.)

## When stock arrives
**Receive stock** > choose the SKU > enter units > note the PO number.

## Weekly
- Spot-count your 3 best sellers; enter any difference as a negative or positive **count correction**.
- Check the dashboard for negative stock (a red "count needed" banner).

## Monthly
- **Inventory value** page > total for the month-end balance sheet.
- SQL database > **Free amount remaining** metric.
- Cost Management > confirm spend is under the budget.

## Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| No email this morning | Logic App run failed | Logic App > Run history > open the red step. A 401 on Run_forecast means the Key Vault secret and the app's `FORECAST_API_KEY` differ |
| Email says "AI review: failed" | OpenAI role, deployment name or API version | Application Insights > Failures > exception details; see deployment.md Phase 5 |
| Site slow on first open | F1 plan sleeping, or SQL resuming from auto-pause | Wait about 60 seconds. Upgrade to B1 if it bothers you |
| Import says "Not in Products" | New SKU on Amazon | Add it on Products, re-upload the same file |
| "Login failed for user '<token-identified principal>'" | Managed identity user missing in SQL | Re-run `sql/02_app_identity.sql` with the exact web app name |
| Database paused until next month | Free compute allowance used up | Expected behavior. Lower usage, or choose "continue with charges" in the portal |
