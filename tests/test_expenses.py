import sqlite3
import tempfile
from pathlib import Path

from app.db import Connection, _migrate
from app.utils import today
from test_core import YESTERDAY, emp_by_name, site_by_name


def test_expense_crud_and_site_scope(client, admin, mgr1):
    site = site_by_name(client, admin, "Riverside Apartments")
    other = site_by_name(client, admin, "Kitengela Warehouse")

    created = client.post("/api/expenses", headers=admin, json={
        "site_id": site["id"], "expense_date": YESTERDAY, "category": "Transport",
        "description": "Delivery of equipment", "amount": 12500.50,
        "payment_method": "mpesa", "reference": "QWE123",
    })
    assert created.status_code == 201
    expense_id = created.json()["id"]

    data = client.get(f"/api/expenses?site_id={site['id']}&start={YESTERDAY}&end={today().isoformat()}", headers=mgr1).json()
    assert data["total"] == 12500.5
    assert data["expenses"][0]["category"] == "Transport"

    assert client.patch(f"/api/expenses/{expense_id}", headers=mgr1, json={
        "category": "Fuel", "amount": 13000, "notes": "Corrected amount",
    }).status_code == 200
    updated = client.get(f"/api/expenses?site_id={site['id']}", headers=admin).json()["expenses"][0]
    assert updated["category"] == "Fuel" and updated["amount"] == 13000

    assert client.post("/api/expenses", headers=mgr1, json={
        "site_id": other["id"], "expense_date": YESTERDAY, "category": "Fuel", "amount": 500,
    }).status_code == 403
    assert client.get(f"/api/expenses?site_id={other['id']}", headers=mgr1).status_code == 403
    assert client.get(f"/api/expenses?site_id={other['id']}", headers=admin).json()["expenses"] == []


def test_expense_validation(client, admin):
    site = site_by_name(client, admin, "Riverside Apartments")
    base = {"site_id": site["id"], "expense_date": YESTERDAY, "category": "Other", "amount": 100}
    assert client.post("/api/expenses", headers=admin, json={**base, "amount": 0}).status_code == 422
    assert client.post("/api/expenses", headers=admin, json={**base, "amount": 10.555}).status_code == 422
    assert client.post("/api/expenses", headers=admin, json={**base, "expense_date": "2999-01-01"}).status_code == 422

    created = client.post("/api/expenses", headers=admin, json=base)
    expense_id = created.json()["id"]
    assert client.patch(f"/api/expenses/{expense_id}", headers=admin, json={}).status_code == 422
    legacy = client.post("/api/expenses", headers=admin, json={
        "site_id": site["id"], "date": YESTERDAY, "category": "Transport", "amount": 554.86,
    })
    assert legacy.status_code == 201


def test_migrate_legacy_expense_table():
    with tempfile.TemporaryDirectory() as tmp:
        raw = sqlite3.connect(str(Path(tmp) / "legacy.db"))
        raw.row_factory = sqlite3.Row
        raw.execute("CREATE TABLE sites (id INTEGER PRIMARY KEY)")
        raw.execute("CREATE TABLE attendance (id INTEGER PRIMARY KEY)")
        raw.execute("CREATE TABLE site_expenses (id INTEGER PRIMARY KEY, site_id INTEGER)")
        db = Connection(raw)

        _migrate(db)

        columns = {row[1] for row in db.execute("PRAGMA table_info(site_expenses)").fetchall()}
        assert {"expense_date", "category", "description", "amount", "payment_method",
                "reference", "notes", "created_by", "paid_on", "paid_by",
                "created_at", "updated_at"} <= columns
        db.close()
