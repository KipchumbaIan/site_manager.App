"""Employee management: add, edit (with wage history), transfer, soft-delete, search."""
import re
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from .. import audit
from ..db import IntegrityError, get_db, in_clause
from ..security import check_site_active, current_user, scope_sites
from ..utils import D, iso_now, num, today

router = APIRouter(prefix="/api/employees", tags=["employees"])


def normalize_phone(value: str) -> str:
    s = re.sub(r"[\s\-()]", "", value or "")
    if re.fullmatch(r"0[17]\d{8}", s):
        return "+254" + s[1:]
    if re.fullmatch(r"\+?254[17]\d{8}", s):
        return "+" + s.lstrip("+")
    if re.fullmatch(r"\+\d{8,15}", s):
        return s
    raise ValueError("enter a valid phone number, e.g. 0712 345 678")


def _wage(v: float) -> float:
    if v is None:
        return v
    if round(v, 2) != v:
        raise ValueError("use at most 2 decimal places")
    return v


class EmployeeIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    national_id: str
    phone: str
    job_role: str = Field(min_length=2, max_length=80)
    department_id: int
    site_id: int
    daily_wage: float = Field(gt=0, le=1_000_000, description="KES per day")
    date_joined: date

    @field_validator("full_name", "job_role")
    @classmethod
    def strip(cls, v):
        return " ".join(v.split())

    @field_validator("national_id")
    @classmethod
    def nid(cls, v):
        v = v.strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{5,12}", v):
            raise ValueError("use 5-12 letters or digits")
        return v

    @field_validator("phone")
    @classmethod
    def phone_ok(cls, v):
        return normalize_phone(v)

    @field_validator("daily_wage")
    @classmethod
    def wage_ok(cls, v):
        return _wage(v)

    @field_validator("date_joined")
    @classmethod
    def joined_ok(cls, v):
        if v > today():
            raise ValueError("cannot be in the future")
        return v


class EmployeeUpdate(BaseModel):
    full_name: Optional[str] = Field(None, min_length=2, max_length=120)
    national_id: Optional[str] = None
    phone: Optional[str] = None
    job_role: Optional[str] = Field(None, min_length=2, max_length=80)
    daily_wage: Optional[float] = Field(None, gt=0, le=1_000_000)

    @field_validator("full_name", "job_role")
    @classmethod
    def strip(cls, v):
        return " ".join(v.split()) if v else v

    @field_validator("national_id")
    @classmethod
    def nid(cls, v):
        if v is None:
            return v
        v = v.strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{5,12}", v):
            raise ValueError("use 5-12 letters or digits")
        return v

    @field_validator("phone")
    @classmethod
    def phone_ok(cls, v):
        return normalize_phone(v) if v is not None else v

    @field_validator("daily_wage")
    @classmethod
    def wage_ok(cls, v):
        return _wage(v)


class TransferIn(BaseModel):
    site_id: int
    department_id: int
    notes: Optional[str] = Field(None, max_length=300)


BASE_SELECT = (
    "SELECT e.id, e.full_name, e.national_id, e.phone, e.job_role, e.department_id, e.site_id, "
    "e.daily_wage, e.date_joined, e.status, e.removed_on, d.name AS department_name, s.name AS site_name "
    "FROM employees e JOIN departments d ON d.id = e.department_id JOIN sites s ON s.id = e.site_id "
)


def _row(r):
    d = dict(r)
    d["daily_wage"] = num(d["daily_wage"])
    return d


def get_employee(db, user, employee_id: int):
    r = db.execute(BASE_SELECT + "WHERE e.id = ?", (employee_id,)).fetchone()
    if not r or r["site_id"] not in user["site_ids"]:
        raise HTTPException(404, "Employee not found")
    return r


def _department_in_site(db, department_id: int, site_id: int):
    d = db.execute("SELECT site_id FROM departments WHERE id = ?", (department_id,)).fetchone()
    if not d:
        raise HTTPException(422, "Department not found")
    if d["site_id"] != site_id:
        raise HTTPException(422, "That department does not belong to the selected site")


@router.get("")
def list_employees(site_id: Optional[int] = None, department_id: Optional[int] = None, q: Optional[str] = None,
                   status: str = "active", user=Depends(current_user), db=Depends(get_db)):
    ids = scope_sites(user, site_id)
    sql = BASE_SELECT + f"WHERE e.site_id IN {in_clause(ids)}"
    params = list(ids)
    if status in ("active", "removed"):
        sql += " AND e.status = ?"
        params.append(status)
    elif status != "all":
        raise HTTPException(422, "status must be active, removed or all")
    if department_id:
        sql += " AND e.department_id = ?"
        params.append(department_id)
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        sql += " AND (LOWER(e.full_name) LIKE ? OR LOWER(e.national_id) LIKE ? OR e.phone LIKE ? OR LOWER(e.job_role) LIKE ?)"
        params += [like, like, like, like]
    sql += " ORDER BY e.full_name"
    return [_row(r) for r in db.execute(sql, params).fetchall()]


@router.post("", status_code=201)
def create_employee(body: EmployeeIn, user=Depends(current_user), db=Depends(get_db)):
    check_site_active(db, user, body.site_id)
    _department_in_site(db, body.department_id, body.site_id)
    try:
        cur = db.execute(
            "INSERT INTO employees (full_name, national_id, phone, job_role, department_id, site_id, daily_wage, "
            "date_joined, status, created_at) VALUES (?,?,?,?,?,?,?,?, 'active', ?)",
            (body.full_name, body.national_id, body.phone, body.job_role, body.department_id, body.site_id,
             body.daily_wage, body.date_joined.isoformat(), iso_now()),
        )
    except IntegrityError:
        raise HTTPException(409, "An employee with this national ID already exists")
    eid = cur.lastrowid
    db.execute("INSERT INTO employee_wage_history (employee_id, daily_wage, effective_from, changed_by) VALUES (?,?,?,?)",
               (eid, body.daily_wage, body.date_joined.isoformat(), user["id"]))
    audit.log(db, user, "create", "employee", eid, body.site_id, body.model_dump(mode="json"))
    db.commit()
    return {"id": eid}


@router.get("/{employee_id}")
def employee_detail(employee_id: int, user=Depends(current_user), db=Depends(get_db)):
    emp = _row(get_employee(db, user, employee_id))
    emp["wage_history"] = [
        {"effective_from": r["effective_from"], "daily_wage": num(r["daily_wage"])}
        for r in db.execute("SELECT effective_from, daily_wage FROM employee_wage_history "
                            "WHERE employee_id = ? ORDER BY effective_from DESC", (employee_id,))]
    emp["transfers"] = [dict(r) for r in db.execute(
        "SELECT t.transfer_date, t.notes, fs.name AS from_site, ts.name AS to_site, "
        "fd.name AS from_department, td.name AS to_department FROM employee_transfers t "
        "JOIN sites fs ON fs.id = t.from_site_id JOIN sites ts ON ts.id = t.to_site_id "
        "JOIN departments fd ON fd.id = t.from_department_id JOIN departments td ON td.id = t.to_department_id "
        "WHERE t.employee_id = ? ORDER BY t.id DESC", (employee_id,))]
    return emp


@router.patch("/{employee_id}")
def update_employee(employee_id: int, body: EmployeeUpdate, user=Depends(current_user), db=Depends(get_db)):
    emp = get_employee(db, user, employee_id)
    check_site_active(db, user, emp["site_id"])
    if emp["status"] != "active":
        raise HTTPException(409, "This employee has been removed. Restore them before editing")
    new = body.model_dump(exclude_none=True)
    if not new:
        raise HTTPException(422, "Nothing to update")
    changes = {}
    for field in ("full_name", "national_id", "phone", "job_role"):
        if field in new and new[field] != emp[field]:
            changes[field] = {"from": emp[field], "to": new[field]}
    wage_changed = "daily_wage" in new and D(new["daily_wage"]) != D(emp["daily_wage"])
    if not changes and not wage_changed:
        return {"ok": True, "changed": False}
    try:
        if changes:
            db.execute(f"UPDATE employees SET {', '.join(f'{k} = ?' for k in changes)} WHERE id = ?",
                       [v["to"] for v in changes.values()] + [employee_id])
        if wage_changed:
            # A new wage applies from today. Earlier days keep the wage they were worked at.
            db.execute(
                "INSERT INTO employee_wage_history (employee_id, daily_wage, effective_from, changed_by) VALUES (?,?,?,?) "
                "ON CONFLICT (employee_id, effective_from) DO UPDATE SET daily_wage = excluded.daily_wage, "
                "changed_by = excluded.changed_by",
                (employee_id, new["daily_wage"], today().isoformat(), user["id"]))
            db.execute("UPDATE employees SET daily_wage = ? WHERE id = ?", (new["daily_wage"], employee_id))
            changes["daily_wage"] = {"from": num(emp["daily_wage"]), "to": new["daily_wage"],
                                     "effective_from": today().isoformat()}
    except IntegrityError:
        raise HTTPException(409, "An employee with this national ID already exists")
    audit.log(db, user, "wage_change" if wage_changed else "update", "employee", employee_id, emp["site_id"], changes)
    db.commit()
    return {"ok": True, "changed": True}


@router.post("/{employee_id}/transfer")
def transfer_employee(employee_id: int, body: TransferIn, user=Depends(current_user), db=Depends(get_db)):
    emp = get_employee(db, user, employee_id)
    if emp["status"] != "active":
        raise HTTPException(409, "This employee has been removed")
    check_site_active(db, user, emp["site_id"])
    check_site_active(db, user, body.site_id)  # a manager can only move people between their own sites
    _department_in_site(db, body.department_id, body.site_id)
    if body.site_id == emp["site_id"] and body.department_id == emp["department_id"]:
        raise HTTPException(422, "The employee is already in that site and department")
    db.execute(
        "INSERT INTO employee_transfers (employee_id, from_site_id, to_site_id, from_department_id, "
        "to_department_id, transfer_date, notes, changed_by) VALUES (?,?,?,?,?,?,?,?)",
        (employee_id, emp["site_id"], body.site_id, emp["department_id"], body.department_id,
         today().isoformat(), body.notes, user["id"]))
    db.execute("UPDATE employees SET site_id = ?, department_id = ? WHERE id = ?",
               (body.site_id, body.department_id, employee_id))
    audit.log(db, user, "transfer", "employee", employee_id, body.site_id,
              {"from_site": emp["site_id"], "to_site": body.site_id,
               "from_department": emp["department_id"], "to_department": body.department_id, "notes": body.notes})
    db.commit()
    return {"ok": True}


@router.delete("/{employee_id}")
def remove_employee(employee_id: int, user=Depends(current_user), db=Depends(get_db)):
    """Soft delete: the record and its history stay; the person leaves future attendance lists."""
    emp = get_employee(db, user, employee_id)
    check_site_active(db, user, emp["site_id"])
    if emp["status"] == "removed":
        raise HTTPException(409, "Already removed")
    db.execute("UPDATE employees SET status = 'removed', removed_on = ? WHERE id = ?",
               (today().isoformat(), employee_id))
    audit.log(db, user, "remove", "employee", employee_id, emp["site_id"], {"full_name": emp["full_name"]})
    db.commit()
    return {"ok": True}


@router.post("/{employee_id}/restore")
def restore_employee(employee_id: int, user=Depends(current_user), db=Depends(get_db)):
    emp = get_employee(db, user, employee_id)
    check_site_active(db, user, emp["site_id"])
    if emp["status"] == "active":
        raise HTTPException(409, "Employee is already active")
    db.execute("UPDATE employees SET status = 'active', removed_on = NULL WHERE id = ?", (employee_id,))
    audit.log(db, user, "restore", "employee", employee_id, emp["site_id"], {"full_name": emp["full_name"]})
    db.commit()
    return {"ok": True}
