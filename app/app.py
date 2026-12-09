"""TGTL Smart Restock: private inventory and reorder planner for Too Good Too Leave LLC.

Run locally (demo mode, no Azure needed):
    flask --app app seed-demo
    flask --app app run
In Azure App Service the same file is started by gunicorn (see infra/main.bicep).
"""
import hmac
import logging
import os
import secrets
from datetime import date, datetime, timedelta, timezone

from flask import Flask, abort, flash, jsonify, redirect, render_template, request, session, url_for

import ai_client
import db
import forecast
import importer

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("restock")


def create_app() -> Flask:
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
    app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024  # 20 MB report upload limit
    app.config["SESSION_COOKIE_SECURE"] = db.backend() == "azuresql"
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    db.init_sqlite_schema()

    # ---------- helpers ----------
    def csrf_token():
        if "_csrf" not in session:
            session["_csrf"] = secrets.token_hex(16)
        return session["_csrf"]

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def check_csrf():
        # API calls are authenticated by key (below); browser form posts need the CSRF token.
        if request.method == "POST" and not request.path.startswith("/api/"):
            sent = request.form.get("_csrf", "")
            if not sent or not hmac.compare_digest(sent, session.get("_csrf", "")):
                abort(400, "Form expired. Go back, refresh the page and try again.")

    @app.context_processor
    def inject_user():
        # App Service Authentication (Easy Auth) adds this header after Entra ID sign-in.
        return {"signed_in_as": request.headers.get("X-MS-CLIENT-PRINCIPAL-NAME", "local demo")}

    def ai_or_none():
        return ai_client.recommend if ai_client.enabled() else None

    # ---------- pages ----------
    @app.get("/")
    def dashboard():
        with db.transaction() as conn:
            products = db.query(conn, "SELECT sku, name, on_hand, min_level FROM products ORDER BY sku")
            latest = db.query_one(conn, "SELECT MAX(run_date) AS d FROM recommendations")
            recs = []
            if latest and latest["d"]:
                recs = db.query(
                    conn,
                    """SELECT r.*, p.name FROM recommendations r JOIN products p ON p.sku = r.sku
                       WHERE r.run_date = ? AND r.urgency IN ('high', 'medium')
                       ORDER BY r.urgency, r.order_by""",
                    (latest["d"],),
                )
            since = (date.today() - timedelta(days=30)).isoformat()
            sold = db.query_one(conn, "SELECT COALESCE(SUM(qty), 0) AS u FROM sales WHERE sold_at >= ?", (since,))
        low = [p for p in products if p["on_hand"] <= p["min_level"]]
        negative = [p for p in products if p["on_hand"] < 0]
        return render_template("dashboard.html", products=products, low=low, negative=negative,
                               recs=recs, run_date=latest["d"] if latest else None,
                               units_30=sold["u"])

    @app.get("/products")
    def products():
        with db.transaction() as conn:
            rows = db.query(
                conn,
                """SELECT p.*, s.name AS supplier FROM products p
                   LEFT JOIN suppliers s ON s.supplier_id = p.supplier_id ORDER BY p.sku""",
            )
        return render_template("products.html", products=rows)

    @app.route("/products/new", methods=["GET", "POST"])
    @app.route("/products/<sku>/edit", methods=["GET", "POST"])
    def product_form(sku=None):
        with db.transaction() as conn:
            suppliers = db.query(conn, "SELECT supplier_id, name FROM suppliers ORDER BY name")
            product = db.query_one(conn, "SELECT * FROM products WHERE sku = ?", (sku,)) if sku else None
            if sku and not product:
                abort(404)
            if request.method == "POST":
                f = request.form
                try:
                    values = (
                        f["name"].strip(), f.get("asin", "").strip() or None,
                        int(f["supplier_id"]) if f.get("supplier_id") else None,
                        float(f["unit_cost"]) if f.get("unit_cost") else None,
                        max(1, int(f.get("case_pack") or 1)),
                        int(f.get("min_level") or 0),
                        int(f["lead_time_days"]) if f.get("lead_time_days") else None,
                    )
                except ValueError:
                    flash("Check the numbers: cost, case pack, minimum and lead time must be numbers.", "error")
                    return render_template("product_form.html", product=f, suppliers=suppliers, editing=bool(sku))
                if sku:
                    db.execute(
                        conn,
                        """UPDATE products SET name=?, asin=?, supplier_id=?, unit_cost=?, case_pack=?,
                           min_level=?, lead_time_days=? WHERE sku=?""",
                        values + (sku,),
                    )
                    flash(f"Saved {sku}.", "ok")
                else:
                    new_sku = f["sku"].strip()
                    if not new_sku or db.query_one(conn, "SELECT sku FROM products WHERE sku = ?", (new_sku,)):
                        flash("SKU is empty or already exists.", "error")
                        return render_template("product_form.html", product=f, suppliers=suppliers, editing=False)
                    db.execute(
                        conn,
                        """INSERT INTO products (sku, name, asin, supplier_id, unit_cost, case_pack,
                           min_level, lead_time_days, on_hand) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (new_sku,) + values + (int(f.get("on_hand") or 0),),
                    )
                    flash(f"Added {new_sku}.", "ok")
                return redirect(url_for("products"))
        return render_template("product_form.html", product=product or {}, suppliers=suppliers, editing=bool(sku))

    @app.route("/suppliers", methods=["GET", "POST"])
    def suppliers():
        with db.transaction() as conn:
            if request.method == "POST":
                f = request.form
                try:
                    lead = int(f.get("default_lead_time_days") or 7)
                except ValueError:
                    lead = 7
                if f.get("name", "").strip():
                    db.execute(
                        conn,
                        "INSERT INTO suppliers (name, email, default_lead_time_days) VALUES (?, ?, ?)",
                        (f["name"].strip(), f.get("email", "").strip() or None, lead),
                    )
                    flash("Supplier added.", "ok")
                return redirect(url_for("suppliers"))
            rows = db.query(conn, "SELECT * FROM suppliers ORDER BY name")
        return render_template("suppliers.html", suppliers=rows)

    @app.route("/receive", methods=["GET", "POST"])
    def receive():
        with db.transaction() as conn:
            if request.method == "POST":
                try:
                    qty = int(request.form["qty"])
                    if qty == 0:
                        raise ValueError
                except ValueError:
                    flash("Enter a whole number of units (negative to correct a miscount).", "error")
                    return redirect(url_for("receive"))
                sku = request.form["sku"]
                note = request.form.get("note", "").strip()[:200] or None
                if not db.query_one(conn, "SELECT sku FROM products WHERE sku = ?", (sku,)):
                    abort(400, "Unknown SKU")
                db.execute(
                    conn,
                    "INSERT INTO receipts (sku, qty, received_at, note) VALUES (?, ?, ?, ?)",
                    (sku, qty, datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ", timespec="seconds"), note),
                )
                db.execute(conn, "UPDATE products SET on_hand = on_hand + ? WHERE sku = ?", (qty, sku))
                flash(f"Recorded {qty} units of {sku}.", "ok")
                return redirect(url_for("receive"))
            skus = db.query(conn, "SELECT sku, name, on_hand FROM products ORDER BY sku")
            recent = db.query(
                conn,
                "SELECT r.*, p.name FROM receipts r JOIN products p ON p.sku = r.sku ORDER BY r.received_at DESC",
            )[:20]
        return render_template("receive.html", skus=skus, recent=recent)

    @app.route("/import", methods=["GET", "POST"])
    def import_orders():
        result = None
        if request.method == "POST":
            upload = request.files.get("report")
            if not upload or not upload.filename:
                flash("Choose the order report file first.", "error")
            else:
                try:
                    result = importer.import_report(upload.read())
                except ValueError as exc:
                    flash(str(exc), "error")
        return render_template("import.html", result=result)

    @app.get("/sales")
    def sales():
        weeks = 8
        start = date.today() - timedelta(days=7 * weeks)
        with db.transaction() as conn:
            rows = db.query(conn, "SELECT sku, qty, sold_at FROM sales WHERE sold_at >= ?", (start.isoformat(),))
            names = {p["sku"]: p["name"] for p in db.query(conn, "SELECT sku, name FROM products")}
        table = {sku: [0] * weeks for sku in names}
        for r in rows:
            w = (forecast.as_date(r["sold_at"]) - start).days // 7
            if r["sku"] in table and 0 <= w < weeks:
                table[r["sku"]][w] += int(r["qty"])
        labels = [(start + timedelta(days=7 * i)).strftime("%b %d") for i in range(weeks)]
        return render_template("sales.html", table=table, names=names, labels=labels)

    @app.get("/recommendations")
    def recommendations():
        with db.transaction() as conn:
            latest = db.query_one(conn, "SELECT MAX(run_date) AS d FROM recommendations")
            recs = []
            if latest and latest["d"]:
                recs = db.query(
                    conn,
                    """SELECT r.*, p.name, p.on_hand FROM recommendations r
                       JOIN products p ON p.sku = r.sku WHERE r.run_date = ?""",
                    (latest["d"],),
                )
        recs.sort(key=lambda r: (forecast.URGENCY_ORDER.get(r["urgency"], 3), str(r["order_by"])))
        return render_template("recommendations.html", recs=recs,
                               run_date=latest["d"] if latest else None, ai_on=ai_client.enabled())

    @app.post("/recommendations/run")
    def run_now():
        result = forecast.run(ai_client=ai_or_none())
        flash(f"Plan updated: {result['subject']} (AI: {result['ai_status']}).", "ok")
        return redirect(url_for("recommendations"))

    @app.get("/inventory-value")
    def inventory_value():
        with db.transaction() as conn:
            rows = db.query(conn, "SELECT sku, name, on_hand, unit_cost FROM products ORDER BY sku")
        for r in rows:
            r["value"] = round(max(r["on_hand"], 0) * float(r["unit_cost"] or 0), 2)
        total = round(sum(r["value"] for r in rows), 2)
        return render_template("inventory_value.html", rows=rows, total=total, today=date.today())

    # ---------- API for the Logic App ----------
    @app.post("/api/run-forecast")
    def api_run_forecast():
        expected = os.environ.get("FORECAST_API_KEY", "")
        sent = request.headers.get("X-Forecast-Key", "")
        if not expected or not hmac.compare_digest(sent, expected):
            abort(401)
        result = forecast.run(ai_client=ai_or_none())
        result["html"] = render_template("email_briefing.html", r=result,
                                         app_url=request.host_url.rstrip("/"))
        return jsonify(result)

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    # ---------- demo data ----------
    @app.cli.command("seed-demo")
    def seed_demo():
        """Load sample products and 90 days of sample Amazon orders (demo mode only)."""
        import sample_data

        sample_data.seed()
        print("Demo data loaded. Run: flask --app app run")

    return app


app = create_app()
