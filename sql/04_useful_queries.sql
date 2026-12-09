-- Units sold per SKU, last 30 days
SELECT sku, SUM(qty) AS units_30d
FROM dbo.sales WHERE sold_at >= DATEADD(day, -30, SYSUTCDATETIME())
GROUP BY sku ORDER BY units_30d DESC;

-- Latest plan, most urgent first
SELECT r.urgency, r.sku, p.name, p.on_hand, r.reorder_qty, r.order_by, r.reason, r.source
FROM dbo.recommendations r JOIN dbo.products p ON p.sku = r.sku
WHERE r.run_date = (SELECT MAX(run_date) FROM dbo.recommendations)
ORDER BY CASE r.urgency WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, r.order_by;

-- Inventory value for bookkeeping
SELECT SUM(CASE WHEN on_hand > 0 THEN on_hand ELSE 0 END * ISNULL(unit_cost, 0)) AS inventory_value
FROM dbo.products;

-- How often the AI changed the formula's answer (for interviews)
SELECT source, COUNT(*) AS rows_count FROM dbo.recommendations GROUP BY source;
