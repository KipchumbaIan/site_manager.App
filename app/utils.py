"""Shared helpers: dates, money and the pay rules (single source of truth)."""
import json
import os
from bisect import bisect_right
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

from fastapi import HTTPException

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo(os.environ.get("APP_TZ", "Africa/Nairobi"))
except Exception:  # tzdata missing: Kenya is a fixed UTC+3
    TZ = timezone(timedelta(hours=3))

HOURS_PER_DAY = 8
HALF_DAY_FACTOR = Decimal("0.5")
STATUSES = ("present", "half_day", "absent")


# ---------- dates ----------
def now() -> datetime:
    return datetime.now(TZ)


def today() -> date:
    return now().date()


def iso_now() -> str:
    return now().isoformat(timespec="seconds")


def parse_date(value: str, field: str = "date") -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise HTTPException(422, f"{field}: use the format YYYY-MM-DD")


def date_range(start: str, end: str):
    s, e = parse_date(start, "start"), parse_date(end, "end")
    if e < s:
        raise HTTPException(422, "The end date must not be before the start date")
    if (e - s).days > 3660:
        raise HTTPException(422, "Choose a period of 10 years or less")
    return s.isoformat(), e.isoformat()


# ---------- money ----------
def D(x) -> Decimal:
    return x if isinstance(x, Decimal) else Decimal(str(x))


def q2(x) -> Decimal:
    return D(x).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def num(x) -> float:
    return float(q2(x))


def day_pay(wage, status: str, overtime_hours, multiplier):
    """(base_pay, overtime_pay) for one attendance record.

    Present = full wage, Half-day = 50%, Absent = 0.
    Overtime = hours x (wage / 8) x multiplier, only on days worked.
    """
    wage = D(wage)
    if status == "present":
        base = wage
    elif status == "half_day":
        base = wage * HALF_DAY_FACTOR
    else:
        base = Decimal(0)
    ot = Decimal(0)
    if status != "absent" and overtime_hours:
        ot = wage / HOURS_PER_DAY * D(multiplier) * D(overtime_hours)
    return q2(base), q2(ot)


def get_overtime_multiplier(db) -> float:
    row = db.execute("SELECT value FROM settings WHERE key = 'overtime_multiplier'").fetchone()
    return float(row["value"]) if row else 1.5


# ---------- wage history ----------
def load_wage_histories(db, employee_ids):
    """{employee_id: [(effective_from, wage), ...]} sorted by date."""
    ids = list(set(employee_ids))
    hist = {i: [] for i in ids}
    for i in range(0, len(ids), 500):  # stay below SQLite's variable limit
        chunk = ids[i:i + 500]
        rows = db.execute(
            f"SELECT employee_id, effective_from, daily_wage FROM employee_wage_history "
            f"WHERE employee_id IN ({','.join('?' * len(chunk))}) ORDER BY effective_from",
            chunk,
        ).fetchall()
        for r in rows:
            hist[r["employee_id"]].append((r["effective_from"], D(r["daily_wage"])))
    return hist


def wage_on(history, day: str) -> Decimal:
    """Daily wage in force on `day` (ISO string). Before the first entry, the first wage applies."""
    dates = [h[0] for h in history]
    i = bisect_right(dates, day)
    return history[max(i - 1, 0)][1]


# ---------- misc ----------
def to_json(obj) -> str:
    return json.dumps(obj, default=str, ensure_ascii=False)


def unique_error(exc, message):
    """Turn a database integrity error into a friendly 409."""
    raise HTTPException(409, message) from exc
