import os
import sys
import tempfile
from pathlib import Path

import pytest

# Demo mode with a throwaway database, set before the app is imported.
_tmp = tempfile.mkdtemp()
os.environ["DB_BACKEND"] = "sqlite"
os.environ["SQLITE_PATH"] = str(Path(_tmp) / "test.db")
os.environ["FORECAST_API_KEY"] = "test-key"
os.environ["AI_MODE"] = "off"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import db  # noqa: E402


@pytest.fixture()
def empty_db():
    db.init_sqlite_schema()
    with db.transaction() as conn:
        for t in ("recommendations", "receipts", "sales", "products", "suppliers"):
            db.execute(conn, f"DELETE FROM {t}")
    yield


@pytest.fixture()
def client(empty_db):
    from app import app

    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c
