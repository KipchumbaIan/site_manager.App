import sqlite3
from datetime import timedelta

from app import db as dbmod
from app.utils import today
from test_core import TODAY, emp_by_name, mark, new_emp, site_by_name
from test_reports_inventory import fixed_week

T = today()


def pay(client, h, start, end, **extra):
    return client.post("/api/payments", headers=h, json={"start": start, "end": end, "method": "cash", **extra})


def john_row(client, h, start, end, site):
    s = client.get(f"/api/payroll/summary?start={start}&end={end}&site_id={site}", headers=h).json()
    return s, next(x for x in s["employees"] if x["full_name"] == "John Kamau")


# ---------- paying ----------
def test_pay_settles_period_and_cannot_be_paid_twice(client, admin):
    e, d = fixed_week(client, admin)        # John: 2062.5 + 750 + 0 + 1500 = 4312.5 over four days
    lo, hi = min(d), max(d)
    r = pay(client, admin, lo, hi, site_id=e["site_id"], employee_ids=[e["id"]])
    assert r.status_code == 201
    assert r.json() == {"payments": 1, "workers": 1, "days": 3, "total": 4312.5}     # the absent day has no pay
    s, row = john_row(client, admin, lo, hi, e["site_id"])
    assert (row["total_pay"], row["paid_pay"], row["unpaid_pay"]) == (4312.5, 4312.5, 0)
    assert s["grand_total"]["paid_pay"] >= 4312.5 and s["grand_total"]["unpaid_pay"] >= 0
    again = pay(client, admin, lo, hi, site_id=e["site_id"], employee_ids=[e["id"]])
    assert again.status_code == 422 and "Nothing to pay" in again.json()["detail"]


def test_only_selected_workers_are_paid(client, admin):
    e, d = fixed_week(client, admin)
    other = emp_by_name(client, admin, "Peter Otieno")
    lo, hi = min(d), max(d)
    pay(client, admin, lo, hi, site_id=e["site_id"], employee_ids=[e["id"]])
    s = client.get(f"/api/payroll/summary?start={lo}&end={hi}&site_id={e['site_id']}", headers=admin).json()
    p = next(x for x in s["employees"] if x["employee_id"] == other["id"])
    assert p["paid_pay"] == 0 and p["unpaid_pay"] == p["total_pay"] > 0


def test_pay_everyone_in_scope_and_dashboard_balance(client, admin):
    before = client.get("/api/dashboard", headers=admin).json()["totals"]["wages_payable"]
    start = (T - timedelta(days=14)).isoformat()
    r = pay(client, admin, start, (T - timedelta(days=1)).isoformat())
    assert r.status_code == 201 and r.json()["workers"] == 10
    after = client.get("/api/dashboard", headers=admin).json()["totals"]["wages_payable"]
    assert before > 0 and after < before
    # what is on the dashboard is whatever is still unpaid this month, never negative
    assert after >= 0


def test_pay_all_includes_and_settles_site_expenses(client, admin):
    site = site_by_name(client, admin, "Riverside Apartments")
    expense = client.post("/api/expenses", headers=admin, json={
        "site_id": site["id"], "expense_date": TODAY, "category": "Equipment",
        "amount": 4250.50, "payment_method": "cash",
    })
    assert expense.status_code == 201
    eid = expense.json()["id"]

    r = pay(client, admin, TODAY, TODAY, site_id=site["id"], include_expenses=True, method="mpesa")
    assert r.status_code == 201
    assert r.json()["expenses"] == 1
    assert r.json()["expenses_total"] == 4250.5
    assert r.json()["total"] == r.json()["wage_total"] + 4250.5

    entry = client.get(f"/api/expenses?site_id={site['id']}&start={TODAY}&end={TODAY}", headers=admin).json()["expenses"][0]
    assert entry["id"] == eid and entry["paid_on"] == TODAY and entry["payment_method"] == "mpesa"
    assert client.patch(f"/api/expenses/{eid}", headers=admin, json={"amount": 5000}).status_code == 409
    assert client.delete(f"/api/expenses/{eid}", headers=admin).status_code == 409
    payment_report = client.get(f"/api/payments?start={TODAY}&end={TODAY}&site_id={site['id']}", headers=admin).json()
    assert len(payment_report) == 1
    assert payment_report[0]["type"] == "expense" and payment_report[0]["amount"] == 4250.5

    report = client.get(f"/api/reports/payroll?start={TODAY}&end={TODAY}&site_id={site['id']}", headers=admin).json()
    assert report["expenses"]["total"] == report["expenses"]["paid"] == 4250.5
    assert report["expenses"]["unpaid"] == 0
    assert report["sites"][0]["total_site_cost"] == report["sites"][0]["total_pay"] + 4250.5
    again = pay(client, admin, TODAY, TODAY, site_id=site["id"], include_expenses=True)
    assert again.status_code == 422


def test_payment_validation(client, admin):
    e, d = fixed_week(client, admin)
    lo, hi = min(d), max(d)
    assert pay(client, admin, hi, lo).status_code == 422                                   # end before start
    assert pay(client, admin, lo, hi, paid_on=(T + timedelta(days=1)).isoformat()).status_code == 422
    assert client.post("/api/payments", headers=admin, json={"start": lo, "end": hi, "method": "barter"}).status_code == 422
    assert pay(client, admin, lo, hi, site_id=e["site_id"], employee_ids=[e["id"]], method="mpesa",
               reference="QWE123XYZ", paid_on=TODAY).status_code == 201
    listed = client.get(f"/api/payments?start={lo}&end={hi}", headers=admin).json()
    assert listed[0]["method"] == "mpesa" and listed[0]["reference"] == "QWE123XYZ" and listed[0]["full_name"] == "John Kamau"


def test_manager_can_only_pay_own_site(client, admin, mgr1):
    start = (T - timedelta(days=14)).isoformat()
    end = (T - timedelta(days=1)).isoformat()
    other = site_by_name(client, admin, "Kitengela Warehouse")["id"]
    assert pay(client, mgr1, start, end, site_id=other).status_code == 403
    r = pay(client, mgr1, start, end)
    assert r.status_code == 201 and r.json()["workers"] == 5                                # Riverside only
    s = client.get(f"/api/payroll/summary?start={start}&end={end}&site_id={other}", headers=admin).json()
    assert s["grand_total"]["paid_pay"] == 0 and s["grand_total"]["unpaid_pay"] > 0


# ---------- paid days are protected ----------
def test_paid_days_are_locked_but_absent_days_stay_editable(client, admin):
    e, d = fixed_week(client, admin)
    lo, hi = min(d), max(d)
    pay(client, admin, lo, hi, site_id=e["site_id"], employee_ids=[e["id"]])
    site, eid = e["site_id"], e["id"]
    sheet = client.get(f"/api/attendance/sheet?site_id={site}&date={d[0]}", headers=admin).json()
    assert next(x for x in sheet["employees"] if x["employee_id"] == eid)["paid"] is True
    r = mark(client, admin, site, d[0], [{"employee_id": eid, "status": "absent"}])
    assert r.status_code == 409 and "already been paid" in r.json()["detail"]
    # re-saving the unchanged sheet is harmless
    same = mark(client, admin, site, d[0], [{"employee_id": eid, "status": "present", "overtime_hours": 2}])
    assert same.status_code == 200 and same.json()["unchanged"] == 1
    # the absent day was never paid: fixing it creates a new balance
    assert mark(client, admin, site, d[2], [{"employee_id": eid, "status": "present"}]).status_code == 200
    _, row = john_row(client, admin, lo, hi, site)
    assert row["unpaid_pay"] == 1500 and row["paid_pay"] == 4312.5


def test_void_reopens_days(client, admin, mgr1):
    e, d = fixed_week(client, admin)
    lo, hi = min(d), max(d)
    pay(client, admin, lo, hi, site_id=e["site_id"], employee_ids=[e["id"]])
    pid = client.get(f"/api/payments?start={lo}&end={hi}", headers=admin).json()[0]["id"]
    assert client.post(f"/api/payments/{pid}/void", headers=mgr1).status_code == 403
    assert client.post(f"/api/payments/{pid}/void", headers=admin).status_code == 200
    assert client.post(f"/api/payments/{pid}/void", headers=admin).status_code == 409
    _, row = john_row(client, admin, lo, hi, e["site_id"])
    assert row["paid_pay"] == 0 and row["unpaid_pay"] == 4312.5
    assert mark(client, admin, e["site_id"], d[0], [{"employee_id": e["id"], "status": "absent"}]).status_code == 200
    assert client.get(f"/api/payments?start={lo}&end={hi}", headers=admin).json()[0]["voided"] is True
    assert pay(client, admin, lo, hi, site_id=e["site_id"], employee_ids=[e["id"]]).status_code == 201   # can pay again


def test_payments_are_audited(client, admin):
    e, d = fixed_week(client, admin)
    pay(client, admin, min(d), max(d), site_id=e["site_id"], employee_ids=[e["id"]])
    log = client.get("/api/audit?entity=wage_payment", headers=admin).json()
    assert log and log[0]["action"] == "pay" and "4312.5" in log[0]["details"]


def test_documents_show_paid_and_balance(client, admin):
    e, d = fixed_week(client, admin)
    lo, hi = min(d), max(d)
    pay(client, admin, lo, hi, site_id=e["site_id"], employee_ids=[e["id"]])
    csv = client.get(f"/api/reports/payroll?start={lo}&end={hi}&site_id={e['site_id']}&format=csv", headers=admin).content.decode("utf-8-sig")
    assert "Balance due (KES)" in csv.splitlines()[0]
    assert any(l.startswith("John Kamau") and l.rstrip().endswith("4312.5,4312.5,0.0") or l.startswith("John Kamau") and "4312.5,4312.5,0" in l
               for l in csv.splitlines())
    q = f"start={lo}&end={hi}"
    for url in (f"/api/reports/payroll?{q}&format=pdf", f"/api/reports/paysheet?{q}&site_id={e['site_id']}",
                f"/api/reports/payslip?{q}&employee_id={e['id']}"):
        r = client.get(url, headers=admin)
        assert r.status_code == 200 and r.content.startswith(b"%PDF"), url


def test_old_database_is_upgraded():
    """A database made before payments existed gains the new column without losing rows."""
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE sites (id INTEGER PRIMARY KEY)")
    c.execute("CREATE TABLE attendance (id INTEGER PRIMARY KEY, employee_id INTEGER, date TEXT)")
    c.execute("INSERT INTO attendance VALUES (1, 1, '2026-01-01')")
    dbmod._migrate(c)
    dbmod._migrate(c)                                   # running twice is harmless
    assert "payment_id" in {r["name"] for r in c.execute("PRAGMA table_info(attendance)")}
    assert c.execute("SELECT COUNT(*) FROM attendance").fetchone()[0] == 1


# ---------- removing sites and departments ----------
def test_delete_unused_site_and_department(client, admin):
    sid = client.post("/api/sites", headers=admin, json={"name": "Mistake Site", "location": "Nowhere", "start_date": TODAY}).json()["id"]
    did = client.post("/api/departments", headers=admin, json={"site_id": sid, "name": "Painting"}).json()["id"]
    assert client.delete(f"/api/departments/{did}", headers=admin).status_code == 200
    did2 = client.post("/api/departments", headers=admin, json={"site_id": sid, "name": "Roofing"}).json()["id"]
    assert client.delete(f"/api/sites/{sid}", headers=admin).status_code == 200          # takes its empty departments along
    assert all(s["id"] != sid for s in client.get("/api/sites", headers=admin).json())
    assert all(d["id"] != did2 for d in client.get("/api/departments", headers=admin).json())
    assert client.delete(f"/api/sites/{sid}", headers=admin).status_code == 404


def test_cannot_delete_site_or_department_with_history(client, admin, mgr1):
    s = site_by_name(client, admin, "Riverside Apartments")
    r = client.delete(f"/api/sites/{s['id']}", headers=admin)
    assert r.status_code == 409 and "worker" in r.json()["detail"] and "Completed" in r.json()["detail"]
    dep = next(d for d in client.get(f"/api/departments?site_id={s['id']}", headers=admin).json() if d["name"] == "Masonry")
    r = client.delete(f"/api/departments/{dep['id']}", headers=admin)
    assert r.status_code == 409 and "worker" in r.json()["detail"]
    assert client.delete(f"/api/sites/{s['id']}", headers=mgr1).status_code == 403
    assert client.delete(f"/api/departments/{dep['id']}", headers=mgr1).status_code == 403
    assert len(client.get("/api/sites", headers=admin).json()) == 2                      # nothing was lost


def test_site_with_only_a_removed_worker_still_cannot_be_deleted(client, admin):
    sid = client.post("/api/sites", headers=admin, json={"name": "Temp Site", "location": "Somewhere", "start_date": TODAY}).json()["id"]
    did = client.post("/api/departments", headers=admin, json={"site_id": sid, "name": "Masonry"}).json()["id"]
    eid = new_emp(client, admin, site_id=sid, department_id=did, national_id="55555555").json()["id"]
    client.delete(f"/api/employees/{eid}", headers=admin)                                 # soft-deleted, history kept
    assert client.delete(f"/api/sites/{sid}", headers=admin).status_code == 409
