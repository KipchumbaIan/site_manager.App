"""File builders for CSV, Excel and PDF exports."""
import base64
import csv
import io
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.drawing.image import Image as ExcelImage
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.utils import ImageReader
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (Image as PDFImage, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from .utils import now

CSV_TYPE = "text/csv; charset=utf-8"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF_TYPE = "application/pdf"


def kes(v) -> str:
    return f"KES {float(v):,.2f}"


def safe_cell(v):
    """Stop spreadsheet apps from running text such as '=cmd()' typed into a name or note."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


# ---------- CSV ----------
def make_csv(headers, rows) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(headers)
    for r in rows:
        w.writerow([safe_cell(c) for c in r])
    return ("﻿" + buf.getvalue()).encode("utf-8")  # BOM so Excel reads it as UTF-8


# ---------- Excel ----------
def company_branding(db):
    rows = db.execute(
        "SELECT key, value FROM settings WHERE key IN ('company_name', 'company_logo_data')"
    ).fetchall()
    values = {row["key"]: row["value"] for row in rows}
    logo_data = values.get("company_logo_data")
    logo_bytes = base64.b64decode(logo_data.partition(",")[2], validate=True) if logo_data else None
    return values.get("company_name", ""), logo_bytes


def _pdf_logo(logo_bytes):
    if not logo_bytes:
        return None
    image = ImageReader(io.BytesIO(logo_bytes))
    image_width, image_height = image.getSize()
    scale = min(42 * mm / image_width, 20 * mm / image_height)
    return PDFImage(io.BytesIO(logo_bytes), width=image_width * scale, height=image_height * scale)


def make_xlsx(sheets, company_name="", logo_bytes=None) -> bytes:
    """sheets: [(title, headers, rows, money_col_indexes, total_row_or_None)]"""
    wb = Workbook()
    wb.remove(wb.active)
    for title, headers, rows, money_cols, total in sheets:
        ws = wb.create_sheet(title[:31])
        header_row = 6 if logo_bytes else 1
        if logo_bytes:
            for _ in range(5):
                ws.append([])
        ws.append(headers)
        for c in ws[header_row]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="2F4858")
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        if logo_bytes:
            image = ExcelImage(io.BytesIO(logo_bytes))
            scale = min(120 / image.width, 40 / image.height)
            image.width *= scale
            image.height *= scale
            ws.add_image(image, "A1")
            ws.row_dimensions[1].height = 32
            if company_name:
                ws["D2"] = safe_cell(company_name)
                ws["D2"].font = Font(bold=True, size=16, color="2F4858")
        for r in rows:
            ws.append([safe_cell(c) for c in r])
        if total:
            ws.append(total)
            for c in ws[ws.max_row]:
                c.font = Font(bold=True)
        for col in money_cols:
            for row in ws.iter_rows(min_row=header_row + 1, min_col=col + 1, max_col=col + 1):
                row[0].number_format = '#,##0.00'
        for i, h in enumerate(headers, 1):
            longest = max([len(str(h))] + [len(str(r[i - 1])) for r in rows if i - 1 < len(r)] + [0])
            ws.column_dimensions[get_column_letter(i)].width = min(max(10, longest + 2), 40)
        ws.freeze_panes = f"A{header_row + 1}"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------- PDF ----------
_styles = getSampleStyleSheet()
H1 = ParagraphStyle("h1", parent=_styles["Title"], fontSize=16, spaceAfter=2, alignment=0)
H2 = ParagraphStyle("h2", parent=_styles["Heading2"], fontSize=11, spaceBefore=10, spaceAfter=4)
SMALL = ParagraphStyle("small", parent=_styles["Normal"], fontSize=8.5, textColor=colors.HexColor("#444444"))
CELL = ParagraphStyle("cell", parent=_styles["Normal"], fontSize=8, leading=9.5)
CELLB = ParagraphStyle("cellb", parent=CELL, fontName="Helvetica-Bold")
DARK = colors.HexColor("#2F4858")
ZEBRA = colors.HexColor("#F2F5F7")


def _footer(title):
    def draw(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#666666"))
        w, _ = doc.pagesize
        canvas.drawString(doc.leftMargin, 8 * mm, f"{title}  |  Generated {now():%d %b %Y %H:%M}")
        canvas.drawRightString(w - doc.rightMargin, 8 * mm, f"Page {doc.page}")
        canvas.restoreState()
    return draw


def make_table(headers, rows, col_widths=None, right_cols=(), total=None, row_height=None, total_font_size=None):
    """A styled table. right_cols are numeric columns; row_height makes rows tall (for signatures)."""
    def cell(v, bold=False, right=False, font_size=None):
        options = {"alignment": 2 if right else 0}
        if font_size:
            options.update(fontSize=font_size, leading=font_size * 1.2)
        st = ParagraphStyle("c", parent=CELLB if bold else CELL, **options)
        return Paragraph(escape(str(v)), st)

    data = [[Paragraph(f"<font color='white'><b>{escape(h)}</b></font>",
                       ParagraphStyle("h", parent=CELL, alignment=2 if i in right_cols else 0))
             for i, h in enumerate(headers)]]
    for r in rows:
        data.append([cell(v, right=i in right_cols) for i, v in enumerate(r)])
    if total:
        data.append([cell(v, bold=True, right=i in right_cols, font_size=total_font_size)
                     for i, v in enumerate(total)])
    heights = None
    if row_height:  # tall rows leave room to sign by hand
        heights = [None] + [row_height] * len(rows) + ([None] if total else [])
    t = Table(data, colWidths=col_widths, repeatRows=1, rowHeights=heights)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), DARK),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#B8C2CC")),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2 if total else -1), [colors.white, ZEBRA]),
    ]
    if total:
        style.append(("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#DCE4EA")))
    t.setStyle(TableStyle(style))
    return t


def make_pdf(title, subtitle_lines, sections, landscape_mode=True, footer_title=None,
             company_name="", logo_bytes=None) -> bytes:
    """sections: list of flowables (use H2 paragraphs and make_table)."""
    buf = io.BytesIO()
    size = landscape(A4) if landscape_mode else A4
    doc = SimpleDocTemplate(buf, pagesize=size, leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=12 * mm, bottomMargin=15 * mm, title=title)
    story = []
    logo = _pdf_logo(logo_bytes)
    if logo:
        story.extend([logo, Spacer(1, 4)])
    if company_name:
        story.append(Paragraph(escape(company_name), SMALL))
    story.append(Paragraph(escape(title), H1))
    for line in subtitle_lines:
        story.append(Paragraph(escape(line), SMALL))
    story.append(Spacer(1, 6))
    story.extend(sections)
    footer = _footer(footer_title or title)
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def page_width(landscape_mode=True):
    return (landscape(A4)[0] if landscape_mode else A4[0]) - 24 * mm
