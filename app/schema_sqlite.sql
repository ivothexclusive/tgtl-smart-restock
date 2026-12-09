-- Local demo schema (SQLite). Mirrors sql/01_schema.sql, which is the Azure SQL version.
CREATE TABLE IF NOT EXISTS suppliers (
  supplier_id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  email TEXT,
  default_lead_time_days INTEGER NOT NULL DEFAULT 7
);

CREATE TABLE IF NOT EXISTS products (
  sku TEXT PRIMARY KEY,
  asin TEXT,
  name TEXT NOT NULL,
  supplier_id INTEGER REFERENCES suppliers(supplier_id),
  unit_cost REAL,
  case_pack INTEGER NOT NULL DEFAULT 1,
  on_hand INTEGER NOT NULL DEFAULT 0,
  min_level INTEGER NOT NULL DEFAULT 0,
  lead_time_days INTEGER
);

CREATE TABLE IF NOT EXISTS sales (
  sale_id INTEGER PRIMARY KEY AUTOINCREMENT,
  amazon_order_id TEXT NOT NULL,
  sku TEXT NOT NULL REFERENCES products(sku),
  qty INTEGER NOT NULL,
  sold_at TIMESTAMP NOT NULL,
  UNIQUE (amazon_order_id, sku)
);

CREATE TABLE IF NOT EXISTS receipts (
  receipt_id INTEGER PRIMARY KEY AUTOINCREMENT,
  sku TEXT NOT NULL REFERENCES products(sku),
  qty INTEGER NOT NULL,
  received_at TIMESTAMP NOT NULL,
  note TEXT
);

CREATE TABLE IF NOT EXISTS recommendations (
  rec_id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_date DATE NOT NULL,
  sku TEXT NOT NULL REFERENCES products(sku),
  days_of_stock_left REAL,
  reorder_qty INTEGER,
  order_by DATE,
  urgency TEXT,
  reason TEXT,
  source TEXT NOT NULL DEFAULT 'formula'
);

CREATE INDEX IF NOT EXISTS ix_sales_sku_date ON sales (sku, sold_at);
CREATE INDEX IF NOT EXISTS ix_recs_run_date ON recommendations (run_date);
