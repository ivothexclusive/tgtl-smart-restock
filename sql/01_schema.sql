-- TGTL Smart Restock: Azure SQL Database schema
-- Run in the Azure portal Query editor (signed in as the Microsoft Entra admin),
-- or with sqlcmd / Azure Data Studio.

CREATE TABLE dbo.suppliers (
  supplier_id INT IDENTITY(1,1) PRIMARY KEY,
  name NVARCHAR(100) NOT NULL,
  email NVARCHAR(200) NULL,
  default_lead_time_days INT NOT NULL CONSTRAINT df_suppliers_lead DEFAULT 7
);

CREATE TABLE dbo.products (
  sku NVARCHAR(50) PRIMARY KEY,            -- Amazon seller SKU
  asin NVARCHAR(20) NULL,
  name NVARCHAR(200) NOT NULL,
  supplier_id INT NULL REFERENCES dbo.suppliers(supplier_id),
  unit_cost DECIMAL(10,2) NULL,
  case_pack INT NOT NULL CONSTRAINT df_products_case DEFAULT 1,
  on_hand INT NOT NULL CONSTRAINT df_products_onhand DEFAULT 0,
  min_level INT NOT NULL CONSTRAINT df_products_min DEFAULT 0,
  lead_time_days INT NULL                  -- NULL = use the supplier default
);

CREATE TABLE dbo.sales (
  sale_id INT IDENTITY(1,1) PRIMARY KEY,
  amazon_order_id NVARCHAR(40) NOT NULL,
  sku NVARCHAR(50) NOT NULL REFERENCES dbo.products(sku),
  qty INT NOT NULL,
  sold_at DATETIME2(0) NOT NULL,           -- UTC
  CONSTRAINT uq_sales_order_sku UNIQUE (amazon_order_id, sku)   -- re-imports never double count
);

CREATE TABLE dbo.receipts (               -- deliveries, restocked returns, count corrections
  receipt_id INT IDENTITY(1,1) PRIMARY KEY,
  sku NVARCHAR(50) NOT NULL REFERENCES dbo.products(sku),
  qty INT NOT NULL,
  received_at DATETIME2(0) NOT NULL,       -- UTC
  note NVARCHAR(200) NULL
);

CREATE TABLE dbo.recommendations (
  rec_id INT IDENTITY(1,1) PRIMARY KEY,
  run_date DATE NOT NULL,
  sku NVARCHAR(50) NOT NULL REFERENCES dbo.products(sku),
  days_of_stock_left DECIMAL(7,1) NULL,
  reorder_qty INT NULL,
  order_by DATE NULL,
  urgency NVARCHAR(10) NULL CHECK (urgency IN ('high', 'medium', 'low')),
  reason NVARCHAR(500) NULL,
  source NVARCHAR(10) NOT NULL CONSTRAINT df_recs_source DEFAULT 'formula'  -- 'ai' or 'formula'
);

CREATE INDEX ix_sales_sku_date ON dbo.sales (sku, sold_at) INCLUDE (qty);
CREATE INDEX ix_recs_run_date ON dbo.recommendations (run_date);
