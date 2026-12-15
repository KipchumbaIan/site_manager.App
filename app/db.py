"""Database access. This is the only module that knows about SQLite.

To move to PostgreSQL later, replace connect() with a psycopg connection (dict rows)
and switch the "?" placeholders to "%s" here; the SQL elsewhere is plain ANSI.
"""
import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = os.environ.get("SITE_DB", str(ROOT / "data" / "site.db"))


def connect() -> sqlite3.Connection:
    if DB_PATH != ":memory:":
        Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if DB_PATH != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
    return conn


def get_db():
    """FastAPI dependency: one connection per request.

    Handlers call db.commit() themselves after writing; anything uncommitted
    (for example because of an error) is rolled back when the connection closes.
    """
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    conn = connect()
    try:
        conn.executescript((Path(__file__).parent / "schema.sql").read_text())
        _migrate(conn)
        conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES ('overtime_multiplier', '1.5')")
        conn.commit()
    finally:
        conn.close()


def _migrate(conn) -> None:
    """Bring a database created by an older version up to date (safe to run every start)."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(attendance)")}
    if "payment_id" not in cols:
        conn.execute("ALTER TABLE attendance ADD COLUMN payment_id INTEGER REFERENCES wage_payments(id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_attendance_payment ON attendance(payment_id)")


def in_clause(ids) -> str:
    """'(?,?,?)' for a list of ids; '(NULL)' (matches nothing) for an empty list."""
    ids = list(ids)
    return "(" + ",".join("?" * len(ids)) + ")" if ids else "(NULL)"
