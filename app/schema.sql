-- Construction Site Management System - database schema (SQLite flavour)
--
-- Portability notes for a later move to PostgreSQL:
--   * INTEGER PRIMARY KEY AUTOINCREMENT  ->  BIGINT GENERATED ALWAYS AS IDENTITY
--   * TEXT dates ('YYYY-MM-DD')          ->  DATE   (ISO strings sort correctly, so queries stay the same)
--   * REAL / NUMERIC money columns       ->  NUMERIC(12,2)
--   * 0/1 flags                          ->  BOOLEAN
--   * "?" placeholders                   ->  "%s" (change only in app/db.py)
-- Everything else is plain ANSI SQL on purpose.

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE,
    full_name     TEXT    NOT NULL,
    password_hash TEXT    NOT NULL,
    role          TEXT    NOT NULL CHECK (role IN ('admin', 'site_manager')),
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS sites (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE,
    location   TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'completed')),
    is_active  INTEGER NOT NULL DEFAULT 1,
    start_date TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Which sites a Site Manager may see. Admins see every site (no rows needed).
CREATE TABLE IF NOT EXISTS user_sites (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, site_id)
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT    PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT    NOT NULL,
    expires_at INTEGER NOT NULL          -- unix seconds
);

CREATE TABLE IF NOT EXISTS idempotency_records (
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    operation_id  TEXT    NOT NULL,
    fingerprint   TEXT    NOT NULL,
    status_code   INTEGER NOT NULL,
    content_type  TEXT    NOT NULL,
    response_body TEXT    NOT NULL,
    created_at    TEXT    NOT NULL,
    PRIMARY KEY (user_id, operation_id)
);

CREATE TABLE IF NOT EXISTS password_reset_tokens (
    token_hash TEXT    PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT    NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_password_reset_user ON password_reset_tokens(user_id);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS departments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id    INTEGER NOT NULL REFERENCES sites(id),
    name       TEXT    NOT NULL,
    created_at TEXT    NOT NULL,
    UNIQUE (site_id, name)
);

CREATE TABLE IF NOT EXISTS employees (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name     TEXT    NOT NULL,
    national_id   TEXT    NOT NULL UNIQUE,
    phone         TEXT    NOT NULL,
    job_role      TEXT    NOT NULL,
    department_id INTEGER NOT NULL REFERENCES departments(id),
    site_id       INTEGER NOT NULL REFERENCES sites(id),
    daily_wage    NUMERIC NOT NULL CHECK (daily_wage > 0),   -- current rate (history below)
    date_joined   TEXT    NOT NULL,
    status        TEXT    NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'removed')),
    removed_on    TEXT,                                      -- soft delete: record is kept
    created_at    TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_employees_site ON employees(site_id, status);

-- Every wage an employee has had. Pay for a day uses the rate in force on that day,
-- so changing a wage never rewrites past pay.
CREATE TABLE IF NOT EXISTS employee_wage_history (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id    INTEGER NOT NULL REFERENCES employees(id),
    daily_wage     NUMERIC NOT NULL CHECK (daily_wage > 0),
    effective_from TEXT    NOT NULL,
    changed_by     INTEGER REFERENCES users(id),
    UNIQUE (employee_id, effective_from)
);

CREATE TABLE IF NOT EXISTS employee_transfers (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id      INTEGER NOT NULL REFERENCES employees(id),
    from_site_id     INTEGER NOT NULL REFERENCES sites(id),
    to_site_id       INTEGER NOT NULL REFERENCES sites(id),
    from_department_id INTEGER NOT NULL REFERENCES departments(id),
    to_department_id   INTEGER NOT NULL REFERENCES departments(id),
    transfer_date    TEXT    NOT NULL,
    notes            TEXT,
    changed_by       INTEGER REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS idx_transfers_emp ON employee_transfers(employee_id);

-- A wage payment settles every unpaid attendance record of one employee in a date range.
-- The amount is a snapshot; voiding a payment (Admin) re-opens those days.
CREATE TABLE IF NOT EXISTS wage_payments (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id  INTEGER NOT NULL REFERENCES employees(id),
    site_id      INTEGER NOT NULL REFERENCES sites(id),
    period_start TEXT    NOT NULL,
    period_end   TEXT    NOT NULL,
    amount       NUMERIC NOT NULL CHECK (amount >= 0),
    days_count   INTEGER NOT NULL,
    paid_on      TEXT    NOT NULL,
    method       TEXT    NOT NULL CHECK (method IN ('cash', 'mpesa', 'bank', 'other')),
    reference    TEXT,
    notes        TEXT,
    paid_by      INTEGER REFERENCES users(id),
    created_at   TEXT    NOT NULL,
    voided_at    TEXT,
    voided_by    INTEGER REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS idx_payments_emp ON wage_payments(employee_id, period_start);
CREATE INDEX IF NOT EXISTS idx_payments_site ON wage_payments(site_id, paid_on);

-- One row per employee per day. site_id / department_id are snapshots of where the
-- person worked that day, so reports stay correct after transfers.
CREATE TABLE IF NOT EXISTS attendance (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id         INTEGER NOT NULL REFERENCES employees(id),
    site_id             INTEGER NOT NULL REFERENCES sites(id),
    department_id       INTEGER NOT NULL REFERENCES departments(id),
    date                TEXT    NOT NULL,
    status              TEXT    NOT NULL CHECK (status IN ('present', 'half_day', 'absent')),
    overtime_hours      REAL    NOT NULL DEFAULT 0 CHECK (overtime_hours >= 0),
    overtime_multiplier REAL    NOT NULL DEFAULT 1.5,
    notes               TEXT,
    marked_by           INTEGER REFERENCES users(id),
    payment_id          INTEGER REFERENCES wage_payments(id),   -- set once the day's wage has been paid
    created_at          TEXT    NOT NULL,
    updated_at          TEXT    NOT NULL,
    UNIQUE (employee_id, date)
);
CREATE INDEX IF NOT EXISTS idx_attendance_site_date ON attendance(site_id, date);
CREATE INDEX IF NOT EXISTS idx_attendance_date ON attendance(date);

CREATE TABLE IF NOT EXISTS materials (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    name             TEXT    NOT NULL,
    unit             TEXT    NOT NULL,
    site_id          INTEGER NOT NULL REFERENCES sites(id),
    quantity_in_stock REAL   NOT NULL DEFAULT 0,
    initial_quantity REAL    NOT NULL DEFAULT 0,   -- stock when the material was registered
    reorder_level    REAL    NOT NULL DEFAULT 0,
    unit_cost        NUMERIC,                      -- optional, for value-of-materials-used
    created_at       TEXT    NOT NULL,
    UNIQUE (site_id, name)
);

CREATE TABLE IF NOT EXISTS material_transactions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    material_id   INTEGER NOT NULL REFERENCES materials(id),
    type          TEXT    NOT NULL CHECK (type IN ('received', 'issued', 'returned')),
    quantity      REAL    NOT NULL CHECK (quantity > 0),
    txn_date      TEXT    NOT NULL,
    department_id INTEGER REFERENCES departments(id),
    person        TEXT,
    notes         TEXT,
    created_by    INTEGER REFERENCES users(id),
    created_at    TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_mtxn_material ON material_transactions(material_id, txn_date);

CREATE TABLE IF NOT EXISTS site_expenses (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id       INTEGER NOT NULL REFERENCES sites(id),
    expense_date  TEXT    NOT NULL,
    category      TEXT    NOT NULL,
    description   TEXT,
    amount        NUMERIC NOT NULL CHECK (amount >= 0),
    payment_method TEXT   NOT NULL DEFAULT 'cash'
        CHECK (payment_method IN ('cash', 'mpesa', 'bank', 'other')),
    reference     TEXT,
    notes         TEXT,
    created_by    INTEGER REFERENCES users(id),
    paid_on       TEXT,
    paid_by       INTEGER REFERENCES users(id),
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_expenses_site_date ON site_expenses(site_id, expense_date);

CREATE TABLE IF NOT EXISTS audit_log (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        TEXT    NOT NULL,
    user_id   INTEGER REFERENCES users(id),
    username  TEXT,
    action    TEXT    NOT NULL,
    entity    TEXT    NOT NULL,
    entity_id INTEGER,
    site_id   INTEGER,
    details   TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts);
CREATE INDEX IF NOT EXISTS idx_audit_entity ON audit_log(entity, entity_id);
