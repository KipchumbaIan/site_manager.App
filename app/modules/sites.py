"""Sites and departments. Adding either is just a POST: no code changes needed."""
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import audit
from ..db import IntegrityError, get_db, in_clause
from ..security import admin_only, check_site, check_site_active, current_user, scope_sites
from ..utils import iso_now

router = APIRouter(prefix="/api", tags=["sites"])


class SiteIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    location: str = Field(min_length=2, max_length=150)
    start_date: date
    status: Literal["active", "completed"] = "active"
    is_active: bool = True


class SiteUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=100)
    location: Optional[str] = Field(None, min_length=2, max_length=150)
    start_date: Optional[date] = None
    status: Optional[Literal["active", "completed"]] = None
    is_active: Optional[bool] = None


class DepartmentIn(BaseModel):
    site_id: int
    name: str = Field(min_length=2, max_length=60)


class DepartmentUpdate(BaseModel):
    name: str = Field(min_length=2, max_length=60)


@router.get("/sites")
def list_sites(user=Depends(current_user), db=Depends(get_db)):
    ids = scope_sites(user)
    rows = db.execute(f"SELECT * FROM sites WHERE id IN {in_clause(ids)} ORDER BY status, name", ids).fetchall()
    return [dict(r) for r in rows]


@router.post("/sites", status_code=201)
def create_site(body: SiteIn, user=Depends(admin_only), db=Depends(get_db)):
    try:
        cur = db.execute(
            "INSERT INTO sites (name, location, status, is_active, start_date, created_at) "
            "VALUES (?,?,?,?,?,?)",
            (body.name.strip(), body.location.strip(), body.status, body.is_active,
             body.start_date.isoformat(), iso_now()),
        )
    except IntegrityError:
        raise HTTPException(409, "A site with that name already exists")
    audit.log(db, user, "create", "site", cur.lastrowid, cur.lastrowid, body.model_dump(mode="json"))
    db.commit()
    return {"id": cur.lastrowid}


@router.patch("/sites/{site_id}")
def update_site(site_id: int, body: SiteUpdate, user=Depends(admin_only), db=Depends(get_db)):
    check_site(user, site_id)
    changes = {k: (v.isoformat() if isinstance(v, date) else v)
               for k, v in body.model_dump(exclude_none=True).items()}
    if not changes:
        raise HTTPException(422, "Nothing to update")
    try:
        db.execute(f"UPDATE sites SET {', '.join(f'{k} = ?' for k in changes)} WHERE id = ?",
                   [*changes.values(), site_id])
    except IntegrityError:
        raise HTTPException(409, "A site with that name already exists")
    audit.log(db, user, "update", "site", site_id, site_id, changes)
    db.commit()
    return {"ok": True}


@router.get("/departments")
def list_departments(site_id: Optional[int] = None, user=Depends(current_user), db=Depends(get_db)):
    ids = scope_sites(user, site_id)
    rows = db.execute(
        f"SELECT d.id, d.site_id, d.name, s.name AS site_name FROM departments d JOIN sites s ON s.id = d.site_id "
        f"WHERE d.site_id IN {in_clause(ids)} ORDER BY s.name, d.name", ids).fetchall()
    return [dict(r) for r in rows]


@router.post("/departments", status_code=201)
def create_department(body: DepartmentIn, user=Depends(current_user), db=Depends(get_db)):
    check_site_active(db, user, body.site_id)
    try:
        cur = db.execute("INSERT INTO departments (site_id, name, created_at) VALUES (?,?,?)",
                         (body.site_id, body.name.strip(), iso_now()))
    except IntegrityError:
        raise HTTPException(409, "That site already has a department with this name")
    audit.log(db, user, "create", "department", cur.lastrowid, body.site_id, {"name": body.name.strip()})
    db.commit()
    return {"id": cur.lastrowid}


@router.patch("/departments/{department_id}")
def rename_department(department_id: int, body: DepartmentUpdate, user=Depends(admin_only), db=Depends(get_db)):
    row = db.execute("SELECT * FROM departments WHERE id = ?", (department_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Department not found")
    check_site_active(db, user, row["site_id"])
    try:
        db.execute("UPDATE departments SET name = ? WHERE id = ?", (body.name.strip(), department_id))
    except IntegrityError:
        raise HTTPException(409, "That site already has a department with this name")
    audit.log(db, user, "rename", "department", department_id, row["site_id"],
              {"from": row["name"], "to": body.name.strip()})
    db.commit()
    return {"ok": True}


# ---------- removal ----------
def _n(db, sql, *params) -> int:
    return db.execute(sql.replace("COUNT(*)", "COUNT(*) AS count"), params).fetchone()["count"]


def _plural(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


@router.delete("/sites/{site_id}")
def delete_site(site_id: int, user=Depends(admin_only), db=Depends(get_db)):
    """Permanently delete a site that was never used (for example one added by mistake).

    A site with workers, attendance, stock or pay history cannot be deleted because that would destroy
    records; mark it Completed instead and it drops out of day-to-day work but keeps its history.
    """
    check_site(user, site_id)
    site = db.execute("SELECT name FROM sites WHERE id = ?", (site_id,)).fetchone()
    blockers = [(_n(db, "SELECT COUNT(*) FROM employees WHERE site_id = ?", site_id), "worker"),
                (_n(db, "SELECT COUNT(*) FROM attendance WHERE site_id = ?", site_id), "attendance record"),
                (_n(db, "SELECT COUNT(*) FROM wage_payments WHERE site_id = ?", site_id), "wage payment"),
                (_n(db, "SELECT COUNT(*) FROM site_expenses WHERE site_id = ?", site_id), "expense"),
                (_n(db, "SELECT COUNT(*) FROM materials WHERE site_id = ?", site_id), "material"),
                (_n(db, "SELECT COUNT(*) FROM employee_transfers WHERE from_site_id = ? OR to_site_id = ?", site_id, site_id), "transfer")]
    blockers = [_plural(n, w) for n, w in blockers if n]
    if blockers:
        raise HTTPException(409, f"{site['name']} cannot be deleted because it has {', '.join(blockers)}. "
                                 "Mark the site as Completed instead; its history is kept.")
    db.execute("DELETE FROM departments WHERE site_id = ?", (site_id,))
    db.execute("DELETE FROM sites WHERE id = ?", (site_id,))
    audit.log(db, user, "delete", "site", site_id, None, {"name": site["name"]})
    db.commit()
    return {"ok": True}


@router.delete("/departments/{department_id}")
def delete_department(department_id: int, user=Depends(admin_only), db=Depends(get_db)):
    """Delete a department nobody has ever belonged to or used."""
    d = db.execute("SELECT * FROM departments WHERE id = ?", (department_id,)).fetchone()
    if not d:
        raise HTTPException(404, "Department not found")
    check_site_active(db, user, d["site_id"])
    blockers = [(_n(db, "SELECT COUNT(*) FROM employees WHERE department_id = ?", department_id), "worker"),
                (_n(db, "SELECT COUNT(*) FROM attendance WHERE department_id = ?", department_id), "attendance record"),
                (_n(db, "SELECT COUNT(*) FROM material_transactions WHERE department_id = ?", department_id), "stock movement"),
                (_n(db, "SELECT COUNT(*) FROM employee_transfers WHERE from_department_id = ? OR to_department_id = ?",
                    department_id, department_id), "transfer")]
    blockers = [_plural(n, w) for n, w in blockers if n]
    if blockers:
        raise HTTPException(409, f"{d['name']} cannot be deleted because it has {', '.join(blockers)}. "
                                 "Move the workers to another department first, or rename it instead.")
    db.execute("DELETE FROM departments WHERE id = ?", (department_id,))
    audit.log(db, user, "delete", "department", department_id, d["site_id"], {"name": d["name"]})
    db.commit()
    return {"ok": True}
