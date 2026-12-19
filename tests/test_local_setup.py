from fastapi.testclient import TestClient

from app import db as dbmod
from app.main import app


def test_standalone_first_run_creates_only_local_admin(monkeypatch, tmp_path):
    monkeypatch.setattr(dbmod, "DB_PATH", str(tmp_path / "standalone.db"))
    monkeypatch.delenv("SITE_MANAGER_LOCAL_APP", raising=False)
    dbmod.init_db()

    with TestClient(app) as client:
        assert client.get("/api/auth/setup-status").json() == {"needs_setup": False}
        assert client.post("/api/auth/setup", json={
            "username": "admin", "full_name": "Local Admin", "password": "Long-Local-Passphrase-23",
        }).status_code == 404

        monkeypatch.setenv("SITE_MANAGER_LOCAL_APP", "1")
        assert client.get("/api/auth/setup-status").json() == {"needs_setup": True}
        created = client.post("/api/auth/setup", json={
            "username": "LocalAdmin", "full_name": "Local Admin", "password": "Long-Local-Passphrase-23",
        })
        assert created.status_code == 200
        token = created.json()["token"]
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()["username"] == "localadmin"
        assert client.get("/api/auth/setup-status").json() == {"needs_setup": False}
        assert client.post("/api/auth/setup", json={
            "username": "another", "full_name": "Another Admin", "password": "Another-Local-Passphrase-24",
        }).status_code == 409
