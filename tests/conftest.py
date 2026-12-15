import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
_tmp = tempfile.mkdtemp()
os.environ["SITE_DB"] = os.path.join(_tmp, "test.db")

import pytest
from fastapi.testclient import TestClient

import seed as seedmod
from app import security
from app.main import app


@pytest.fixture()
def client():
    """Fresh seeded database for every test."""
    seedmod.seed(reset=True)
    security._failures.clear()
    with TestClient(app) as c:
        yield c


def login(client, username="admin", password="Admin@12345"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


@pytest.fixture()
def admin(client):
    return login(client)


@pytest.fixture()
def mgr1(client):
    return login(client, "manager1", "Manager@12345")


@pytest.fixture()
def mgr2(client):
    return login(client, "manager2", "Manager@12345")
