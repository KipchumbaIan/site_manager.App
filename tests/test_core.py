from datetime import timedelta

from app.utils import today
from conftest import login

T = today()
YESTERDAY = (T - timedelta(days=1)).isoformat()
TODAY = T.isoformat()


def site_by_name(client, h, name):
    return next(s for s in client.get("/api/sites", headers=h).json() if s["name"] == name)


def emp_by_name(client, h, name):
    return next(e for e in client.get("/api/employees", headers=h).json() if e["full_name"] == name)


def mark(client, h, site_id, day, entries):
    return client.put("/api/attendance/sheet", headers=h, json={"site_id": site_id, "date": day, "entries": entries})


# ---------- auth and access ----------
def test_login_and_wrong_password(client):
    assert client.post("/api/auth/login", json={"username": "admin", "password": "nope"}).status_code == 401
    assert client.get("/api/employees").status_code == 401


def test_login_throttle(client):
    for _ in range(5):
        client.post("/api/auth/login", json={"username": "admin", "password": "bad"})
    assert client.post("/api/auth/login", json={"username": "admin", "password": "Admin@12345"}).status_code == 429


def test_manager_sees_only_own_site(client, admin, mgr1):
    assert [s["name"] for s in client.get("/api/sites", headers=mgr1).json()] == ["Riverside Apartments"]
    names = {e["site_name"] for e in client.get("/api/employees", headers=mgr1).json()}
    assert names == {"Riverside Apartments"}
    other = site_by_name(client, admin, "Kitengela Warehouse")["id"]
    assert client.get(f"/api/employees?site_id={other}", headers=mgr1).status_code == 403
    assert client.get(f"/api/attendance/sheet?site_id={other}&date={TODAY}", headers=mgr1).status_code == 403
    assert client.post("/api/sites", headers=mgr1, json={"name": "X Site", "location": "Y Place", "start_date": TODAY}).status_code == 403
    assert client.get("/api/users", headers=mgr1).status_code == 403


def test_manager_can_add_department_only_to_assigned_site(client, admin, mgr1):
    assigned_site = site_by_name(client, mgr1, "Riverside Apartments")
    other_site = site_by_name(client, admin, "Kitengela Warehouse")
    created = client.post("/api/departments", headers=mgr1, json={
        "site_id": assigned_site["id"], "name": "Manager-added team",
    })
    assert created.status_code == 201
    department_id = created.json()["id"]
    assert client.post("/api/departments", headers=mgr1, json={
        "site_id": other_site["id"], "name": "Unauthorized team",
    }).status_code == 403
    assert client.patch(f"/api/departments/{department_id}", headers=mgr1, json={"name": "Renamed team"}).status_code == 403
    assert client.delete(f"/api/departments/{department_id}", headers=mgr1).status_code == 403


def test_manager_cannot_open_other_site_employee(client, admin, mgr1):
    e = emp_by_name(client, admin, "David Kiprop")  # Kitengela
    assert client.get(f"/api/employees/{e['id']}", headers=mgr1).status_code == 404
    assert client.delete(f"/api/employees/{e['id']}", headers=mgr1).status_code == 404


# ---------- employees ----------
def new_emp(client, h, **over):
    site = site_by_name(client, h, "Riverside Apartments")
    dept = next(d for d in client.get(f"/api/departments?site_id={site['id']}", headers=h).json() if d["name"] == "Masonry")
    body = dict(full_name="Test Worker", national_id="12345678", phone="0711222333", job_role="Mason",
                department_id=dept["id"], site_id=site["id"], daily_wage=1000, date_joined=YESTERDAY)
    body.update(over)
    return client.post("/api/employees", headers=h, json=body)


def test_create_employee_validation(client, admin):
    assert new_emp(client, admin).status_code == 201
    assert new_emp(client, admin).status_code == 409                        # duplicate national ID
    assert new_emp(client, admin, national_id="87654321", daily_wage=-5).status_code == 422
    assert new_emp(client, admin, national_id="87654321", daily_wage=0).status_code == 422
    assert new_emp(client, admin, national_id="87654321", daily_wage=100.555).status_code == 422
    assert new_emp(client, admin, national_id="87654321", date_joined=(T + timedelta(days=1)).isoformat()).status_code == 422
    assert new_emp(client, admin, national_id="87654321", phone="abc").status_code == 422
    e = emp_by_name(client, admin, "Test Worker")
    assert e["phone"] == "+254711222333"


def test_department_must_belong_to_site(client, admin):
    other = site_by_name(client, admin, "Kitengela Warehouse")
    r = new_emp(client, admin, department_id=client.get(f"/api/departments?site_id={other['id']}", headers=admin).json()[0]["id"])
    assert r.status_code == 422


def test_search_and_filter(client, admin):
    assert [e["full_name"] for e in client.get("/api/employees?q=kamau", headers=admin).json()] == ["John Kamau"]
    site = site_by_name(client, admin, "Kitengela Warehouse")
    assert len(client.get(f"/api/employees?site_id={site['id']}", headers=admin).json()) == 5
    dept = next(d for d in client.get(f"/api/departments?site_id={site['id']}", headers=admin).json() if d["name"] == "Carpentry")
    assert len(client.get(f"/api/employees?department_id={dept['id']}", headers=admin).json()) == 2


def test_soft_delete_keeps_history_and_leaves_sheet(client, admin):
    e = emp_by_name(client, admin, "Peter Otieno")
    site = e["site_id"]
    assert any(x["employee_id"] == e["id"] for x in
               client.get(f"/api/attendance/sheet?site_id={site}&date={TODAY}", headers=admin).json()["employees"])
    assert client.delete(f"/api/employees/{e['id']}", headers=admin).status_code == 200
    assert not any(x["employee_id"] == e["id"] for x in
                   client.get(f"/api/attendance/sheet?site_id={site}&date={TODAY}", headers=admin).json()["employees"])
    assert all(x["id"] != e["id"] for x in client.get("/api/employees", headers=admin).json())
    removed = client.get("/api/employees?status=removed", headers=admin).json()
    assert [x["full_name"] for x in removed] == ["Peter Otieno"]
    # past attendance is kept and still counted in payroll
    start = (T - timedelta(days=14)).isoformat()
    summary = client.get(f"/api/payroll/summary?start={start}&end={YESTERDAY}", headers=admin).json()
    assert any(x["employee_id"] == e["id"] for x in summary["employees"])
    assert client.post(f"/api/employees/{e['id']}/restore", headers=admin).status_code == 200


def test_edit_employee_details(client, admin):
    e = emp_by_name(client, admin, "John Kamau")
    assert client.patch(f"/api/employees/{e['id']}", headers=admin, json={"job_role": "Foreman"}).status_code == 200
    assert client.get(f"/api/employees/{e['id']}", headers=admin).json()["job_role"] == "Foreman"
    assert client.patch(f"/api/employees/{e['id']}", headers=admin, json={"daily_wage": -1}).status_code == 422
    assert client.patch(f"/api/employees/{e['id']}", headers=admin, json={"national_id": "24567892"}).status_code == 409


def test_transfer(client, admin, mgr1):
    e = emp_by_name(client, admin, "John Kamau")
    site2 = site_by_name(client, admin, "Kitengela Warehouse")
    dept2 = client.get(f"/api/departments?site_id={site2['id']}", headers=admin).json()[0]
    # a manager cannot move someone to a site they do not manage
    assert client.post(f"/api/employees/{e['id']}/transfer", headers=mgr1,
                       json={"site_id": site2["id"], "department_id": dept2["id"]}).status_code == 403
    assert client.post(f"/api/employees/{e['id']}/transfer", headers=admin,
                       json={"site_id": site2["id"], "department_id": dept2["id"]}).status_code == 200
    d = client.get(f"/api/employees/{e['id']}", headers=admin).json()
    assert d["site_id"] == site2["id"] and len(d["transfers"]) == 1
    # mismatched department is rejected
    s1 = site_by_name(client, admin, "Riverside Apartments")
    assert client.post(f"/api/employees/{e['id']}/transfer", headers=admin,
                       json={"site_id": s1["id"], "department_id": dept2["id"]}).status_code == 422


# ---------- attendance + pay rules ----------
def test_pay_rules_and_overtime(client, admin):
    e = new_emp(client, admin, daily_wage=1600)
    eid = e.json()["id"]
    site = site_by_name(client, admin, "Riverside Apartments")["id"]
    d = (T - timedelta(days=1)).isoformat()
    assert mark(client, admin, site, d, [{"employee_id": eid, "status": "present", "overtime_hours": 2}]).status_code == 200
    s = client.get(f"/api/payroll/summary?start={d}&end={d}&site_id={site}", headers=admin).json()
    row = next(x for x in s["employees"] if x["employee_id"] == eid)
    # wage 1600 -> hourly 200 -> overtime 200 x 1.5 x 2 = 600 ; total 2200
    assert (row["base_pay"], row["overtime_pay"], row["total_pay"]) == (1600, 600, 2200)

    mark(client, admin, site, d, [{"employee_id": eid, "status": "half_day"}])
    row = next(x for x in client.get(f"/api/payroll/summary?start={d}&end={d}&site_id={site}", headers=admin).json()["employees"]
               if x["employee_id"] == eid)
    assert row["total_pay"] == 800 and row["half_days"] == 1

    mark(client, admin, site, d, [{"employee_id": eid, "status": "absent"}])
    row = next(x for x in client.get(f"/api/payroll/summary?start={d}&end={d}&site_id={site}", headers=admin).json()["employees"]
               if x["employee_id"] == eid)
    assert row["total_pay"] == 0 and row["absent"] == 1


def test_overtime_on_absent_rejected(client, admin):
    e = emp_by_name(client, admin, "John Kamau")
    r = mark(client, admin, e["site_id"], YESTERDAY, [{"employee_id": e["id"], "status": "absent", "overtime_hours": 2}])
    assert r.status_code == 422


def test_future_date_rejected(client, admin):
    e = emp_by_name(client, admin, "John Kamau")
    tomorrow = (T + timedelta(days=1)).isoformat()
    assert mark(client, admin, e["site_id"], tomorrow, [{"employee_id": e["id"], "status": "present"}]).status_code == 422
    assert client.get(f"/api/attendance/sheet?site_id={e['site_id']}&date={tomorrow}", headers=admin).status_code == 422


def test_no_duplicates_and_past_edit(client, admin, client_db=None):
    e = emp_by_name(client, admin, "Hassan Abdi")
    site = e["site_id"]
    entry = {"employee_id": e["id"], "status": "present"}
    assert mark(client, admin, site, TODAY, [entry]).json()["created"] == 1
    r = mark(client, admin, site, TODAY, [entry]).json()
    assert (r["created"], r["updated"], r["unchanged"]) == (0, 0, 1)         # saving again creates nothing
    assert mark(client, admin, site, TODAY, [entry, entry]).status_code == 422  # duplicate within one request
    # past day can be edited
    assert mark(client, admin, site, YESTERDAY, [{"employee_id": e["id"], "status": "absent"}]).status_code == 200
    r = mark(client, admin, site, YESTERDAY, [{"employee_id": e["id"], "status": "present", "overtime_hours": 1}])
    assert r.json()["updated"] == 1
    from app import db as dbmod
    c = dbmod.connect()
    assert c.execute("SELECT COUNT(*) FROM attendance WHERE employee_id = ? AND date = ?", (e["id"], YESTERDAY)).fetchone()[0] == 1
    c.close()


def test_sheet_mark_all_present_flow(client, admin):
    site = site_by_name(client, admin, "Riverside Apartments")["id"]
    sheet = client.get(f"/api/attendance/sheet?site_id={site}&date={TODAY}", headers=admin).json()
    assert sheet["total"] == 5 and sheet["marked"] == 0
    r = mark(client, admin, site, TODAY, [{"employee_id": x["employee_id"], "status": "present"} for x in sheet["employees"]])
    assert r.json()["created"] == 5
    sheet = client.get(f"/api/attendance/sheet?site_id={site}&date={TODAY}", headers=admin).json()
    assert sheet["marked"] == 5 and all(x["pay"] == x["daily_wage"] for x in sheet["employees"])


def test_cannot_mark_employee_from_another_site(client, admin, mgr1):
    other = emp_by_name(client, admin, "David Kiprop")
    site1 = site_by_name(client, admin, "Riverside Apartments")["id"]
    assert mark(client, mgr1, site1, TODAY, [{"employee_id": other["id"], "status": "present"}]).status_code == 422


def test_cannot_mark_before_joining(client, admin):
    e = new_emp(client, admin, date_joined=YESTERDAY).json()["id"]
    site = site_by_name(client, admin, "Riverside Apartments")["id"]
    old = (T - timedelta(days=5)).isoformat()
    assert mark(client, admin, site, old, [{"employee_id": e, "status": "present"}]).status_code == 422


# ---------- wage changes ----------
def test_wage_change_only_applies_from_today(client, admin):
    e = emp_by_name(client, admin, "John Kamau")        # wage 1500, joined long ago
    site = e["site_id"]
    old_day = (T - timedelta(days=3)).isoformat()
    mark(client, admin, site, old_day, [{"employee_id": e["id"], "status": "present"}])
    mark(client, admin, site, TODAY, [{"employee_id": e["id"], "status": "present"}])
    assert client.patch(f"/api/employees/{e['id']}", headers=admin, json={"daily_wage": 2000}).status_code == 200

    def pay(day):
        s = client.get(f"/api/payroll/summary?start={day}&end={day}&site_id={site}", headers=admin).json()
        return next(x for x in s["employees"] if x["employee_id"] == e["id"])["total_pay"]

    assert pay(old_day) == 1500          # unchanged
    assert pay(TODAY) == 2000            # new rate from the day of change
    d = client.get(f"/api/employees/{e['id']}", headers=admin).json()
    assert d["daily_wage"] == 2000 and len(d["wage_history"]) == 2
    sheet = client.get(f"/api/attendance/sheet?site_id={site}&date={old_day}", headers=admin).json()
    assert next(x for x in sheet["employees"] if x["employee_id"] == e["id"])["daily_wage"] == 1500


def test_overtime_multiplier_setting_not_retroactive(client, admin):
    e = emp_by_name(client, admin, "John Kamau")        # 1500/8 = 187.5/h
    site = e["site_id"]
    mark(client, admin, site, YESTERDAY, [{"employee_id": e["id"], "status": "present", "overtime_hours": 2}])
    assert client.put("/api/settings", headers=admin, json={"overtime_multiplier": 2.0}).status_code == 200
    mark(client, admin, site, TODAY, [{"employee_id": e["id"], "status": "present", "overtime_hours": 2}])

    def ot(day):
        s = client.get(f"/api/payroll/summary?start={day}&end={day}&site_id={site}", headers=admin).json()
        return next(x for x in s["employees"] if x["employee_id"] == e["id"])["overtime_pay"]

    assert ot(YESTERDAY) == 562.5        # 187.5 x 1.5 x 2 (multiplier at the time)
    assert ot(TODAY) == 750.0            # 187.5 x 2.0 x 2


# ---------- audit ----------
def test_audit_log_records_changes(client, admin, mgr1):
    e = emp_by_name(client, admin, "John Kamau")
    mark(client, mgr1, e["site_id"], YESTERDAY, [{"employee_id": e["id"], "status": "absent"}])
    client.patch(f"/api/employees/{e['id']}", headers=admin, json={"daily_wage": 1700})
    log = client.get("/api/audit", headers=admin).json()
    actions = {(l["entity"], l["action"], l["username"]) for l in log}
    assert ("attendance", "update", "manager1") in actions or ("attendance", "create", "manager1") in actions
    assert ("employee", "wage_change", "admin") in actions
    assert client.get("/api/audit", headers=mgr1).status_code == 403


def test_user_management(client, admin):
    site = site_by_name(client, admin, "Riverside Apartments")["id"]
    r = client.post("/api/users", headers=admin, json={"username": "NewMgr", "full_name": "New Manager",
                                                       "password": "Password123", "role": "site_manager", "site_ids": [site]})
    assert r.status_code == 201
    h = login(client, "newmgr", "Password123")
    assert len(client.get("/api/sites", headers=h).json()) == 1
    assert client.post("/api/users", headers=admin, json={"username": "bad", "full_name": "Bad Mgr",
                                                          "password": "Password123", "role": "site_manager", "site_ids": []}).status_code == 422
