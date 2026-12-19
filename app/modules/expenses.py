"""Site expenses: add and edit day-to-day costs for each construction site."""
from datetime import date as Date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator

from .. import audit
from ..db import get_db, in_clause
from ..security import check_site, check_site_active, current_user, scope_sites
from ..utils import date_range, iso_now, num, today

router = APIRouter(prefix="/api/expenses", tags=["expenses"])


class ExpenseIn(BaseModel):
    site_id: int
    expense_date: Optional[Date] = None
    date: Optional[Date] = None
    category: str = Field(default="Other", min_length=2, max_length=60)
    description: Optional[str] = Field(None, max_length=200)
    amount: float = Field(gt=0, le=100_000_000)
    payment_method: Literal["cash", "mpesa", "bank", "other"] = "cash"
    reference: Optional[str] = Field(None, max_length=100)
    notes: Optional[str] = Field(None, max_length=300)

    @field_validator("category")
    @classmethod
    def tidy_category(cls, v):
        return " ".join(v.split())

    @field_validator("amount")
    @classmethod
    def two_decimal_places(cls, v):
        if round(v, 2) != v:
            raise ValueError("amount may have at most 2 decimal places")
        return v

    @model_validator(mode="after")
    def valid_date(self):
        chosen = self.expense_date or self.date
        if chosen is None:
            raise ValueError("expense_date is required")
        if chosen > today():
            raise ValueError("expense_date cannot be in the future")
        self.expense_date = chosen
        return self


class ExpenseUpdate(BaseModel):
    expense_date: Optional[Date] = None
    date: Optional[Date] = None
    category: Optional[str] = Field(None, min_length=2, max_length=60)
    description: Optional[str] = Field(None, max_length=200)
    amount: Optional[float] = Field(None, gt=0, le=100_000_000)
    payment_method: Optional[Literal["cash", "mpesa", "bank", "other"]] = None
    reference: Optional[str] = Field(None, max_length=100)
    notes: Optional[str] = Field(None, max_length=300)

    @field_validator("category")
    @classmethod
    def tidy_category(cls, v):
        return " ".join(v.split()) if v else v

    @field_validator("amount")
    @classmethod
    def two_decimal_places(cls, v):
        if v is not None and round(v, 2) != v:
            raise ValueError("amount may have at most 2 decimal places")
        return v

    @model_validator(mode="after")
    def valid_date(self):
        chosen = self.expense_date or self.date
        if chosen is not None and chosen > today():
            raise ValueError("expense_date cannot be in the future")
        return self


def _row(row):
    d = dict(row)
    d["amount"] = num(d["amount"])
    d["date"] = d["expense_date"]
    d["description"] = d["description"] or ""
    d["reference"] = d["reference"] or ""
    d["notes"] = d["notes"] or ""
    d["payment_method"] = d["payment_method"] or "cash"
    d["created_by_name"] = d.get("created_by_name") or ""
    d["paid_by_name"] = d.get("paid_by_name") or ""
    return d


def get_expense(db, user, expense_id):
    row = db.execute(
        "SELECT e.*, s.name AS site_name, u.full_name AS created_by_name, "
        "p.full_name AS paid_by_name "
        "FROM site_expenses e JOIN sites s ON s.id = e.site_id "
        "LEFT JOIN users u ON u.id = e.created_by LEFT JOIN users p ON p.id = e.paid_by WHERE e.id = ?",
        (expense_id,),
    ).fetchone()
    if not row or row["site_id"] not in user["site_ids"]:
        raise HTTPException(404, "Expense not found")
    return row


@router.get("")
def list_expenses(start: Optional[str] = None, end: Optional[str] = None, site_id: Optional[int] = None,
                  category: Optional[str] = None, q: Optional[str] = None,
                  user=Depends(current_user), db=Depends(get_db)):
    ids = scope_sites(user, site_id)
    sql = ("SELECT e.*, s.name AS site_name, u.full_name AS created_by_name, "
           "p.full_name AS paid_by_name "
           "FROM site_expenses e JOIN sites s ON s.id = e.site_id "
           "LEFT JOIN users u ON u.id = e.created_by LEFT JOIN users p ON p.id = e.paid_by "
           f"WHERE e.site_id IN {in_clause(ids)}")
    params = list(ids)
    if start or end:
        if not (start and end):
            raise HTTPException(422, "Provide both start and end")
        start, end = date_range(start, end)
        sql += " AND e.expense_date BETWEEN ? AND ?"
        params += [start, end]
    if category and category.strip():
        sql += " AND LOWER(e.category) = ?"
        params.append(category.strip().lower())
    if q and q.strip():
        sql += " AND (LOWER(e.category) LIKE ? OR LOWER(COALESCE(e.description,'')) LIKE ? OR LOWER(COALESCE(e.reference,'')) LIKE ?)"
        term = f"%{q.strip().lower()}%"
        params += [term, term, term]
    rows = db.execute(sql + " ORDER BY e.expense_date DESC, e.id DESC", params).fetchall()
    total = sum((r["amount"] or 0) for r in rows)
    return {"expenses": [_row(r) for r in rows], "total": num(total)}


@router.post("", status_code=201)
def create_expense(body: ExpenseIn, user=Depends(current_user), db=Depends(get_db)):
    check_site_active(db, user, body.site_id)
    now = iso_now()
    cur = db.execute(
        "INSERT INTO site_expenses (site_id, expense_date, category, description, amount, payment_method, "
        "reference, notes, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (body.site_id, body.expense_date.isoformat(), body.category.strip(),
         (body.description or "").strip() or None, body.amount, body.payment_method,
         (body.reference or "").strip() or None, (body.notes or "").strip() or None,
         user["id"], now, now),
    )
    audit.log(db, user, "create", "expense", cur.lastrowid, body.site_id, {
        "expense_date": body.expense_date.isoformat(), "category": body.category.strip(),
        "description": body.description, "amount": body.amount,
    })
    db.commit()
    return {"id": cur.lastrowid}


@router.patch("/{expense_id}")
def update_expense(expense_id: int, body: ExpenseUpdate, user=Depends(current_user), db=Depends(get_db)):
    expense = get_expense(db, user, expense_id)
    check_site_active(db, user, expense["site_id"])
    if expense["paid_on"]:
        raise HTTPException(409, "This expense has already been paid and cannot be edited")
    changes = body.model_dump(exclude_unset=True)
    changes.pop("date", None)
    if "expense_date" in changes:
        chosen = changes.pop("expense_date")
        if chosen is not None:
            changes["expense_date"] = chosen.isoformat()
    elif body.date is not None:
        changes["expense_date"] = body.date.isoformat()
    for key in ("category", "description", "reference", "notes"):
        if key in changes and changes[key] is not None:
            changes[key] = changes[key].strip() or None
    if not changes:
        raise HTTPException(422, "Nothing to update")
    changes["updated_at"] = iso_now()
    db.execute(
        f"UPDATE site_expenses SET {', '.join(f'{key} = ?' for key in changes)} WHERE id = ?",
        [*changes.values(), expense_id],
    )
    audit.log(db, user, "update", "expense", expense_id, expense["site_id"], {
        key: {"from": expense[key], "to": value} for key, value in changes.items() if key != "updated_at"
    })
    db.commit()
    return {"ok": True}


@router.delete("/{expense_id}")
def delete_expense(expense_id: int, user=Depends(current_user), db=Depends(get_db)):
    expense = get_expense(db, user, expense_id)
    check_site_active(db, user, expense["site_id"])
    if expense["paid_on"]:
        raise HTTPException(409, "This expense has already been paid and cannot be deleted")
    db.execute("DELETE FROM site_expenses WHERE id = ?", (expense_id,))
    audit.log(db, user, "delete", "expense", expense_id, expense["site_id"],
              {"category": expense["category"], "amount": num(expense["amount"]),
               "expense_date": expense["expense_date"]})
    db.commit()
    return {"ok": True}
