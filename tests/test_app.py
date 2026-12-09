import re
from datetime import date

import db
import sample_data


def csrf(client, path):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="_csrf" value="([0-9a-f]+)"', html).group(1)


def test_pages_load_with_demo_data(client):
    sample_data.seed()
    for path in ("/", "/products", "/products/new", "/receive", "/import", "/sales",
                 "/recommendations", "/inventory-value", "/suppliers", "/healthz"):
        assert client.get(path).status_code == 200, path


def test_forms_need_csrf(client):
    assert client.post("/receive", data={"sku": "x", "qty": "1"}).status_code == 400


def test_receive_adds_stock(client):
    sample_data.seed()
    token = csrf(client, "/receive")
    client.post("/receive", data={"_csrf": token, "sku": "SAMPLE-DISH-32", "qty": "24", "note": "PO 1"})
    with db.transaction() as conn:
        assert db.query_one(conn, "SELECT on_hand FROM products WHERE sku='SAMPLE-DISH-32'")["on_hand"] == 54


def test_api_requires_key(client):
    assert client.post("/api/run-forecast").status_code == 401
    assert client.post("/api/run-forecast", headers={"X-Forecast-Key": "wrong"}).status_code == 401


def test_api_runs_plan_and_returns_email(client):
    sample_data.seed()
    resp = client.post("/api/run-forecast", headers={"X-Forecast-Key": "test-key"})
    body = resp.get_json()
    assert resp.status_code == 200
    assert body["run_date"] == date.today().isoformat()
    assert body["high_count"] >= 1 and body["subject"].startswith("Reorder")
    assert "SAMPLE-DISH-32" in body["html"]
    assert body["ai_status"] == "off"


def test_ai_failure_falls_back(empty_db):
    import forecast

    sample_data.seed()

    def broken(_payload):
        raise TimeoutError("no network")

    result = forecast.run(ai_client=broken)
    assert result["ai_status"].startswith("failed")
    assert all(r["source"] == "formula" for r in result["recommendations"])
