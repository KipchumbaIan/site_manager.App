import pytest

from app import db
from app.bootstrap_admin import create_admin
from app.security import verify_password


def test_bootstrap_admin_creates_one_secure_account(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "site.db"))

    user_id = create_admin("Owner.User", "Site Owner", "a-long-unique-password")

    conn = db.connect()
    try:
        user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        assert user["username"] == "owner.user"
        assert user["role"] == "admin"
        assert verify_password("a-long-unique-password", user["password_hash"])
        with pytest.raises(ValueError, match="administrator already exists"):
            create_admin("another.admin", "Another Admin", "another-long-password")
    finally:
        conn.close()
