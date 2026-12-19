"""Database access for local SQLite and hosted PostgreSQL deployments."""
import os
import re
import sqlite3
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = os.environ.get("SITE_DB", str(ROOT / "data" / "site.db"))
DATABASE_URL = os.environ.get("DATABASE_URL")
POSTGRES = bool(DATABASE_URL)
IntegrityError = (sqlite3.IntegrityError, psycopg.IntegrityError)

_ID_TABLES = {
    "audit_log", "attendance", "departments", "employee_transfers", "employee_wage_history",
    "employees", "material_transactions", "materials", "sites", "site_expenses", "users", "wage_payments",
}


class _Cursor:
    def __init__(self, cursor, lastrowid=None, first_row=None):
        self._cursor = cursor
        self.lastrowid = lastrowid
        self._first_row = first_row

    def fetchone(self):
        if self._first_row is not None:
            row, self._first_row = self._first_row, None
            return row
        return self._cursor.fetchone()

    def fetchall(self):
        rows = self._cursor.fetchall()
        if self._first_row is not None:
            rows.insert(0, self._first_row)
            self._first_row = None
        return rows

    def __iter__(self):
        if self._first_row is not None:
            yield self._first_row
            self._first_row = None
        yield from self._cursor

    @property
    def rowcount(self):
        return self._cursor.rowcount


class Connection:
    def __init__(self, raw, postgres=False):
        self._raw = raw
        self.is_postgres = postgres

    def execute(self, sql, params=()):
        if not self.is_postgres:
            return self._raw.execute(sql, params)

        statement = sql.strip()
        if statement.upper() == "BEGIN IMMEDIATE":
            statement = "BEGIN"
        statement = statement.replace("?", "%s")
        match = re.match(r'INSERT\s+INTO\s+"?([a-z_]+)"?', statement, re.IGNORECASE)
        if match and match.group(1).lower() in _ID_TABLES and " RETURNING " not in statement.upper():
            cursor = self._raw.execute(statement + " RETURNING id", params)
            row = cursor.fetchone()
            return _Cursor(cursor, lastrowid=row["id"], first_row=row)
        return self._raw.execute(statement, params)

    def executescript(self, script):
        if not self.is_postgres:
            return self._raw.executescript(script)
        for statement in script.split(";"):
            if statement.strip():
                self.execute(statement)

    def commit(self):
        self._raw.commit()

    def rollback(self):
        self._raw.rollback()

    def close(self):
        self._raw.close()


def connect() -> Connection:
    if POSTGRES:
        if not DATABASE_URL.startswith(("postgres://", "postgresql://")):
            raise ValueError("DATABASE_URL must use the postgres:// or postgresql:// scheme")
        raw = psycopg.connect(
            DATABASE_URL, row_factory=dict_row, connect_timeout=10, prepare_threshold=None
        )
        return Connection(raw, postgres=True)
    if DB_PATH != ":memory:":
        Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if DB_PATH != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
    return Connection(conn)


def get_db():
    """FastAPI dependency: one connection per request."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    conn = connect()
    try:
        schema_name = "schema_postgres.sql" if POSTGRES else "schema.sql"
        conn.executescript((Path(__file__).parent / schema_name).read_text(encoding="utf-8"))
        _migrate(conn)
        conn.execute(
            "INSERT INTO settings(key, value) VALUES ('overtime_multiplier', '1.5') "
            "ON CONFLICT(key) DO NOTHING"
        )
        conn.commit()
    finally:
        conn.close()


def _migrate(conn) -> None:
    """Bring a database created by an older version up to date."""
    if POSTGRES:
        conn.execute("ALTER TABLE sites ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE")
        conn.execute(
            "ALTER TABLE attendance ADD COLUMN IF NOT EXISTS "
            "payment_id INTEGER REFERENCES wage_payments(id)"
        )
        if conn.execute("SELECT to_regclass('site_expenses') AS table_name").fetchone()["table_name"]:
            conn.execute("ALTER TABLE site_expenses ADD COLUMN IF NOT EXISTS paid_on TEXT")
            conn.execute(
                "ALTER TABLE site_expenses ADD COLUMN IF NOT EXISTS "
                "paid_by INTEGER REFERENCES users(id)"
            )
            expense_columns = (
                ("expense_date", "TEXT"),
                ("category", "TEXT"),
                ("description", "TEXT"),
                ("amount", "NUMERIC"),
                ("payment_method", "TEXT"),
                ("reference", "TEXT"),
                ("notes", "TEXT"),
                ("created_by", "INTEGER REFERENCES users(id)"),
                ("created_at", "TEXT"),
                ("updated_at", "TEXT"),
            )
            for column, column_type in expense_columns:
                conn.execute(
                    f"ALTER TABLE site_expenses ADD COLUMN IF NOT EXISTS "
                    f"{column} {column_type}"
                )
            conn.execute(
                "ALTER TABLE site_expenses ALTER COLUMN payment_method SET DEFAULT 'cash'"
            )
    else:
        site_cols = {r["name"] for r in conn.execute("PRAGMA table_info(sites)")}
        if "is_active" not in site_cols:
            conn.execute("ALTER TABLE sites ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1")
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(attendance)")}
        if "payment_id" not in cols:
            conn.execute("ALTER TABLE attendance ADD COLUMN payment_id INTEGER REFERENCES wage_payments(id)")
        tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "site_expenses" in tables:
            expense_cols = {r["name"] for r in conn.execute("PRAGMA table_info(site_expenses)")}
            if "paid_on" not in expense_cols:
                conn.execute("ALTER TABLE site_expenses ADD COLUMN paid_on TEXT")
            if "paid_by" not in expense_cols:
                conn.execute("ALTER TABLE site_expenses ADD COLUMN paid_by INTEGER REFERENCES users(id)")
            expense_columns = (
                ("expense_date", "TEXT"),
                ("category", "TEXT"),
                ("description", "TEXT"),
                ("amount", "NUMERIC"),
                ("payment_method", "TEXT"),
                ("reference", "TEXT"),
                ("notes", "TEXT"),
                ("created_by", "INTEGER REFERENCES users(id)"),
                ("created_at", "TEXT"),
                ("updated_at", "TEXT"),
            )
            for column, column_type in expense_columns:
                if column not in expense_cols:
                    default = " DEFAULT 'cash'" if column == "payment_method" else ""
                    conn.execute(
                        f"ALTER TABLE site_expenses ADD COLUMN {column} {column_type}{default}"
                    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_attendance_payment ON attendance(payment_id)")


def in_clause(ids) -> str:
    """'(?,?,?)' for a list of ids; '(NULL)' (matches nothing) for an empty list."""
    ids = list(ids)
    return "(" + ",".join("?" * len(ids)) + ")" if ids else "(NULL)"
