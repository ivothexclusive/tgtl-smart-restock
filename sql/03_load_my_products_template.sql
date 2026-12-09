-- Template for loading YOUR real products. Fill in, run in Query editor.
-- Keep the filled-in copy out of GitHub (real costs and supplier details are private).

INSERT INTO dbo.suppliers (name, email, default_lead_time_days)
VALUES (N'<Supplier name>', N'<orders email>', 7);

-- One row per product. sku must match Seller Central exactly.
INSERT INTO dbo.products (sku, asin, name, supplier_id, unit_cost, case_pack, on_hand, min_level)
VALUES
  (N'<SKU-1>', N'<ASIN>', N'<Product name>', 1, 0.00, 12, 0, 0),
  (N'<SKU-2>', N'<ASIN>', N'<Product name>', 1, 0.00, 6, 0, 0);

-- Then upload 90 days of Amazon order history on the Import orders page,
-- and set today's shelf counts on the Receive stock page (count corrections).
