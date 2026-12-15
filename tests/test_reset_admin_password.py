from app import db
from app.bootstrap_admin import create_admin
from app.reset_admin_password import reset_admin_password
from app.security import verify_password


def test_reset_admin_password_changes_password_and_revokes_sessions(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "site.db"))
    user_id = create_admin("admin", "Site Owner", "initial-admin-password")
    conn = db.connect()
    try:
        conn.execute(
            "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            ("session-hash", user_id, "2026-01-01T00:00:00", 2_000_000_000),
        )
        conn.commit()
    finally:
        conn.close()

    reset_admin_password("admin", "replacement-admin-password")

    conn = db.connect()
    try:
        user = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
        sessions = conn.execute("SELECT COUNT(*) AS count FROM sessions WHERE user_id = ?", (user_id,)).fetchone()
        assert not verify_password("initial-admin-password", user["password_hash"])
        assert verify_password("replacement-admin-password", user["password_hash"])
        assert sessions["count"] == 0
    finally:
        conn.close()


def test_reset_admin_password_supports_hosted_database(monkeypatch):
    class FakeResult:
        def fetchone(self):
            return {"id": 9}

    class FakeConnection:
        def __init__(self):
            self.calls = []
            self.committed = False
            self.closed = False

        def execute(self, sql, params=()):
            self.calls.append((sql, params))
            return FakeResult()

        def commit(self):
            self.committed = True

        def close(self):
            self.closed = True

    conn = FakeConnection()
    monkeypatch.setattr(db, "POSTGRES", True)
    monkeypatch.setattr(db, "connect", lambda: conn)

    reset_admin_password("admin", "replacement-admin-password")

    assert conn.calls[0] == ("SELECT id FROM users WHERE username = ? AND role = 'admin'", ("admin",))
    assert conn.calls[1][0] == "UPDATE users SET password_hash = ? WHERE id = ?"
    assert verify_password("replacement-admin-password", conn.calls[1][1][0])
    assert conn.calls[2] == ("DELETE FROM sessions WHERE user_id = ?", (9,))
    assert conn.committed and conn.closed
