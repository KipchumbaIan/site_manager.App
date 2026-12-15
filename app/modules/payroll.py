"""Payroll engine: turns attendance records into pay. Reports, exports and payslips all build on this."""
from collections import defaultdict
from typing import Optional

from fastapi import APIRouter, Depends

from ..db import get_db, in_clause
from ..security import current_user, scope_sites
from ..utils import D, date_range, day_pay, load_wage_histories, num, q2, wage_on

router = APIRouter(prefix="/api/payroll", tags=["payroll"])


def attendance_rows(db, site_ids, start: str, end: str, department_id: Optional[int] = None,
                    employee_id: Optional[int] = None):
    sql = (
        "SELECT a.*, e.full_name, e.national_id, e.job_role, e.phone, e.status AS emp_status, "
        "d.name AS department_name, s.name AS site_name "
        "FROM attendance a JOIN employees e ON e.id = a.employee_id "
        "JOIN departments d ON d.id = a.department_id JOIN sites s ON s.id = a.site_id "
        f"WHERE a.site_id IN {in_clause(site_ids)} AND a.date BETWEEN ? AND ?"
    )
    params = [*site_ids, start, end]
    if department_id:
        sql += " AND a.department_id = ?"
        params.append(department_id)
    if employee_id:
        sql += " AND a.employee_id = ?"
        params.append(employee_id)
    return db.execute(sql + " ORDER BY a.date, e.full_name", params).fetchall()


def priced_rows(db, rows):
    """Add base/overtime/total pay to each attendance row, using the wage in force on that day."""
    hist = load_wage_histories(db, [r["employee_id"] for r in rows])
    out = []
    for r in rows:
        wage = wage_on(hist[r["employee_id"]], r["date"])
        base, ot = day_pay(wage, r["status"], r["overtime_hours"], r["overtime_multiplier"])
        d = dict(r)
        d.update(daily_wage=wage, base_pay=base, overtime_pay=ot, total_pay=base + ot)
        out.append(d)
    return out


def _blank():
    return {"present": 0, "half_days": 0, "absent": 0, "overtime_hours": D(0),
            "base_pay": D(0), "overtime_pay": D(0), "total_pay": D(0),
            "paid_pay": D(0), "unpaid_pay": D(0)}


def _add(acc, r):
    acc["present"] += r["status"] == "present"
    acc["half_days"] += r["status"] == "half_day"
    acc["absent"] += r["status"] == "absent"
    acc["overtime_hours"] += D(r["overtime_hours"]) if r["status"] != "absent" else 0
    acc["base_pay"] += r["base_pay"]
    acc["overtime_pay"] += r["overtime_pay"]
    acc["total_pay"] += r["total_pay"]
    acc["paid_pay" if r["payment_id"] is not None else "unpaid_pay"] += r["total_pay"]


def _finish(acc):
    """Convert to plain numbers and add the attendance rate.

    Attendance rate = days worked / days recorded, where a half-day counts as 0.5.
    """
    recorded = acc["present"] + acc["half_days"] + acc["absent"]
    worked = acc["present"] + acc["half_days"] * 0.5
    acc["days_recorded"] = recorded
    acc["days_worked"] = worked
    acc["attendance_rate"] = round(worked / recorded * 100, 1) if recorded else None
    for k in ("overtime_hours", "base_pay", "overtime_pay", "total_pay", "paid_pay", "unpaid_pay"):
        acc[k] = num(acc[k])
    return acc


def summarize(db, site_ids, start, end, department_id=None, employee_id=None):
    """Per-employee, per-department, per-site and grand totals for a date range."""
    rows = priced_rows(db, attendance_rows(db, site_ids, start, end, department_id, employee_id))
    emp, dep, site, grand = {}, {}, {}, _blank()
    for r in rows:
        e = emp.setdefault(r["employee_id"], {
            "employee_id": r["employee_id"], "full_name": r["full_name"], "national_id": r["national_id"],
            "job_role": r["job_role"], "removed": r["emp_status"] != "active", **_blank(),
            "_sites": set(), "_deps": set()})
        e["_sites"].add(r["site_name"])
        e["_deps"].add(r["department_name"])
        _add(e, r)
        d = dep.setdefault((r["site_id"], r["department_id"]), {
            "site_id": r["site_id"], "site_name": r["site_name"], "department_id": r["department_id"],
            "department_name": r["department_name"], **_blank(), "_emps": set()})
        d["_emps"].add(r["employee_id"])
        _add(d, r)
        s = site.setdefault(r["site_id"], {"site_id": r["site_id"], "site_name": r["site_name"], **_blank(),
                                           "_emps": set()})
        s["_emps"].add(r["employee_id"])
        _add(s, r)
        _add(grand, r)

    employees = []
    for e in emp.values():
        e["sites"] = ", ".join(sorted(e.pop("_sites")))
        e["departments"] = ", ".join(sorted(e.pop("_deps")))
        employees.append(_finish(e))
    employees.sort(key=lambda x: x["full_name"])
    departments, sites = [], []
    for d in dep.values():
        d["employees"] = len(d.pop("_emps"))
        departments.append(_finish(d))
    for s in site.values():
        s["employees"] = len(s.pop("_emps"))
        sites.append(_finish(s))
    departments.sort(key=lambda x: (x["site_name"], x["department_name"]))
    sites.sort(key=lambda x: x["site_name"])
    grand["employees"] = len(emp)
    return {"start": start, "end": end, "employees": employees, "departments": departments,
            "sites": sites, "grand_total": _finish(grand), "rows": rows}


@router.get("/summary")
def payroll_summary(start: str, end: str, site_id: Optional[int] = None, department_id: Optional[int] = None,
                    user=Depends(current_user), db=Depends(get_db)):
    start, end = date_range(start, end)
    result = summarize(db, scope_sites(user, site_id), start, end, department_id)
    result.pop("rows")
    return result
