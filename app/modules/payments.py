"""Wage payments: record that wages have been paid so they stop showing as owed.

Paying settles every UNPAID day with pay in the chosen period (for the chosen workers). Each settled day is
linked to the payment and becomes read-only; an Admin can cancel (void) a payment to re-open those days.
Days marked Absent have no pay, so they are never linked and stay editable.
"""
from datetime import date
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from .. import audit
from ..db import get_db, in_clause
from ..security import admin_only, check_sites_active, current_user, scope_sites
from ..utils import D, date_range, iso_now, num, q2, today
from .payroll import attendance_rows, priced_rows

router = APIRouter(prefix="/api/payments", tags=["payments"])


class PayIn(BaseModel):
    start: date
    end: date
    site_id: Optional[int] = None
    department_id: Optional[int] = None
    employee_ids: Optional[List[int]] = Field(None, max_length=1000)
    include_expenses: bool = False
    paid_on: Optional[date] = None
    method: Literal["cash", "mpesa", "bank", "other"] = "cash"
    reference: Optional[str] = Field(None, max_length=100)
    notes: Optional[str] = Field(None, max_length=300)

    @field_validator("paid_on")
    @classmethod
    def not_future(cls, v):
        if v and v > today():
            raise ValueError("cannot be in the future")
        return v


@router.post("", status_code=201)
def pay_wages(body: PayIn, user=Depends(current_user), db=Depends(get_db)):
    """Mark wages as paid for a period. Safe against double clicks: a day can only be paid once."""
    start, end = date_range(body.start.isoformat(), body.end.isoformat())
    if body.include_expenses and (body.employee_ids or body.department_id):
        raise HTTPException(422, "Expenses can only be included when paying all workers across all departments")
    sites = check_sites_active(db, user, scope_sites(user, body.site_id))
    if db.is_postgres:
        lock_sql = (
            f"SELECT id FROM attendance WHERE site_id IN {in_clause(sites)} "
            "AND date BETWEEN ? AND ?"
        )
        lock_params = [*sites, start, end]
        if body.department_id:
            lock_sql += " AND department_id = ?"
            lock_params.append(body.department_id)
        db.execute(lock_sql + " ORDER BY id FOR UPDATE", lock_params).fetchall()
        if body.include_expenses:
            db.execute(
                f"SELECT id FROM site_expenses WHERE site_id IN {in_clause(sites)} "
                "AND expense_date BETWEEN ? AND ? AND paid_on IS NULL ORDER BY id FOR UPDATE",
                [*sites, start, end],
            ).fetchall()
    else:
        db.execute("BEGIN IMMEDIATE")
    expense_rows = []
    if body.include_expenses:
        expense_rows = db.execute(
            f"SELECT id, site_id, expense_date, category, amount FROM site_expenses "
            f"WHERE site_id IN {in_clause(sites)} AND expense_date BETWEEN ? AND ? AND paid_on IS NULL "
            "ORDER BY id",
            [*sites, start, end],
        ).fetchall()
    rows = priced_rows(db, attendance_rows(db, sites, start, end, body.department_id))
    wanted = set(body.employee_ids) if body.employee_ids else None
    groups = {}
    for r in rows:
        if r["payment_id"] is not None or r["total_pay"] <= 0:
            continue
        if wanted is not None and r["employee_id"] not in wanted:
            continue
        groups.setdefault((r["employee_id"], r["site_id"]), []).append(r)
    if not groups and not expense_rows:
        raise HTTPException(422, "Nothing to pay: no unpaid wages for this selection")

    paid_on = (body.paid_on or today()).isoformat()
    now = iso_now()
    wage_total, days, made = D(0), 0, []
    for (eid, sid), rs in groups.items():
        amount = q2(sum((r["total_pay"] for r in rs), D(0)))
        dates = sorted(r["date"] for r in rs)
        cur = db.execute(
            "INSERT INTO wage_payments (employee_id, site_id, period_start, period_end, amount, days_count, paid_on, "
            "method, reference, notes, paid_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (eid, sid, dates[0], dates[-1], float(amount), len(rs), paid_on, body.method,
             (body.reference or "").strip() or None, (body.notes or "").strip() or None, user["id"], now))
        ids = [r["id"] for r in rs]
        db.execute(f"UPDATE attendance SET payment_id = ? WHERE payment_id IS NULL AND id IN {in_clause(ids)}",
                   [cur.lastrowid, *ids])
        audit.log(db, user, "pay", "wage_payment", cur.lastrowid, sid, {
            "employee_id": eid, "employee": rs[0]["full_name"], "amount": float(amount), "days": len(rs),
            "from": dates[0], "to": dates[-1], "method": body.method, "paid_on": paid_on})
        wage_total += amount
        days += len(rs)
        made.append(cur.lastrowid)
    expense_total = q2(sum((D(r["amount"]) for r in expense_rows), D(0)))
    for expense in expense_rows:
        db.execute(
            "UPDATE site_expenses SET paid_on = ?, paid_by = ?, payment_method = ?, updated_at = ? "
            "WHERE id = ? AND paid_on IS NULL",
            (paid_on, user["id"], body.method, now, expense["id"]),
        )
        audit.log(db, user, "pay", "expense", expense["id"], expense["site_id"], {
            "category": expense["category"], "amount": num(expense["amount"]),
            "expense_date": expense["expense_date"], "paid_on": paid_on, "method": body.method,
        })
    db.commit()
    result = {"payments": len(made), "workers": len({k[0] for k in groups}), "days": days,
              "total": num(wage_total + expense_total)}
    if body.include_expenses:
        result.update({"wage_total": num(wage_total), "expenses_total": num(expense_total),
                       "expenses": len(expense_rows)})
    return result


@router.get("")
def list_payments(start: str, end: str, site_id: Optional[int] = None, employee_id: Optional[int] = None,
                  user=Depends(current_user), db=Depends(get_db)):
    """Payments that cover any day in the period, newest first."""
    start, end = date_range(start, end)
    sites = scope_sites(user, site_id)
    sql = ("SELECT p.*, e.full_name, e.national_id, s.name AS site_name, u.full_name AS paid_by_name "
           "FROM wage_payments p JOIN employees e ON e.id = p.employee_id JOIN sites s ON s.id = p.site_id "
           "LEFT JOIN users u ON u.id = p.paid_by "
           f"WHERE p.site_id IN {in_clause(sites)} AND p.period_end >= ? AND p.period_start <= ?")
    params = [*sites, start, end]
    if employee_id:
        sql += " AND p.employee_id = ?"
        params.append(employee_id)
    out = []
    for r in db.execute(sql + " ORDER BY p.id DESC", params):
        d = dict(r)
        d["amount"] = num(d["amount"])
        d["voided"] = d["voided_at"] is not None
        d["type"] = "wage"
        out.append(d)
    if employee_id is None:
        expenses = db.execute(
            "SELECT x.id, x.site_id, x.expense_date, x.category, x.description, x.amount, x.paid_on, "
            "x.payment_method, x.reference, x.paid_by, s.name AS site_name, u.full_name AS paid_by_name "
            "FROM site_expenses x JOIN sites s ON s.id = x.site_id "
            "LEFT JOIN users u ON u.id = x.paid_by "
            f"WHERE x.site_id IN {in_clause(sites)} AND x.paid_on BETWEEN ? AND ? ORDER BY x.paid_on DESC, x.id DESC",
            [*sites, start, end],
        ).fetchall()
        for r in expenses:
            out.append({
                "id": r["id"], "expense_id": r["id"], "type": "expense", "site_id": r["site_id"],
                "site_name": r["site_name"], "full_name": r["category"], "category": r["category"],
                "description": r["description"] or "", "period_start": r["expense_date"],
                "period_end": r["expense_date"], "days_count": 0, "amount": num(r["amount"]),
                "paid_on": r["paid_on"], "method": r["payment_method"], "reference": r["reference"] or "",
                "paid_by_name": r["paid_by_name"] or "", "voided": False,
            })
    out.sort(key=lambda payment: (payment["paid_on"], payment["id"]), reverse=True)
    return out


@router.post("/{payment_id}/void")
def void_payment(payment_id: int, user=Depends(admin_only), db=Depends(get_db)):
    """Cancel a payment (for example one entered by mistake). Its days become unpaid and editable again."""
    p = db.execute("SELECT p.*, e.full_name FROM wage_payments p JOIN employees e ON e.id = p.employee_id "
                   "WHERE p.id = ?", (payment_id,)).fetchone()
    if not p:
        raise HTTPException(404, "Payment not found")
    if p["voided_at"]:
        raise HTTPException(409, "This payment was already cancelled")
    db.execute("UPDATE wage_payments SET voided_at = ?, voided_by = ? WHERE id = ?", (iso_now(), user["id"], payment_id))
    db.execute("UPDATE attendance SET payment_id = NULL WHERE payment_id = ?", (payment_id,))
    audit.log(db, user, "void", "wage_payment", payment_id, p["site_id"],
              {"employee": p["full_name"], "amount": num(p["amount"]), "from": p["period_start"], "to": p["period_end"]})
    db.commit()
    return {"ok": True}
