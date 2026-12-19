"""Daily attendance sheet: one record per employee per day, editable afterwards."""
from datetime import date
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from .. import audit
from ..db import get_db
from ..security import check_site, check_site_active, current_user
from ..utils import (day_pay, get_overtime_multiplier, iso_now, load_wage_histories, num, parse_date,
                     today, wage_on)

router = APIRouter(prefix="/api/attendance", tags=["attendance"])


class Entry(BaseModel):
    employee_id: int
    status: Literal["present", "half_day", "absent"]
    overtime_hours: float = Field(0, ge=0, le=16)
    notes: Optional[str] = Field(None, max_length=300)

    @field_validator("overtime_hours")
    @classmethod
    def quarter_hours(cls, v):
        if round(v * 4) != v * 4:
            raise ValueError("use steps of 0.25 hours")
        return v


class SheetIn(BaseModel):
    site_id: int
    date: date
    entries: List[Entry] = Field(min_length=1, max_length=1000)


def _validate_date(d: date):
    if d > today():
        raise HTTPException(422, "Attendance cannot be recorded for a future date")


@router.get("/sheet")
def get_sheet(site_id: int, date: str, user=Depends(current_user), db=Depends(get_db)):
    """Everyone who should appear on this site's sheet for the day, with any saved mark."""
    check_site(user, site_id)
    day = parse_date(date)
    _validate_date(day)
    iso = day.isoformat()
    # Active employees who had joined by that day, plus anyone already marked here that day
    # (so a past day can still be corrected after someone was removed or transferred).
    rows = db.execute(
        "SELECT e.id, e.full_name, e.job_role, e.status AS emp_status, d.name AS department_name, "
        "a.status, a.overtime_hours, a.overtime_multiplier, a.notes, a.site_id AS marked_site_id, a.payment_id "
        "FROM employees e JOIN departments d ON d.id = e.department_id "
        "LEFT JOIN attendance a ON a.employee_id = e.id AND a.date = ? "
        "WHERE e.date_joined <= ? AND ((e.site_id = ? AND e.status = 'active') OR a.site_id = ?) "
        "ORDER BY d.name, e.full_name", (iso, iso, site_id, site_id)).fetchall()
    hist = load_wage_histories(db, [r["id"] for r in rows])
    out, current_mult = [], get_overtime_multiplier(db)
    for r in rows:
        wage = wage_on(hist[r["id"]], iso)
        mult = r["overtime_multiplier"] if r["status"] else current_mult
        base, ot = day_pay(wage, r["status"] or "absent", r["overtime_hours"] or 0, mult) if r["status"] else (0, 0)
        out.append({
            "employee_id": r["id"], "full_name": r["full_name"], "job_role": r["job_role"],
            "department_name": r["department_name"], "status": r["status"],
            "overtime_hours": r["overtime_hours"] or 0, "notes": r["notes"],
            "daily_wage": num(wage), "pay": num(base + ot) if r["status"] else 0,
            "employee_removed": r["emp_status"] != "active",
            "paid": r["payment_id"] is not None,
        })
    marked = sum(1 for o in out if o["status"])
    return {"site_id": site_id, "date": iso, "overtime_multiplier": current_mult,
            "marked": marked, "total": len(out), "employees": out}


@router.put("/sheet")
def save_sheet(body: SheetIn, user=Depends(current_user), db=Depends(get_db)):
    """Save (create or edit) marks for a site and day. Safe to call repeatedly: no duplicates are possible."""
    check_site_active(db, user, body.site_id)
    _validate_date(body.date)
    iso = body.date.isoformat()
    seen = set()
    for e in body.entries:
        if e.employee_id in seen:
            raise HTTPException(422, "The same employee appears twice in this sheet")
        seen.add(e.employee_id)

    ids = list(seen)
    ph = ",".join("?" * len(ids))
    emps = {r["id"]: r for r in db.execute(
        f"SELECT id, full_name, site_id, department_id, status, date_joined FROM employees WHERE id IN ({ph})", ids)}
    existing = {r["employee_id"]: r for r in db.execute(
        f"SELECT * FROM attendance WHERE date = ? AND employee_id IN ({ph})", [iso, *ids])}
    mult_now = get_overtime_multiplier(db)
    now = iso_now()
    created = updated = unchanged = 0

    for e in body.entries:
        emp = emps.get(e.employee_id)
        if not emp:
            raise HTTPException(422, f"Employee {e.employee_id} does not exist")
        prev = existing.get(e.employee_id)
        if iso < emp["date_joined"]:
            raise HTTPException(422, f"{emp['full_name']} had not joined by {iso}")
        if prev and prev["payment_id"] is not None:
            if (prev["status"], prev["overtime_hours"], prev["notes"]) == (e.status, e.overtime_hours, (e.notes or "").strip() or None):
                unchanged += 1
                continue
            raise HTTPException(409, f"{emp['full_name']}'s wage for {iso} has already been paid, so it cannot be "
                                     "changed. An Admin can cancel that payment first.")
        if prev and prev["site_id"] != body.site_id:
            raise HTTPException(409, f"{emp['full_name']} was already marked at another site on {iso}")
        if not prev and (emp["site_id"] != body.site_id or emp["status"] != "active"):
            raise HTTPException(422, f"{emp['full_name']} is not an active employee of this site")
        if e.status == "absent" and e.overtime_hours:
            raise HTTPException(422, f"{emp['full_name']}: overtime cannot be recorded on an absent day")
        notes = (e.notes or "").strip() or None

        if prev:
            if (prev["status"], prev["overtime_hours"], prev["notes"]) == (e.status, e.overtime_hours, notes):
                unchanged += 1
                continue
            db.execute("UPDATE attendance SET status = ?, overtime_hours = ?, notes = ?, marked_by = ?, updated_at = ? "
                       "WHERE id = ?", (e.status, e.overtime_hours, notes, user["id"], now, prev["id"]))
            audit.log(db, user, "update", "attendance", prev["id"], body.site_id, {
                "employee_id": e.employee_id, "employee": emp["full_name"], "date": iso,
                "from": {"status": prev["status"], "overtime_hours": prev["overtime_hours"], "notes": prev["notes"]},
                "to": {"status": e.status, "overtime_hours": e.overtime_hours, "notes": notes}})
            updated += 1
        else:
            cur = db.execute(
                "INSERT INTO attendance (employee_id, site_id, department_id, date, status, overtime_hours, "
                "overtime_multiplier, notes, marked_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (e.employee_id, body.site_id, emp["department_id"], iso, e.status, e.overtime_hours, mult_now,
                 notes, user["id"], now, now))
            audit.log(db, user, "create", "attendance", cur.lastrowid, body.site_id, {
                "employee_id": e.employee_id, "employee": emp["full_name"], "date": iso,
                "status": e.status, "overtime_hours": e.overtime_hours, "notes": notes})
            created += 1
    db.commit()
    return {"created": created, "updated": updated, "unchanged": unchanged}
