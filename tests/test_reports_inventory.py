import base64
import io
import re
import zlib
from datetime import timedelta

from openpyxl import load_workbook

from app.utils import today
from test_core import TODAY, YESTERDAY, emp_by_name, mark, site_by_name

T = today()
START = (T - timedelta(days=13)).isoformat()


def fixed_week(client, admin):
    """Known attendance for one employee over a fixed period so totals can be checked by hand."""
    e = emp_by_name(client, admin, "John Kamau")    # wage 1500
    site = e["site_id"]
    d = [(T - timedelta(days=i)).isoformat() for i in (1, 2, 3, 4)]
    # clear anything the seed placed on these days for this employee by overwriting
    mark(client, admin, site, d[0], [{"employee_id": e["id"], "status": "present", "overtime_hours": 2}])  # 1500 + 562.5
    mark(client, admin, site, d[1], [{"employee_id": e["id"], "status": "half_day"}])                       # 750
    mark(client, admin, site, d[2], [{"employee_id": e["id"], "status": "absent"}])                         # 0
    mark(client, admin, site, d[3], [{"employee_id": e["id"], "status": "present"}])                        # 1500
    return e, d


# ---------- reports ----------
def test_payroll_report_totals(client, admin):
    e, d = fixed_week(client, admin)
    lo, hi = min(d), max(d)
    r = client.get(f"/api/reports/payroll?start={lo}&end={hi}&site_id={e['site_id']}", headers=admin).json()
    row = next(x for x in r["employees"] if x["employee_id"] == e["id"])
    assert row["present"] == 2 and row["half_days"] == 1 and row["absent"] == 1
    assert row["total_pay"] == 1500 + 562.5 + 750 + 1500
    assert row["attendance_rate"] == round((2 + 0.5) / 4 * 100, 1)
    # grand total equals the sum of employees, departments and sites
    g = r["grand_total"]["total_pay"]
    assert round(sum(x["total_pay"] for x in r["employees"]), 2) == g
    assert round(sum(x["total_pay"] for x in r["departments"]), 2) == g
    assert round(sum(x["total_pay"] for x in r["sites"]), 2) == g


def test_period_shortcuts(client, admin):
    r = client.get("/api/reports/payroll?period=weekly&date=2026-12-10", headers=admin).json()
    assert (r["start"], r["end"]) == ("2026-12-07", "2026-12-13")
    r = client.get("/api/reports/payroll?period=monthly&date=2026-02-15", headers=admin).json()
    assert (r["start"], r["end"]) == ("2026-02-01", "2026-02-28")
    r = client.get("/api/reports/payroll?period=daily&date=2026-12-10", headers=admin).json()
    assert r["start"] == r["end"] == "2026-12-10"
    assert client.get("/api/reports/payroll?start=2026-12-10&end=2026-12-01", headers=admin).status_code == 422
    assert client.get("/api/reports/payroll", headers=admin).status_code == 422


def test_report_scope_for_manager(client, admin, mgr1):
    r = client.get(f"/api/reports/payroll?start={START}&end={YESTERDAY}", headers=mgr1).json()
    assert {s["site_name"] for s in r["sites"]} == {"Riverside Apartments"}
    other = site_by_name(client, admin, "Kitengela Warehouse")["id"]
    assert client.get(f"/api/reports/payroll?start={START}&end={YESTERDAY}&site_id={other}", headers=mgr1).status_code == 403
    full = client.get(f"/api/reports/payroll?start={START}&end={YESTERDAY}", headers=admin).json()
    assert full["grand_total"]["total_pay"] > r["grand_total"]["total_pay"]


def test_exports_open_correctly(client, admin):
    e, d = fixed_week(client, admin)
    q = f"start={min(d)}&end={max(d)}&site_id={e['site_id']}"
    csv = client.get(f"/api/reports/payroll?{q}&format=csv", headers=admin)
    assert csv.status_code == 200 and "attachment" in csv.headers["content-disposition"]
    text = csv.content.decode("utf-8-sig")
    assert "John Kamau" in text and "TOTAL" in text.splitlines()[-1]

    xl = client.get(f"/api/reports/payroll?{q}&format=xlsx", headers=admin)
    wb = load_workbook(io.BytesIO(xl.content))
    assert wb.sheetnames == ["Employees", "Departments", "Sites", "Expenses"]
    emp_sheet = wb["Employees"]
    assert emp_sheet.cell(emp_sheet.max_row, 1).value == "TOTAL"
    assert any(emp_sheet.cell(r, 1).value == "John Kamau" and emp_sheet.cell(r, 14).value == 4312.5
               for r in range(2, emp_sheet.max_row))

    for path in ("payroll", "attendance"):
        pdf = client.get(f"/api/reports/{path}?{q}&format=pdf", headers=admin)
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    ax = client.get(f"/api/reports/attendance?{q}&format=xlsx", headers=admin)
    assert load_workbook(io.BytesIO(ax.content)).sheetnames == ["Per employee", "Per site"]
    assert client.get(f"/api/reports/payroll?{q}&format=exe", headers=admin).status_code == 422


def test_paysheet_and_payslip(client, admin, mgr1):
    e, d = fixed_week(client, admin)
    q = f"start={min(d)}&end={max(d)}"
    expense = client.post("/api/expenses", headers=admin, json={
        "site_id": e["site_id"], "expense_date": min(d), "category": "Transport",
        "description": "Site delivery", "amount": 2750,
    })
    assert expense.status_code == 201
    assert client.put("/api/settings/company", headers=admin, json={
        "company_name": "Northshore Construction",
    }).status_code == 200
    ps = client.get(f"/api/reports/paysheet?{q}&site_id={e['site_id']}", headers=admin)
    assert ps.status_code == 200 and ps.content.startswith(b"%PDF")
    streams = re.findall(rb"stream[\r\n]+(.*?)endstream", ps.content, re.S)
    text = []
    for stream in streams:
        try:
            encoded = stream.strip()
            if encoded.endswith(b"~>"):
                encoded = encoded[:-2]
            text.append(zlib.decompress(base64.a85decode(encoded)))
        except zlib.error:
            text.append(stream)
    extracted = b"\n".join(text)
    assert b"Transport" in extracted and b"GRAND TOTAL" in extracted and b"Northshore Construction" in extracted, (
        len(streams), ps.content[ps.content.find(b"stream") - 40:ps.content.find(b"stream") + 120]
    )
    assert re.search(rb"\b14(?:\.0+)? Tf", extracted)
    one = client.get(f"/api/reports/payslip?{q}&employee_id={e['id']}", headers=admin)
    assert one.status_code == 200 and one.content.startswith(b"%PDF") and "John_Kamau" in one.headers["content-disposition"]
    allslips = client.get(f"/api/reports/payslip?{q}&site_id={e['site_id']}", headers=admin)
    assert allslips.status_code == 200
    assert allslips.content.count(b"/Type /Page\n") >= 2 or len(allslips.content) > len(one.content)
    # a manager cannot print a payslip for someone on another site
    other = emp_by_name(client, admin, "David Kiprop")
    assert client.get(f"/api/reports/payslip?{q}&employee_id={other['id']}", headers=mgr1).status_code == 404


def test_csv_formula_injection_is_neutralised(client, admin):
    e = emp_by_name(client, admin, "John Kamau")
    client.patch(f"/api/employees/{e['id']}", headers=admin, json={"full_name": "=HYPERLINK(1)"})
    mark(client, admin, e["site_id"], YESTERDAY, [{"employee_id": e["id"], "status": "present"}])
    text = client.get(f"/api/reports/payroll?start={YESTERDAY}&end={YESTERDAY}&format=csv", headers=admin).content.decode("utf-8-sig")
    assert "'=HYPERLINK(1)" in text


# ---------- inventory ----------
def mat(client, h, name, site_name="Riverside Apartments"):
    site = site_by_name(client, h, site_name)["id"]
    return next(m for m in client.get(f"/api/materials?site_id={site}", headers=h).json() if m["name"] == name)


def txn(client, h, mid, type_, qty, day=TODAY, **extra):
    return client.post(f"/api/materials/{mid}/transactions", headers=h,
                       json={"type": type_, "quantity": qty, "txn_date": day, **extra})


def test_register_and_running_balance(client, admin):
    site = site_by_name(client, admin, "Riverside Apartments")["id"]
    r = client.post("/api/materials", headers=admin, json={"name": "Nails", "unit": "kg", "site_id": site,
                                                           "reorder_level": 10, "initial_quantity": 5})
    assert r.status_code == 201
    mid = r.json()["id"]
    assert client.post("/api/materials", headers=admin, json={"name": "nails", "unit": "kg", "site_id": site}).status_code in (201, 409)
    assert txn(client, admin, mid, "received", 20).json()["quantity_in_stock"] == 25
    assert txn(client, admin, mid, "issued", 8, person="Foreman Joe").json()["quantity_in_stock"] == 17
    assert txn(client, admin, mid, "returned", 3, notes="unused").json()["quantity_in_stock"] == 20
    led = client.get(f"/api/materials/{mid}/ledger", headers=admin).json()
    assert [t["balance"] for t in led["transactions"]] == [25, 17, 20]
    assert led["material"]["quantity_in_stock"] == 20


def test_validation_and_cannot_go_negative(client, admin):
    m = mat(client, admin, "Paint") if False else mat(client, admin, "Cement")
    assert txn(client, admin, m["id"], "received", 0).status_code == 422
    assert txn(client, admin, m["id"], "received", -4).status_code == 422
    assert txn(client, admin, m["id"], "received", 5, day=(T + timedelta(days=1)).isoformat()).status_code == 422
    assert txn(client, admin, m["id"], "issued", 5).status_code == 422                 # no department or person
    r = txn(client, admin, m["id"], "issued", m["quantity_in_stock"] + 1, person="X")
    assert r.status_code == 422 and "Not enough stock" in r.json()["detail"]
    assert mat(client, admin, "Cement")["quantity_in_stock"] == m["quantity_in_stock"]      # unchanged


def test_backdated_issue_cannot_overdraw_history(client, admin):
    m = mat(client, admin, "Cement")      # received 400 sixty days ago, so issuing 450 forty days ago must fail
    day = (T - timedelta(days=50)).isoformat()
    assert txn(client, admin, m["id"], "issued", 450, day=day, person="X").status_code == 422
    assert txn(client, admin, m["id"], "issued", 20, day=day, person="X").status_code == 201


def test_department_must_match_site(client, admin):
    m = mat(client, admin, "Cement")
    other = site_by_name(client, admin, "Kitengela Warehouse")["id"]
    dep = client.get(f"/api/departments?site_id={other}", headers=admin).json()[0]["id"]
    assert txn(client, admin, m["id"], "issued", 1, department_id=dep).status_code == 422


def test_low_stock_alert(client, admin, mgr1, mgr2):
    # seed: Riverside cement 40 vs reorder 50 and steel 50 vs 100 are low; sand 13 vs 10 is fine
    low = {a["name"] for a in client.get("/api/materials/alerts", headers=admin).json()}
    assert low == {"Cement", "Steel bars Y12"}
    sand = mat(client, admin, "River sand")
    assert not sand["low_stock"] and sand["quantity_in_stock"] == 13
    assert txn(client, admin, sand["id"], "issued", 5, person="Gang A").json()["low_stock"] is True   # 8 < 10
    assert mat(client, admin, "River sand")["low_stock"]
    assert "River sand" in {a["name"] for a in client.get("/api/materials/alerts", headers=mgr1).json()}
    assert client.get("/api/materials/alerts", headers=mgr2).json() == []
    # receiving stock clears the alert
    assert txn(client, admin, sand["id"], "received", 20).json()["low_stock"] is False


def test_inventory_report_opening_and_closing(client, admin):
    m = mat(client, admin, "Cement")
    start, end = (T - timedelta(days=25)).isoformat(), (T - timedelta(days=10)).isoformat()
    r = client.get(f"/api/materials/report/summary?start={start}&end={end}&site_id={m['site_id']}", headers=admin).json()
    row = next(x for x in r["materials"] if x["name"] == "Cement")
    # received 400 (60 days ago), issued 120 (40 days ago) -> opening 280
    # in range: issued 150 (20 days ago), returned 10 (18 days ago) -> closing 140; later issue of 100 is outside
    assert row["opening"] == 280 and row["issued"] == 150 and row["received"] == 0 and row["returned"] == 10
    assert row["closing"] == 280 + 0 + 10 - 150 == 140
    assert row["value_used"] == (150 - 10) * 780
    for fmt in ("csv", "xlsx", "pdf"):
        assert client.get(f"/api/materials/report/summary?start={start}&end={end}&format={fmt}", headers=admin).status_code == 200


def test_manager_site_isolation_for_materials(client, admin, mgr1):
    other = mat(client, admin, "Timber 2x4", "Kitengela Warehouse")
    assert txn(client, mgr1, other["id"], "received", 5).status_code == 404
    assert client.get(f"/api/materials/{other['id']}/ledger", headers=mgr1).status_code == 404
    site2 = site_by_name(client, admin, "Kitengela Warehouse")["id"]
    assert client.post("/api/materials", headers=mgr1, json={"name": "Sand", "unit": "t", "site_id": site2}).status_code == 403


def test_stock_changes_are_audited(client, admin, mgr1):
    m = mat(client, mgr1, "Cement")
    txn(client, mgr1, m["id"], "issued", 1, person="Gang A")
    log = client.get("/api/audit?entity=stock", headers=admin).json()
    assert log and log[0]["username"] == "manager1" and log[0]["action"] == "issued"


# ---------- dashboard + multi-site ----------
def test_dashboard(client, admin, mgr1):
    riverside = site_by_name(client, admin, "Riverside Apartments")
    unpaid = client.post("/api/expenses", headers=admin, json={
        "site_id": riverside["id"], "expense_date": YESTERDAY, "category": "Transport", "amount": 1250,
    })
    paid = client.post("/api/expenses", headers=admin, json={
        "site_id": riverside["id"], "expense_date": TODAY, "category": "Fuel", "amount": 750,
    })
    assert unpaid.status_code == paid.status_code == 201
    settled = client.post("/api/payments", headers=admin, json={
        "start": TODAY, "end": TODAY, "site_id": riverside["id"], "method": "cash", "include_expenses": True,
    })
    assert settled.status_code == 201

    d = client.get("/api/dashboard", headers=admin).json()
    assert len(d["sites"]) == 2
    s1 = next(s for s in d["sites"] if s["name"] == "Riverside Apartments")
    assert s1["employees"] == 5 and s1["today"]["not_marked"] == 5 and s1["wages_payable"] > 0
    assert s1["expenses_total"] == d["totals"]["expenses_total"] == 2000
    assert s1["expenses_payable"] == d["totals"]["expenses_payable"] == 1250
    e = emp_by_name(client, admin, "John Kamau")
    mark(client, admin, e["site_id"], TODAY, [{"employee_id": e["id"], "status": "present"}])
    s1 = next(s for s in client.get("/api/dashboard", headers=admin).json()["sites"] if s["name"] == "Riverside Apartments")
    assert s1["today"]["present"] == 1 and s1["today"]["not_marked"] == 4
    assert [s["name"] for s in client.get("/api/dashboard", headers=mgr1).json()["sites"]] == ["Riverside Apartments"]


def test_add_site_and_department_without_code(client, admin):
    r = client.post("/api/sites", headers=admin, json={"name": "Mombasa Road Depot", "location": "Mombasa Road", "start_date": TODAY})
    assert r.status_code == 201
    sid = r.json()["id"]
    assert client.post("/api/sites", headers=admin, json={"name": "Mombasa Road Depot", "location": "x y", "start_date": TODAY}).status_code == 409
    assert client.post("/api/departments", headers=admin, json={"site_id": sid, "name": "Painting"}).status_code == 201
    assert client.post("/api/departments", headers=admin, json={"site_id": sid, "name": "Painting"}).status_code == 409
    assert len(client.get("/api/dashboard", headers=admin).json()["sites"]) == 3
    assert client.patch(f"/api/sites/{sid}", headers=admin, json={"status": "completed"}).status_code == 200
