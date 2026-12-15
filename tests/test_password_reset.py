from hashlib import sha256
from urllib.parse import parse_qs, urlsplit

from app import db
from app.modules import auth


def configure_reset_email(monkeypatch):
    monkeypatch.setenv("ADMIN_RESET_EMAIL", "owner@example.com")
    monkeypatch.setenv("APP_BASE_URL", "https://site-manager.example.com")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USERNAME", "mailer@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "test-only-secret")
    monkeypatch.setenv("SMTP_FROM", "mailer@example.com")
    monkeypatch.setattr(auth, "_reset_requests", {})


def test_email_reset_issues_one_time_token_and_revokes_sessions(client, admin, monkeypatch):
    configure_reset_email(monkeypatch)
    sent = []
    monkeypatch.setattr(auth, "_send_password_reset_email", lambda *args: sent.append(args))

    unknown = client.post("/api/auth/forgot-password", json={"email": "other@example.com"})
    assert unknown.status_code == 200
    assert unknown.json()["message"] == "If that email is configured for the administrator, a reset link will be sent."
    assert sent == []

    requested = client.post("/api/auth/forgot-password", json={"email": " OWNER@example.com "})
    assert requested.status_code == 200
    assert requested.json() == unknown.json()
    assert len(sent) == 1
    assert sent[0][0] == "owner@example.com"
    reset_url = urlsplit(sent[0][1])
    assert reset_url.scheme == "https"
    assert reset_url.netloc == "site-manager.example.com"
    assert reset_url.query == ""
    token = parse_qs(reset_url.fragment)["reset_token"][0]

    reset = client.post("/api/auth/reset-password", json={
        "token": token,
        "new_password": "new-unique-admin-password",
    })
    assert reset.status_code == 200
    assert client.get("/api/auth/me", headers=admin).status_code == 401
    assert client.post("/api/auth/reset-password", json={
        "token": token,
        "new_password": "another-unique-admin-password",
    }).status_code == 400
    assert client.post("/api/auth/login", json={
        "username": "admin",
        "password": "new-unique-admin-password",
    }).status_code == 200


def test_email_reset_rejects_expired_token(client, admin, monkeypatch):
    configure_reset_email(monkeypatch)
    conn = db.connect()
    try:
        user = conn.execute("SELECT id FROM users WHERE username = 'admin'").fetchone()
        token = "expired-reset-token-" + ("x" * 30)
        conn.execute(
            "INSERT INTO password_reset_tokens (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (sha256(token.encode()).hexdigest(), user["id"], "2026-01-01T00:00:00", 1),
        )
        conn.commit()
    finally:
        conn.close()

    result = client.post("/api/auth/reset-password", json={
        "token": token,
        "new_password": "new-unique-admin-password",
    })
    assert result.status_code == 400
    assert client.get("/api/auth/me", headers=admin).status_code == 200
