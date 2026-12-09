import db
import importer

REPORT = (
    "amazon-order-id\tpurchase-date\torder-status\tsku\tquantity\n"
    "111-1\t2026-12-01T15:00:00+00:00\tShipped\tA\t2\n"
    "111-2\t2026-12-01T16:00:00+00:00\tCancelled\tA\t1\n"
    "111-3\t2026-12-02T10:00:00+00:00\tShipped\tUNKNOWN\t1\n"
    "111-4\t2026-12-02T11:00:00+00:00\tShipped\tA\tnot-a-number\n"
    "111-5\t2026-12-02T12:00:00+00:00\tPending\tA\t1\n"
)


def add_product(sku="A", on_hand=10):
    with db.transaction() as conn:
        db.execute(conn, "INSERT INTO products (sku, name, on_hand) VALUES (?, ?, ?)", (sku, "Test", on_hand))


def on_hand(sku="A"):
    with db.transaction() as conn:
        return db.query_one(conn, "SELECT on_hand FROM products WHERE sku = ?", (sku,))["on_hand"]


def test_import_counts_and_stock(empty_db):
    add_product()
    r = importer.import_report(REPORT.encode())
    assert (r.imported, r.units, r.cancelled, r.bad_rows) == (2, 3, 1, 1)
    assert r.unknown_skus == {"UNKNOWN"}
    assert on_hand() == 7


def test_reimport_is_safe(empty_db):
    add_product()
    importer.import_report(REPORT.encode())
    again = importer.import_report(REPORT.encode())
    assert again.imported == 0 and again.duplicates == 2
    assert on_hand() == 7


def test_csv_and_missing_columns(empty_db):
    add_product()
    csv = "amazon-order-id,purchase-date,order-status,sku,quantity\n9-9,2026-12-03T09:00:00Z,Shipped,A,4\n"
    assert importer.import_report(csv.encode()).units == 4
    try:
        importer.import_report(b"order,sku\n1,A\n")
    except ValueError as e:
        assert "missing column" in str(e)
    else:
        raise AssertionError("expected ValueError")
