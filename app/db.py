"""Database access for TGTL Smart Restock.

Two back ends share the same SQL (both use '?' placeholders):
  * DB_BACKEND=sqlite   -> local demo mode, a file on disk, no Azure needed
  * DB_BACKEND=azuresql -> Azure SQL Database, signed in with Microsoft Entra ID
                           (your account locally, the web app's managed identity in Azure)

No passwords are used for Azure SQL. The access token comes from DefaultAzureCredential.
"""
import os
import sqlite3
import struct
from contextlib import contextmanager
from pathlib import Path

SQLITE_SCHEMA = Path(__file__).with_name("schema_sqlite.sql")

# pyodbc connection attribute that accepts an Entra ID access token
SQL_COPT_SS_ACCESS_TOKEN = 1256


def backend() -> str:
    return os.environ.get("DB_BACKEND", "sqlite").lower()


def _sqlite_path() -> str:
    return os.environ.get("SQLITE_PATH", str(Path(__file__).parent / "restock-demo.db"))


def _connect_sqlite():
    # Dates are stored as ISO text in SQLite; helpers in forecast.py parse them.
    conn = sqlite3.connect(_sqlite_path())
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _connect_azuresql():
    # Imported here so demo mode runs without the Azure packages installed.
    import pyodbc
    from azure.identity import DefaultAzureCredential

    server = os.environ["AZURE_SQL_SERVER"]      # e.g. sql-tgtl-restock.database.windows.net
    database = os.environ["AZURE_SQL_DATABASE"]  # e.g. tgtlrestock
    conn_str = (
        "Driver={ODBC Driver 18 for SQL Server};"
        f"Server=tcp:{server},1433;Database={database};"
        "Encrypt=yes;TrustServerCertificate=no;"
        # Serverless databases auto-pause; the first connection can take ~60 s to resume.
        "Connection Timeout=60"
    )
    credential = DefaultAzureCredential(exclude_interactive_browser_credential=False)
    token = credential.get_token("https://database.windows.net/.default").token
    token_bytes = token.encode("UTF-16-LE")
    token_struct = struct.pack(f"<I{len(token_bytes)}s", len(token_bytes), token_bytes)
    return pyodbc.connect(conn_str, attrs_before={SQL_COPT_SS_ACCESS_TOKEN: token_struct})


def connect(attempts: int = 4):
    """Connect, retrying while a paused serverless database wakes up (can take ~1 minute)."""
    if backend() != "azuresql":
        return _connect_sqlite()
    import time

    for attempt in range(1, attempts + 1):
        try:
            return _connect_azuresql()
        except Exception:
            if attempt == attempts:
                raise
            time.sleep(10 * attempt)


@contextmanager
def transaction():
    """One unit of work: everything inside commits together, or nothing does."""
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def query(conn, sql, params=()):
    """Run a SELECT and return a list of dicts."""
    cur = conn.cursor()
    cur.execute(sql, params)
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def query_one(conn, sql, params=()):
    rows = query(conn, sql, params)
    return rows[0] if rows else None


def execute(conn, sql, params=()):
    cur = conn.cursor()
    cur.execute(sql, params)
    return cur.rowcount


def execute_many(conn, sql, rows):
    """Insert many rows in one round trip where the driver supports it (pyodbc)."""
    if not rows:
        return
    cur = conn.cursor()
    if hasattr(cur, "fast_executemany"):
        cur.fast_executemany = True
    cur.executemany(sql, rows)


def init_sqlite_schema():
    """Create the demo tables if they don't exist (sqlite only)."""
    if backend() != "sqlite":
        return
    conn = _connect_sqlite()
    try:
        conn.executescript(SQLITE_SCHEMA.read_text())
        conn.commit()
    finally:
        conn.close()
