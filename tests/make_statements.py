"""Made-up statements in the layouts Nigerian banks use, for tests. No real account is in here."""

from __future__ import annotations

import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

ROWS = [
    # day, narration, debit, credit
    ("01", "NIP TRANSFER FROM ACME LTD SALARY NOVEMBER 2026", "", 450000.00),
    ("02", "POS PURCHASE SHOPRITE LEKKI LAGOS TERMINAL 20391102 REF 000013260", 18450.50, ""),
    ("03", "BOLT.EU TRIP LAGOS", 3200.00, ""),
    ("03", "BOLT.EU TRIP LAGOS", 3200.00, ""),
    ("05", "ELECTRONIC MONEY TRANSFER LEVY", 50.00, ""),
    ("08", "TRANSFER TO MAMA NKECHI FOOD STUFF FOR THE HOUSE AND CHILDREN SCHOOL SNACKS", 25000.00, ""),
    ("12", "EKEDC PREPAID METER TOKEN 4471", 15000.00, ""),
    ("20", "REVERSAL EKEDC PREPAID METER", "", 15000.00),
    ("28", "MTN DATA 40GB MONTHLY", 9000.00, ""),
]


def with_balance(opening: float = 12500.25) -> list[tuple[str, str, str, str, str]]:
    out, balance = [], opening
    for day, text, debit, credit in ROWS:
        balance += (credit or 0) - (debit or 0)
        out.append((day, text, f"{debit:,.2f}" if debit else "", f"{credit:,.2f}" if credit else "", f"{balance:,.2f}"))
    return out


def ruled(repeat: int = 1, password: str = "") -> bytes:
    """A drawn grid, narration wrapped inside its cell, headings on every page (wallet style)."""
    style = getSampleStyleSheet()["BodyText"]
    style.fontSize, style.leading = 7, 8
    body = [[Paragraph(h, style) for h in ("Trans. Time", "Value Date", "Description", "Debit(₦)".replace("₦", "NGN"),
                                           "Credit(NGN)", "Balance After(NGN)", "Channel")]]
    for _ in range(repeat):
        for day, text, debit, credit, bal in with_balance():
            body.append([f"{day} Nov 2026 18:10:33", f"{day} Nov 2026", Paragraph(text, style), debit or "--",
                         credit or "--", bal, "App"])
    buf = io.BytesIO()
    lock = StandardEncryption(password, canPrint=1) if password else None
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=24, rightMargin=24, encrypt=lock)
    table = Table(body, colWidths=[88, 60, 150, 62, 62, 70, 40], repeatRows=1)
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 7),
                               ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    doc.build([Paragraph("OPay Digital Services Limited", style), Paragraph("Wallet Account Statement", style),
               Spacer(1, 10), table])
    return buf.getvalue()


def _wrap(text: str, width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        if len(line) + len(word) + 1 > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    return lines + [line]


def spaced(repeat: int = 1, centred: bool = False, wrapped_heading: bool = False) -> bytes:
    """No lines at all: columns made with space, amounts lined up on the right, headings on page one only."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=landscape(A4))
    top = 560
    c.setFont("Helvetica", 9)
    c.drawString(40, top, "GUARANTY TRUST BANK LIMITED")
    c.drawString(40, top - 12, "CUSTOMER STATEMENT   01-Nov-2026 to 30-Nov-2026")
    c.drawString(40, top - 24, "Opening Balance 12,500.25   Total Debit 73,900.50   Total Credit 465,000.00")
    y = top - 52
    c.setFont("Helvetica-Bold", 8)
    if wrapped_heading:
        for x, a, b in ((40, "Trans.", "Date"), (110, "Value", "Date"), (190, "Reference", "")):
            c.drawString(x, y, a)
            c.drawString(x, y - 9, b)
        for x, a, b in ((400, "Debit", "Amount"), (480, "Credit", "Amount"), (580, "Closing", "Balance")):
            c.drawRightString(x, y, a)
            c.drawRightString(x, y - 9, b)
        c.drawString(620, y, "Remarks")
        y -= 9
    else:
        for x, h in ((40, "Trans. Date"), (110, "Value Date"), (190, "Reference"), (620, "Remarks")):
            c.drawString(x, y, h)
        for x, h in ((400, "Debits"), (480, "Credits"), (580, "Balance")):
            c.drawRightString(x, y, h)
    y -= 18
    c.setFont("Helvetica", 8)
    for _ in range(repeat):
        for n, (day, text, debit, credit, bal) in enumerate(with_balance()):
            lines = _wrap(text, 34)
            if y - 9 * len(lines) < 60:
                c.setFont("Helvetica", 7)
                c.drawString(380, 25, "Page 1 of 9   This is a computer generated statement.")
                c.showPage()
                c.setFont("Helvetica", 8)
                y = top
            at = y - 9 * ((len(lines) - 1) / 2 if centred else 0)
            c.drawString(40, at, f"{day}-Nov-2026")
            c.drawString(110, at, f"{day}-Nov-2026")
            c.drawString(190, at, f"{4470 + n:08d}")
            for x, v in ((400, debit), (480, credit), (580, bal)):
                c.drawRightString(x, at, v)
            for i, line in enumerate(lines):
                c.drawString(620, y - 9 * i, line)
            y -= 9 * len(lines) + 8
    c.drawRightString(400, y - 6, "73,900.50")
    c.drawRightString(480, y - 6, "465,000.00")
    c.save()
    return buf.getvalue()


def scan() -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.rect(50, 50, 400, 600, fill=1)
    c.save()
    return buf.getvalue()


def letter() -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.drawString(60, 700, "Dear customer, your account opening is complete.")
    c.save()
    return buf.getvalue()


def excel() -> bytes:
    import datetime as dt

    import openpyxl

    book = openpyxl.Workbook()
    book.active.title = "Summary"
    book.active.append(["Kuda Microfinance Bank", "Statement"])
    sheet = book.create_sheet("Transactions")
    sheet.append(["Kuda Microfinance Bank"])
    sheet.append([])
    sheet.append(["Date/Time", "Money In", "Money Out", "Category", "Description", "Balance"])
    balance = 12500.25
    for day, text, debit, credit in ROWS:
        balance = round(balance + (credit or 0) - (debit or 0), 2)
        sheet.append([dt.datetime(2026, 11, int(day), 9, 30), credit or None, debit or None, "x", text, balance])
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue()


def web_page_xls() -> bytes:
    cells = "".join(
        f"<tr><td>{d}-Nov-2026</td><td>{t.replace('&', '&amp;')}</td><td>{o}</td><td>{i}</td><td>{b}</td></tr>"
        for d, t, o, i, b in with_balance()
    )
    return (
        "<html><body><p>Zenith Bank Plc</p><table><tr><th>DATE POSTED</th><th>DESCRIPTION</th><th>DEBIT</th>"
        f"<th>CREDIT</th><th>BALANCE</th></tr>{cells}</table></body></html>"
    ).encode()
