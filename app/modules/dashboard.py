"""Dashboard: one card per site the user may see."""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends

from ..db import get_db, in_clause
from ..security import current_user, scope_sites
from ..utils import date_range, num, today
from .payroll import summarize

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("")
def dashboard(start: Optional[str] = None, end: Optional[str] = None, user=Depends(current_user), db=Depends(get_db)):
    """Per-site numbers. The pay period defaults to the current month."""
    t = today()
    if not start or not end:
        start, end = t.replace(day=1).isoformat(), t.isoformat()
    start, end = date_range(start, end)
    ids = scope_sites(user)
    ph = in_clause(ids)
    sites = [dict(r) for r in db.execute(f"SELECT id, name, location, status, is_active FROM sites WHERE id IN {ph} "
                                         "ORDER BY status, name", ids)]
    headcount = {r["site_id"]: r["n"] for r in db.execute(
        f"SELECT site_id, COUNT(*) AS n FROM employees WHERE status = 'active' AND site_id IN {ph} GROUP BY site_id", ids)}
    marks = {}
    for r in db.execute(f"SELECT site_id, status, COUNT(*) AS n FROM attendance WHERE date = ? AND site_id IN {ph} "
                        "GROUP BY site_id, status", [t.isoformat(), *ids]):
        marks.setdefault(r["site_id"], {})[r["status"]] = r["n"]
    low = {}
    for r in db.execute(f"SELECT id, site_id, name, unit, quantity_in_stock, reorder_level FROM materials "
                        f"WHERE site_id IN {ph} AND quantity_in_stock < reorder_level ORDER BY name", ids):
        low.setdefault(r["site_id"], []).append({"id": r["id"], "name": r["name"], "unit": r["unit"],
                                                 "quantity_in_stock": float(r["quantity_in_stock"]),
                                                 "reorder_level": float(r["reorder_level"])})
    pay = {s["site_id"]: s for s in summarize(db, ids, start, end)["sites"]}
    expenses = {
        r["site_id"]: dict(r) for r in db.execute(
            f"SELECT site_id, SUM(amount) AS total, "
            f"SUM(CASE WHEN paid_on IS NULL THEN amount ELSE 0 END) AS unpaid "
            f"FROM site_expenses WHERE site_id IN {ph} AND expense_date BETWEEN ? AND ? GROUP BY site_id",
            [*ids, start, end],
        )
    }

    totals = {"employees": 0, "present_today": 0, "wages_payable": 0.0,
              "expenses_total": 0.0, "expenses_payable": 0.0, "low_stock_items": 0}
    for s in sites:
        m = marks.get(s["id"], {})
        n = headcount.get(s["id"], 0)
        expense = expenses.get(s["id"], {})
        s["employees"] = n
        s["today"] = {"present": m.get("present", 0), "half_day": m.get("half_day", 0), "absent": m.get("absent", 0),
                      "not_marked": max(n - sum(m.values()), 0)}
        s["wages_payable"] = pay.get(s["id"], {}).get("unpaid_pay", 0.0)   # still owed
        s["wages_earned"] = pay.get(s["id"], {}).get("total_pay", 0.0)
        s["expenses_total"] = num(expense.get("total") or 0)
        s["expenses_payable"] = num(expense.get("unpaid") or 0)
        s["low_stock"] = low.get(s["id"], [])
        totals["employees"] += n
        totals["present_today"] += m.get("present", 0) + m.get("half_day", 0)
        totals["wages_payable"] += s["wages_payable"]
        totals["expenses_total"] += s["expenses_total"]
        totals["expenses_payable"] += s["expenses_payable"]
        totals["low_stock_items"] += len(s["low_stock"])
    totals["wages_payable"] = round(totals["wages_payable"], 2)
    totals["expenses_total"] = round(totals["expenses_total"], 2)
    totals["expenses_payable"] = round(totals["expenses_payable"], 2)
    return {"date": t.isoformat(), "start": start, "end": end, "sites": sites, "totals": totals}
