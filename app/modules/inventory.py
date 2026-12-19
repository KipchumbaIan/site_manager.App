"""Materials inventory: register materials per site, record stock movements, alerts and reports.

Stock rules
  received / returned  -> stock goes up
  issued               -> stock goes down (never allowed to go below zero, even for back-dated entries)
Low stock = quantity in stock is below the reorder level.
"""
import re
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, field_validator, model_validator

from .. import audit
from .. import exports as X
from ..db import IntegrityError, get_db, in_clause
from ..security import check_site_active, current_user, scope_sites
from ..utils import D, date_range, iso_now, num, today

router = APIRouter(prefix="/api/materials", tags=["materials"])

SIGN = {"received": 1, "returned": 1, "issued": -1}


def _qty(v):
    if v is not None and round(v, 3) != v:
        raise ValueError("use at most 3 decimal places")
    return v


class MaterialIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    unit: str = Field(min_length=1, max_length=20, description="bags, tonnes, pieces, litres...")
    site_id: int
    reorder_level: float = Field(0, ge=0, le=10_000_000)
    initial_quantity: float = Field(0, ge=0, le=10_000_000)
    unit_cost: Optional[float] = Field(None, ge=0, le=100_000_000)

    @field_validator("name", "unit")
    @classmethod
    def tidy(cls, v):
        return " ".join(v.split())

    _q = field_validator("reorder_level", "initial_quantity")(_qty)


class MaterialUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=100)
    unit: Optional[str] = Field(None, min_length=1, max_length=20)
    reorder_level: Optional[float] = Field(None, ge=0, le=10_000_000)
    unit_cost: Optional[float] = Field(None, ge=0, le=100_000_000)

    @field_validator("name", "unit")
    @classmethod
    def tidy(cls, v):
        return " ".join(v.split()) if v else v

    _q = field_validator("reorder_level")(_qty)


class TxnIn(BaseModel):
    type: Literal["received", "issued", "returned"]
    quantity: float = Field(gt=0, le=10_000_000)
    txn_date: date
    department_id: Optional[int] = None
    person: Optional[str] = Field(None, max_length=100)
    notes: Optional[str] = Field(None, max_length=300)

    _q = field_validator("quantity")(_qty)

    @model_validator(mode="after")
    def check(self):
        if self.txn_date > today():
            raise ValueError("txn_date cannot be in the future")
        if self.type == "issued" and not (self.department_id or (self.person or "").strip()):
            raise ValueError("say which department or person the material was issued to")
        return self


SELECT = ("SELECT m.*, s.name AS site_name, (m.quantity_in_stock < m.reorder_level) AS low_stock "
          "FROM materials m JOIN sites s ON s.id = m.site_id ")


def _mat(r):
    d = dict(r)
    d["low_stock"] = bool(d["low_stock"])
    d["quantity_in_stock"] = float(d["quantity_in_stock"])
    d["stock_value"] = num(D(d["quantity_in_stock"]) * D(d["unit_cost"])) if d["unit_cost"] is not None else None
    return d


def get_material(db, user, material_id):
    r = db.execute(SELECT + "WHERE m.id = ?", (material_id,)).fetchone()
    if not r or r["site_id"] not in user["site_ids"]:
        raise HTTPException(404, "Material not found")
    return r


@router.get("")
def list_materials(site_id: Optional[int] = None, low_only: bool = False, q: Optional[str] = None,
                   user=Depends(current_user), db=Depends(get_db)):
    ids = scope_sites(user, site_id)
    sql, params = SELECT + f"WHERE m.site_id IN {in_clause(ids)}", list(ids)
    if low_only:
        sql += " AND m.quantity_in_stock < m.reorder_level"
    if q and q.strip():
        sql += " AND LOWER(m.name) LIKE ?"
        params.append(f"%{q.strip().lower()}%")
    return [_mat(r) for r in db.execute(sql + " ORDER BY s.name, m.name", params).fetchall()]


@router.get("/alerts")
def low_stock_alerts(site_id: Optional[int] = None, user=Depends(current_user), db=Depends(get_db)):
    return list_materials(site_id=site_id, low_only=True, q=None, user=user, db=db)


@router.post("", status_code=201)
def create_material(body: MaterialIn, user=Depends(current_user), db=Depends(get_db)):
    check_site_active(db, user, body.site_id)
    try:
        cur = db.execute(
            "INSERT INTO materials (name, unit, site_id, quantity_in_stock, initial_quantity, reorder_level, unit_cost, "
            "created_at) VALUES (?,?,?,?,?,?,?,?)",
            (body.name, body.unit, body.site_id, body.initial_quantity, body.initial_quantity, body.reorder_level,
             body.unit_cost, iso_now()))
    except IntegrityError:
        raise HTTPException(409, "This site already has a material with that name")
    audit.log(db, user, "create", "material", cur.lastrowid, body.site_id, body.model_dump())
    db.commit()
    return {"id": cur.lastrowid}


@router.patch("/{material_id}")
def update_material(material_id: int, body: MaterialUpdate, user=Depends(current_user), db=Depends(get_db)):
    m = get_material(db, user, material_id)
    check_site_active(db, user, m["site_id"])
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] is None:
        changes.pop("name")
    if "unit" in changes and changes["unit"] is None:
        changes.pop("unit")
    if "reorder_level" in changes and changes["reorder_level"] is None:
        changes.pop("reorder_level")
    if not changes:
        raise HTTPException(422, "Nothing to update")
    try:
        db.execute(f"UPDATE materials SET {', '.join(f'{k} = ?' for k in changes)} WHERE id = ?",
                   [*changes.values(), material_id])
    except IntegrityError:
        raise HTTPException(409, "This site already has a material with that name")
    audit.log(db, user, "update", "material", material_id, m["site_id"],
              {k: {"from": m[k], "to": v} for k, v in changes.items()})
    db.commit()
    return {"ok": True}


def _ledger(db, material_id, extra=None):
    """All movements in date order with running balance. `extra` is a not-yet-saved movement to test."""
    m = db.execute("SELECT initial_quantity FROM materials WHERE id = ?", (material_id,)).fetchone()
    rows = [dict(r) for r in db.execute(
        "SELECT t.*, d.name AS department_name FROM material_transactions t "
        "LEFT JOIN departments d ON d.id = t.department_id WHERE t.material_id = ? ORDER BY t.txn_date, t.id",
        (material_id,))]
    if extra:
        rows.append(extra)
        rows.sort(key=lambda r: (r["txn_date"], r.get("id") or 10 ** 12))
    bal = D(m["initial_quantity"])
    for r in rows:
        bal += D(r["quantity"]) * SIGN[r["type"]]
        r["balance"] = float(bal)
    return D(m["initial_quantity"]), rows


@router.post("/{material_id}/transactions", status_code=201)
def add_transaction(material_id: int, body: TxnIn, user=Depends(current_user), db=Depends(get_db)):
    if db.is_postgres:
        db.execute("SELECT id FROM materials WHERE id = ? FOR UPDATE", (material_id,))
    else:
        db.execute("BEGIN IMMEDIATE")
    m = get_material(db, user, material_id)
    check_site_active(db, user, m["site_id"])
    if body.department_id:
        d = db.execute("SELECT site_id FROM departments WHERE id = ?", (body.department_id,)).fetchone()
        if not d or d["site_id"] != m["site_id"]:
            raise HTTPException(422, "That department does not belong to this material's site")
    iso = body.txn_date.isoformat()
    _, ledger = _ledger(db, material_id, {"type": body.type, "quantity": body.quantity, "txn_date": iso})
    lowest = min(r["balance"] for r in ledger)
    if lowest < 0:
        if body.txn_date == today():
            raise HTTPException(422, f"Not enough stock: only {float(m['quantity_in_stock']):g} {m['unit']} in stock")
        raise HTTPException(422, "Not enough stock on that date, or this back-dated entry would make stock "
                                 "negative on a later day")
    cur = db.execute(
        "INSERT INTO material_transactions (material_id, type, quantity, txn_date, department_id, person, notes, "
        "created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (material_id, body.type, body.quantity, iso, body.department_id, (body.person or "").strip() or None,
         (body.notes or "").strip() or None, user["id"], iso_now()))
    new_stock = ledger[-1]["balance"]
    db.execute("UPDATE materials SET quantity_in_stock = ? WHERE id = ?", (new_stock, material_id))
    audit.log(db, user, body.type, "stock", cur.lastrowid, m["site_id"], {
        "material": m["name"], "unit": m["unit"], "quantity": body.quantity, "date": iso,
        "stock_before": float(m["quantity_in_stock"]), "stock_after": new_stock,
        "department_id": body.department_id, "person": body.person, "notes": body.notes})
    db.commit()
    return {"id": cur.lastrowid, "quantity_in_stock": new_stock,
            "low_stock": new_stock < float(m["reorder_level"])}


@router.get("/{material_id}/ledger")
def material_ledger(material_id: int, start: Optional[str] = None, end: Optional[str] = None,
                    user=Depends(current_user), db=Depends(get_db)):
    """Movements with a running balance. Without dates, the full history."""
    m = _mat(get_material(db, user, material_id))
    opening, rows = _ledger(db, material_id)
    if start and end:
        start, end = date_range(start, end)
        before = [r for r in rows if r["txn_date"] < start]
        opening = D(before[-1]["balance"]) if before else opening
        rows = [r for r in rows if start <= r["txn_date"] <= end]
    for r in rows:
        r["quantity"] = float(r["quantity"])
    return {"material": m, "opening": float(opening), "transactions": rows}


# ---------- inventory report ----------
def inventory_report(db, site_ids, start, end):
    mats = db.execute(SELECT + f"WHERE m.site_id IN {in_clause(site_ids)} ORDER BY s.name, m.name", site_ids).fetchall()
    out = []
    for m in mats:
        init, rows = _ledger(db, m["id"])
        opening = init + sum(D(r["quantity"]) * SIGN[r["type"]] for r in rows if r["txn_date"] < start)
        inrange = [r for r in rows if start <= r["txn_date"] <= end]
        tot = {t: sum((D(r["quantity"]) for r in inrange if r["type"] == t), D(0)) for t in SIGN}
        closing = opening + tot["received"] + tot["returned"] - tot["issued"]
        net_used = tot["issued"] - tot["returned"]
        out.append({
            "material_id": m["id"], "site_id": m["site_id"], "site_name": m["site_name"], "name": m["name"],
            "unit": m["unit"], "opening": float(opening), "received": float(tot["received"]),
            "issued": float(tot["issued"]), "returned": float(tot["returned"]), "closing": float(closing),
            "reorder_level": float(m["reorder_level"]), "low_stock": float(m["quantity_in_stock"]) < float(m["reorder_level"]),
            "unit_cost": m["unit_cost"],
            "value_used": num(net_used * D(m["unit_cost"])) if m["unit_cost"] is not None else None,
        })
    return out


@router.get("/report/summary")
def inventory_report_endpoint(start: str, end: str, site_id: Optional[int] = None,
                              format: str = Query("json", pattern="^(json|csv|xlsx|pdf)$"),
                              user=Depends(current_user), db=Depends(get_db)):
    """Opening stock, received, issued, returned and closing stock per material for a date range."""
    start, end = date_range(start, end)
    sites = scope_sites(user, site_id)
    data = inventory_report(db, sites, start, end)
    if format == "json":
        return {"start": start, "end": end, "materials": data}
    head = ["Site", "Material", "Unit", "Opening", "Received", "Issued", "Returned", "Closing", "Reorder level",
            "Low stock", "Value used (KES)"]
    rows = [[r["site_name"], r["name"], r["unit"], r["opening"], r["received"], r["issued"], r["returned"],
             r["closing"], r["reorder_level"], "YES" if r["low_stock"] else "",
             "" if r["value_used"] is None else r["value_used"]] for r in data]
    name = f"inventory_{start}_{end}"
    company_name, logo_bytes = X.company_branding(db) if format in ("xlsx", "pdf") else ("", None)
    if format == "csv":
        content, media, ext = X.make_csv(head, rows), X.CSV_TYPE, "csv"
    elif format == "xlsx":
        content, media, ext = X.make_xlsx([("Inventory", head, rows, {10}, None)],
                                          company_name, logo_bytes), X.XLSX_TYPE, "xlsx"
    else:
        def f(v):
            return f"{v:,.2f}" if isinstance(v, float) and not float(v).is_integer() else (f"{int(v):,}" if isinstance(v, float) else str(v))
        site_names = ", ".join(sorted({r["site_name"] for r in data})) or "No sites"
        content = X.make_pdf("Inventory Report", [site_names, f"{start} to {end}"],
                             [X.make_table(head, [[f(c) for c in r] for r in rows],
                                           right_cols={3, 4, 5, 6, 7, 8, 10})],
                             company_name=company_name, logo_bytes=logo_bytes)
        media, ext = X.PDF_TYPE, "pdf"
    return Response(content, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{re.sub(r"[^A-Za-z0-9._-]", "_", name)}.{ext}"',
                             "Cache-Control": "no-store"})
