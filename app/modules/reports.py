"""Reports (payroll and attendance), pay sheets and payslips, with JSON / CSV / Excel / PDF output."""
import calendar
import io
import re
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from .. import exports as X
from ..db import get_db, in_clause
from ..security import current_user, scope_sites
from ..utils import date_range, parse_date, today
from .employees import get_employee
from .payroll import priced_rows, attendance_rows, summarize

router = APIRouter(prefix="/api/reports", tags=["reports"])

STATUS_LABEL = {"present": "Present", "half_day": "Half-day", "absent": "Absent"}


# ---------- helpers ----------
def resolve_period(period: Optional[str], date: Optional[str], start: Optional[str], end: Optional[str]):
    """daily / weekly (Mon-Sun) / monthly around `date`, or a custom start-end."""
    if period and period != "custom":
        ref = parse_date(date, "date") if date else today()
        if period == "daily":
            s = e = ref
        elif period == "weekly":
            s = ref - timedelta(days=ref.weekday())
            e = s + timedelta(days=6)
        elif period == "monthly":
            s = ref.replace(day=1)
            e = ref.replace(day=calendar.monthrange(ref.year, ref.month)[1])
        else:
            raise HTTPException(422, "period must be daily, weekly, monthly or custom")
        return s.isoformat(), e.isoformat()
    if not start or not end:
        raise HTTPException(422, "Give a start and end date, or a period")
    return date_range(start, end)


def scope_label(db, site_ids, department_id=None):
    names = [r["name"] for r in db.execute(
        f"SELECT name FROM sites WHERE id IN {in_clause(site_ids)} ORDER BY name", site_ids)]
    label = "All sites" if len(names) > 3 else ", ".join(names) or "No sites"
    if department_id:
        d = db.execute("SELECT name FROM departments WHERE id = ?", (department_id,)).fetchone()
        if d:
            label += f"  |  Department: {d['name']}"
    return label


def pretty_range(start, end):
    s, e = parse_date(start), parse_date(end)
    return f"{s:%d %b %Y}" if s == e else f"{s:%d %b %Y} to {e:%d %b %Y}"


def file_response(content: bytes, media_type: str, name: str):
    name = re.sub(r"[^A-Za-z0-9._-]", "_", name)
    return Response(content, media_type=media_type,
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


EMP_HEAD = ["Employee", "National ID", "Role", "Site", "Department", "Present", "Half-days", "Absent", "Days worked",
            "Attendance %", "Overtime hrs", "Basic pay (KES)", "Overtime pay (KES)", "Total pay (KES)", "Paid (KES)",
            "Balance due (KES)"]


def emp_row(e):
    return [e["full_name"], e["national_id"], e["job_role"], e["sites"], e["departments"], e["present"],
            e["half_days"], e["absent"], e["days_worked"],
            "" if e["attendance_rate"] is None else e["attendance_rate"], e["overtime_hours"],
            e["base_pay"], e["overtime_pay"], e["total_pay"], e["paid_pay"], e["unpaid_pay"]]


def emp_total(g):
    return ["TOTAL", "", "", "", "", g["present"], g["half_days"], g["absent"], g["days_worked"],
            "" if g["attendance_rate"] is None else g["attendance_rate"], g["overtime_hours"],
            g["base_pay"], g["overtime_pay"], g["total_pay"], g["paid_pay"], g["unpaid_pay"]]


def dep_rows(s):
    return [[d["site_name"], d["department_name"], d["employees"], d["present"], d["half_days"], d["absent"],
             d["attendance_rate"] if d["attendance_rate"] is not None else "", d["total_pay"]]
            for d in s["departments"]]


DEP_HEAD = ["Site", "Department", "Employees", "Present", "Half-days", "Absent", "Attendance %", "Total pay (KES)"]


def site_rows(s):
    return [[x["site_name"], x["employees"], x["present"], x["half_days"], x["absent"],
             x["attendance_rate"] if x["attendance_rate"] is not None else "", x["overtime_pay"], x["total_pay"]]
            for x in s["sites"]]


SITE_HEAD = ["Site", "Employees", "Present", "Half-days", "Absent", "Attendance %", "Overtime pay (KES)", "Total pay (KES)"]


def _clean(s):
    return {k: v for k, v in s.items() if k != "rows"}


def _fmt(v):
    return f"{v:,.2f}" if isinstance(v, float) else (f"{v:,}" if isinstance(v, int) else str(v))


def _fmt_rows(rows):
    return [[_fmt(c) if isinstance(c, (int, float)) else c for c in r] for r in rows]


# ---------- payroll report ----------
@router.get("/payroll")
def payroll_report(start: Optional[str] = None, end: Optional[str] = None, period: Optional[str] = None,
                   date: Optional[str] = None, site_id: Optional[int] = None, department_id: Optional[int] = None,
                   format: str = Query("json", pattern="^(json|csv|xlsx|pdf)$"),
                   user=Depends(current_user), db=Depends(get_db)):
    start, end = resolve_period(period, date, start, end)
    sites = scope_sites(user, site_id)
    s = summarize(db, sites, start, end, department_id)
    if format == "json":
        return _clean(s)
    base = f"payroll_{start}_{end}"
    g = s["grand_total"]
    if format == "csv":
        return file_response(X.make_csv(EMP_HEAD, [emp_row(e) for e in s["employees"]] + [emp_total(g)]),
                             X.CSV_TYPE, base + ".csv")
    if format == "xlsx":
        sheets = [("Employees", EMP_HEAD, [emp_row(e) for e in s["employees"]], {11, 12, 13, 14, 15}, emp_total(g)),
                  ("Departments", DEP_HEAD, dep_rows(s), {7}, None),
                  ("Sites", SITE_HEAD, site_rows(s), {6, 7}, None)]
        return file_response(X.make_xlsx(sheets), X.XLSX_TYPE, base + ".xlsx")

    # PDF
    W = X.page_width()
    sections = [Paragraph("Grand total payable", X.H2),
                X.make_table(["Employees", "Days worked", "Overtime hrs", "Total earned", "Already paid", "BALANCE DUE"],
                             [[g["employees"], _fmt(g["days_worked"]), _fmt(g["overtime_hours"]), X.kes(g["total_pay"]),
                               X.kes(g["paid_pay"]), X.kes(g["unpaid_pay"])]],
                             right_cols={0, 1, 2, 3, 4, 5}),
                Paragraph("Per employee", X.H2)]
    fractions = (.14, .08, .07, .09, .08, .05, .04, .04, .05, .05, .05, .09, .09, .08)
    keep = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 13, 14, 15]      # PDF omits the basic / overtime split to fit the page
    widths = [W * f / sum(fractions) for f in fractions]
    sections.append(X.make_table(
        ["Employee", "ID", "Role", "Site", "Dept", "Pres", "Half", "Abs", "Days", "Att. %", "OT hrs",
         "Total", "Paid", "Due (KES)"],
        _fmt_rows([[emp_row(e)[i] for i in keep] for e in s["employees"]]),
        col_widths=widths, right_cols=set(range(5, 14)),
        total=_fmt_rows([[emp_total(g)[i] for i in keep]])[0]))
    if s["departments"]:
        sections += [Paragraph("Per department", X.H2),
                     X.make_table(DEP_HEAD, _fmt_rows(dep_rows(s)), right_cols=set(range(2, 8)))]
    if s["sites"]:
        sections += [Paragraph("Per site", X.H2),
                     X.make_table(SITE_HEAD, _fmt_rows(site_rows(s)), right_cols=set(range(1, 8)))]
    pdf = X.make_pdf("Payroll Report", [scope_label(db, sites, department_id), pretty_range(start, end)], sections)
    return file_response(pdf, X.PDF_TYPE, base + ".pdf")


# ---------- attendance summary ----------
ATT_HEAD = ["Employee", "National ID", "Site", "Department", "Days recorded", "Present", "Half-days", "Absent",
            "Days worked", "Attendance %"]


@router.get("/attendance")
def attendance_report(start: Optional[str] = None, end: Optional[str] = None, period: Optional[str] = None,
                      date: Optional[str] = None, site_id: Optional[int] = None, department_id: Optional[int] = None,
                      format: str = Query("json", pattern="^(json|csv|xlsx|pdf)$"),
                      user=Depends(current_user), db=Depends(get_db)):
    """Attendance rate per employee and per site (days worked / days recorded; a half-day counts 0.5)."""
    start, end = resolve_period(period, date, start, end)
    sites = scope_sites(user, site_id)
    s = summarize(db, sites, start, end, department_id)
    if format == "json":
        return _clean(s)

    def row(e):
        return [e["full_name"], e["national_id"], e["sites"], e["departments"], e["days_recorded"], e["present"],
                e["half_days"], e["absent"], e["days_worked"], "" if e["attendance_rate"] is None else e["attendance_rate"]]

    srows = [[x["site_name"], x["employees"], x["days_recorded"], x["present"], x["half_days"], x["absent"],
              x["attendance_rate"] if x["attendance_rate"] is not None else ""] for x in s["sites"]]
    shead = ["Site", "Employees", "Days recorded", "Present", "Half-days", "Absent", "Attendance %"]
    base = f"attendance_{start}_{end}"
    rows = [row(e) for e in s["employees"]]
    if format == "csv":
        return file_response(X.make_csv(ATT_HEAD, rows), X.CSV_TYPE, base + ".csv")
    if format == "xlsx":
        return file_response(X.make_xlsx([("Per employee", ATT_HEAD, rows, set(), None),
                                          ("Per site", shead, srows, set(), None)]), X.XLSX_TYPE, base + ".xlsx")
    sections = [Paragraph("Attendance rate per site", X.H2),
                X.make_table(shead, _fmt_rows(srows), right_cols=set(range(1, 7))),
                Paragraph("Attendance rate per employee", X.H2),
                X.make_table(ATT_HEAD, _fmt_rows(rows), right_cols=set(range(4, 10)))]
    pdf = X.make_pdf("Attendance Summary", [scope_label(db, sites, department_id), pretty_range(start, end),
                                            "Attendance % = days worked / days recorded (a half-day counts as 0.5)"], sections)
    return file_response(pdf, X.PDF_TYPE, base + ".pdf")


# ---------- pay sheet (one page for everyone, with a signature column) ----------
@router.get("/paysheet")
def paysheet(start: Optional[str] = None, end: Optional[str] = None, period: Optional[str] = None,
             date: Optional[str] = None, site_id: Optional[int] = None, department_id: Optional[int] = None,
             user=Depends(current_user), db=Depends(get_db)):
    start, end = resolve_period(period, date, start, end)
    sites = scope_sites(user, site_id)
    s = summarize(db, sites, start, end, department_id)
    W = X.page_width()
    rows = [[i, e["full_name"], e["national_id"], e["present"], e["half_days"], e["absent"], _fmt(e["overtime_hours"]),
             _fmt(e["total_pay"]), _fmt(e["paid_pay"]), _fmt(e["unpaid_pay"]), ""] for i, e in enumerate(s["employees"], 1)]
    g = s["grand_total"]
    fractions = (.04, .19, .09, .06, .05, .06, .06, .10, .10, .10, .15)
    widths = [W * f / sum(fractions) for f in fractions]
    table = X.make_table(["#", "Employee", "National ID", "Present", "Half", "Absent", "OT hrs", "Earned (KES)",
                          "Paid before", "Due now (KES)", "Signature"], rows, col_widths=widths, right_cols={3, 4, 5, 6, 7, 8, 9},
                         total=["", "TOTAL", "", g["present"], g["half_days"], g["absent"], _fmt(g["overtime_hours"]),
                                _fmt(g["total_pay"]), _fmt(g["paid_pay"]), _fmt(g["unpaid_pay"]), ""], row_height=26)
    sign = Table([["Prepared by: ______________________", "Approved by: ______________________",
                   "Date: ______________"]], colWidths=[W / 3] * 3)
    sign.setStyle(TableStyle([("TOPPADDING", (0, 0), (-1, -1), 18)]))
    pdf = X.make_pdf("Pay Sheet", [scope_label(db, sites, department_id), pretty_range(start, end)],
                     [table, Spacer(1, 10), KeepTogether([sign])], footer_title="Pay Sheet")
    return file_response(pdf, X.PDF_TYPE, f"paysheet_{start}_{end}.pdf")


# ---------- payslips ----------
def _payslip_story(db, emp, rows, start, end, W):
    """Flowables for one employee's payslip."""
    story = [Paragraph("PAYSLIP", X.H1),
             Paragraph(f"Period: {pretty_range(start, end)}", X.SMALL), Spacer(1, 6)]
    info = Table([["Employee", emp["full_name"], "National ID", emp["national_id"]],
                  ["Job role", emp["job_role"], "Phone", emp["phone"]],
                  ["Site", emp["site_name"], "Department", emp["department_name"]]],
                 colWidths=[W * .15, W * .35, W * .15, W * .35])
    info.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 9), ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                              ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                              ("LINEBELOW", (0, -1), (-1, -1), 0.5, colors.grey)]))
    story += [info, Spacer(1, 8)]
    present = sum(r["status"] == "present" for r in rows)
    half = sum(r["status"] == "half_day" for r in rows)
    absent = sum(r["status"] == "absent" for r in rows)
    ot_h = sum(float(r["overtime_hours"]) for r in rows if r["status"] != "absent")
    base = sum(r["base_pay"] for r in rows)
    ot = sum(r["overtime_pay"] for r in rows)
    paid = sum((r["total_pay"] for r in rows if r["payment_id"] is not None), 0)
    lines = [[r["date"], STATUS_LABEL[r["status"]], _fmt(float(r["daily_wage"])),
              _fmt(float(r["overtime_hours"])) if r["overtime_hours"] else "-",
              _fmt(float(r["base_pay"])), _fmt(float(r["overtime_pay"])) if r["overtime_pay"] else "-",
              _fmt(float(r["total_pay"]))] for r in rows]
    widths = [W * f for f in (.16, .15, .15, .12, .14, .14, .14)]
    story.append(X.make_table(["Date", "Status", "Day rate", "OT hrs", "Basic", "Overtime", "Pay (KES)"],
                              lines or [["No attendance recorded in this period", "", "", "", "", "", ""]],
                              col_widths=widths, right_cols={2, 3, 4, 5, 6}))
    summ = Table([["Days present", present, "Basic pay", X.kes(base)],
                  ["Half-days", half, "Overtime pay", X.kes(ot)],
                  ["Days absent", absent, "GROSS PAY", X.kes(base + ot)],
                  ["Overtime hours", _fmt(ot_h), "Already paid", X.kes(paid)],
                  ["", "", "BALANCE DUE", X.kes(base + ot - paid)]],
                 colWidths=[W * .25, W * .15, W * .25, W * .35])
    summ.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 9.5), ("ALIGN", (3, 0), (3, -1), "RIGHT"),
                              ("FONTNAME", (2, 2), (3, 2), "Helvetica-Bold"), ("FONTSIZE", (2, 2), (3, 2), 11),
                              ("BACKGROUND", (2, 2), (3, 2), colors.HexColor("#DCE4EA")),
                              ("FONTNAME", (2, 4), (3, 4), "Helvetica-Bold"), ("FONTSIZE", (2, 4), (3, 4), 11),
                              ("BACKGROUND", (2, 4), (3, 4), colors.HexColor("#F8E3A3")),
                              ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    sign = Table([["Received in cash by (signature):", "______________________________", "Date:", "______________"]],
                 colWidths=[W * .30, W * .35, W * .08, W * .27])
    sign.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 9), ("TOPPADDING", (0, 0), (-1, -1), 26)]))
    story += [Spacer(1, 8), KeepTogether([summ, sign])]
    return story


@router.get("/payslip")
def payslips(start: Optional[str] = None, end: Optional[str] = None, period: Optional[str] = None,
             date: Optional[str] = None, employee_id: Optional[int] = None, site_id: Optional[int] = None,
             department_id: Optional[int] = None, user=Depends(current_user), db=Depends(get_db)):
    """A payslip PDF for one employee, or (without employee_id) one page per employee in the chosen scope."""
    start, end = resolve_period(period, date, start, end)
    W = X.page_width(landscape_mode=False)
    if employee_id:
        emp = get_employee(db, user, employee_id)
        emps = [emp]
        rows_by = {employee_id: priced_rows(db, attendance_rows(db, user["site_ids"], start, end, employee_id=employee_id))}
    else:
        sites = scope_sites(user, site_id)
        s = summarize(db, sites, start, end, department_id)
        ids = [e["employee_id"] for e in s["employees"]]
        if not ids:
            raise HTTPException(404, "No attendance was recorded in this period")
        emps = db.execute(
            "SELECT e.id, e.full_name, e.national_id, e.phone, e.job_role, d.name AS department_name, s.name AS site_name "
            "FROM employees e JOIN departments d ON d.id = e.department_id JOIN sites s ON s.id = e.site_id "
            f"WHERE e.id IN {in_clause(ids)} ORDER BY e.full_name", ids).fetchall()
        rows_by = {}
        for r in s["rows"]:
            rows_by.setdefault(r["employee_id"], []).append(r)
    story = []
    for i, emp in enumerate(emps):
        if i:
            story.append(PageBreak())
        story += _payslip_story(db, emp, rows_by.get(emp["id"], []), start, end, W)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm,
                            bottomMargin=15 * mm, title="Payslip")
    footer = X._footer("Payslip")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    name = f"payslip_{emps[0]['full_name']}_{start}_{end}" if len(emps) == 1 else f"payslips_{start}_{end}"
    return file_response(buf.getvalue(), X.PDF_TYPE, name + ".pdf")
