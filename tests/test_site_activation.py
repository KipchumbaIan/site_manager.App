from test_core import TODAY, YESTERDAY, emp_by_name, mark, new_emp, site_by_name
from test_reports_inventory import mat, txn


def test_deactivated_site_is_read_only_until_reactivated(client, admin):
    site = site_by_name(client, admin, "Riverside Apartments")
    employee = emp_by_name(client, admin, "John Kamau")
    material = mat(client, admin, "Cement")
    expense = client.post("/api/expenses", headers=admin, json={
        "site_id": site["id"], "expense_date": YESTERDAY, "category": "Transport", "amount": 500,
    })
    assert expense.status_code == 201
    assert mark(client, admin, site["id"], YESTERDAY, [
        {"employee_id": employee["id"], "status": "present"},
    ]).status_code == 200

    assert client.patch(f"/api/sites/{site['id']}", headers=admin, json={"is_active": False}).status_code == 200
    assert not site_by_name(client, admin, site["name"])["is_active"]
    dashboard_site = next(
        row for row in client.get("/api/dashboard", headers=admin).json()["sites"]
        if row["id"] == site["id"]
    )
    assert not dashboard_site["is_active"]

    # Historical records remain available on deactivated sites.
    assert client.get(f"/api/employees/{employee['id']}", headers=admin).status_code == 200
    assert client.get(f"/api/materials/{material['id']}/ledger", headers=admin).status_code == 200
    assert client.get(f"/api/expenses?site_id={site['id']}", headers=admin).json()["expenses"]
    sheet = client.get(
        f"/api/attendance/sheet?site_id={site['id']}&date={YESTERDAY}", headers=admin
    )
    assert sheet.status_code == 200
    assert next(row for row in sheet.json()["employees"] if row["employee_id"] == employee["id"])["status"] == "present"

    assert client.post("/api/expenses", headers=admin, json={
        "site_id": site["id"], "expense_date": TODAY, "category": "Fuel", "amount": 200,
    }).status_code == 409
    assert client.patch(f"/api/expenses/{expense.json()['id']}", headers=admin, json={
        "notes": "should be blocked",
    }).status_code == 409
    assert mark(client, admin, site["id"], TODAY, [
        {"employee_id": employee["id"], "status": "present"},
    ]).status_code == 409
    assert txn(client, admin, material["id"], "received", 1).status_code == 409
    assert client.patch(f"/api/employees/{employee['id']}", headers=admin, json={
        "job_role": "Updated role",
    }).status_code == 409
    assert new_emp(client, admin, national_id="99112233").status_code == 409
    assert client.post("/api/departments", headers=admin, json={
        "site_id": site["id"], "name": "Blocked department",
    }).status_code == 409
    assert client.post("/api/materials", headers=admin, json={
        "site_id": site["id"], "name": "Blocked material", "unit": "piece",
    }).status_code == 409
    assert client.post("/api/payments", headers=admin, json={
        "site_id": site["id"], "start": YESTERDAY, "end": TODAY,
    }).status_code == 409

    assert client.patch(f"/api/sites/{site['id']}", headers=admin, json={"is_active": True}).status_code == 200
    dashboard_site = next(
        row for row in client.get("/api/dashboard", headers=admin).json()["sites"]
        if row["id"] == site["id"]
    )
    assert dashboard_site["is_active"]
    assert client.post("/api/expenses", headers=admin, json={
        "site_id": site["id"], "expense_date": TODAY, "category": "Fuel", "amount": 200,
    }).status_code == 201
    assert mark(client, admin, site["id"], TODAY, [
        {"employee_id": employee["id"], "status": "present"},
    ]).status_code == 200
    assert txn(client, admin, material["id"], "received", 1).status_code == 201
