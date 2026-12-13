"""estimate.xlsx (openpyxl) and estimate.pdf (ReportLab, A4). Money rounded to cents only here (display)."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from .common import money

L = {
    "en": {"title": "Cost estimate", "project": "Project", "client": "Client", "address": "Address", "ref": "Reference",
           "date": "Date", "rev": "Revision", "valid": "Valid until", "prepared": "Prepared by", "desc": "Description",
           "qty": "Qty", "unit": "Unit", "rate": "Unit rate", "amount": "Amount", "room": "Room", "project_items": "Project items",
           "subtotal": "Subtotal", "direct": "Direct cost", "cont": "Contingency", "oh": "Overhead (AK)",
           "profit": "Profit & risk (W&R)", "excl": "Total excl. BTW", "btw": "BTW", "incl": "Total incl. BTW",
           "bycat": "Subtotals by category", "cat": "Category", "notes": "Notes", "excl_list": "Exclusions",
           "page": "page", "summary": "Summary", "waste": "waste",
           "disc": ("This estimate is valid until {valid}. Quantities are calculated from drawing {src} "
                    "(sha256 {sha}) and must be checked on site; {namb} drawing ambiguities are listed in the "
                    "assumptions. Prices from price book '{pb}'. All amounts in EUR; unit rates exclude BTW. "
                    "This is an estimate, not a fixed-price contract.")},
    "nl": {"title": "Kostenraming", "project": "Project", "client": "Opdrachtgever", "address": "Adres", "ref": "Kenmerk",
           "date": "Datum", "rev": "Revisie", "valid": "Geldig tot", "prepared": "Opgesteld door", "desc": "Omschrijving",
           "qty": "Hoev.", "unit": "Eenh.", "rate": "Eenheidsprijs", "amount": "Bedrag", "room": "Ruimte",
           "project_items": "Projectposten", "subtotal": "Subtotaal", "direct": "Directe kosten", "cont": "Onvoorzien",
           "oh": "Algemene kosten (AK)", "profit": "Winst & risico (W&R)", "excl": "Totaal excl. BTW", "btw": "BTW",
           "incl": "Totaal incl. BTW", "bycat": "Subtotalen per categorie", "cat": "Categorie", "notes": "Opmerkingen",
           "excl_list": "Uitsluitingen", "page": "pagina", "summary": "Samenvatting", "waste": "snijverlies",
           "disc": ("Deze raming is geldig tot {valid}. Hoeveelheden zijn berekend uit tekening {src} "
                    "(sha256 {sha}) en moeten op locatie worden gecontroleerd; {namb} onduidelijkheden in de tekening "
                    "staan bij de aannames. Prijzen uit prijsboek '{pb}'. Bedragen in EUR; eenheidsprijzen excl. BTW. "
                    "Dit is een raming, geen aanneemsom.")},
}
UNIT_LABEL = {"m2": "m²", "m3": "m³"}


def nl_num(v: Decimal, nd: int = 2) -> str:
    q = Decimal(1).scaleb(-nd)
    s = f"{abs(v.quantize(q, rounding=ROUND_HALF_UP)):,.{nd}f}"  # 1,234.56
    s = s.replace(",", "\u2009").replace(".", ",").replace("\u2009", ".")
    return ("-" if v < 0 and v.quantize(q, rounding=ROUND_HALF_UP) != 0 else "") + s


def eur(v: Decimal) -> str:
    return "\u20ac " + nl_num(v, 2)


def pct_s(v: Decimal) -> str:
    return nl_num(v, 2).rstrip("0").rstrip(",") + "%"


# ------------------------------------------------------------------ XLSX
def write_xlsx(est: dict, qto: dict, path):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    E = '"€" #,##0.00'
    bold = Font(bold=True)
    head = PatternFill("solid", fgColor="DDE3EA")
    wb = Workbook()

    def sheet(title, header, rows, money_cols=(), num_cols=(), widths=None):
        ws = wb.create_sheet(title)
        ws.append(header)
        for c in ws[1]:
            c.font, c.fill = bold, head
        for r in rows:
            ws.append([float(x) if isinstance(x, Decimal) else x for x in r])
        for row in ws.iter_rows(min_row=2):
            for c in row:
                if c.column in money_cols:
                    c.number_format = E
                elif c.column in num_cols:
                    c.number_format = "#,##0.0000"
        for i, h in enumerate(header, start=1):
            ws.column_dimensions[get_column_letter(i)].width = (widths or {}).get(i, max(12, min(60, len(str(h)) + 4)))
        ws.freeze_panes = "A2"
        return ws
    p, t = est["project"], est["totals_exact"]
    ws = wb.active
    ws.title = "Summary"
    rows = [("Project", p["name"]), ("Client", p.get("client", "")), ("Reference", p.get("reference", "")),
            ("Date", est["date"]), ("Revision", str(p["revision"])), ("Valid until", p.get("valid_until") or "(not set)"),
            ("Currency", est["currency"]), ("Price book", est["pricebook"]["path"]),
            ("Price book status", est["pricebook"]["meta"].get("status", "")),
            ("Quantities source", est["qto_source"]["path"]), ("", "")]
    for r in rows:
        ws.append(list(r))
    ws.append(["Totals (exact Decimal, cell shows cents)", "Amount"])
    for c in ws[ws.max_row]:
        c.font, c.fill = bold, head
    mp = est["markups_pct"]
    for k, lab in (("material", "Material (incl. waste)"), ("labour", "Labour"), ("equipment", "Equipment"),
                   ("direct", "Direct cost"), ("contingency", f"Contingency {mp['contingency_pct']}%"),
                   ("overhead", f"Overhead (AK) {mp['overhead_pct']}%"), ("profit", f"Profit (W&R) {mp['profit_pct']}%"),
                   ("total_excl_btw", "Total excl. BTW"), ("btw", f"BTW {mp['btw_pct']}%"), ("total_incl_btw", "Total incl. BTW")):
        ws.append([lab, float(money(Decimal(t[k])))])
        ws.cell(ws.max_row, 2).number_format = E
        if k in ("direct", "total_excl_btw", "total_incl_btw"):
            ws.cell(ws.max_row, 1).font = bold
            ws.cell(ws.max_row, 2).font = bold
    ws.append([])
    ws.append(["Category", "Subtotal"])
    for c in ws[ws.max_row]:
        c.font, c.fill = bold, head
    for k, g in est["by_category"].items():
        ws.append([k, float(money(Decimal(g["total"])))])
        ws.cell(ws.max_row, 2).number_format = E
    ws.column_dimensions["A"].width = 42
    ws.column_dimensions["B"].width = 60
    for row in ws.iter_rows():
        for c in row:
            c.alignment = Alignment(vertical="top", wrap_text=False)
    hdr = ["room", "surface", "code", "description", "category", "nen2699", "quantity", "unit", "waste_pct",
           "material_rate", "labour_rate", "equipment_rate", "unit_rate", "material", "labour", "equipment", "total",
           "quantity_name", "quantity_formula", "sources"]
    lr = [[ln["room"] or "(project)", ln["surface"], ln["code"], ln["description"], ln["category"], ln["nen2699"],
           Decimal(ln["quantity"]), ln["unit"], Decimal(ln["waste_pct"]), Decimal(ln["material_rate"]),
           Decimal(ln["labour_rate"]), Decimal(ln["equipment_rate"]), Decimal(ln["unit_rate"]),
           Decimal(ln["material"]), Decimal(ln["labour"]), Decimal(ln["equipment"]), Decimal(ln["total"]),
           ln["quantity_name"], (ln["trace"].get("formula") or ln["trace"].get("note") or ""),
           " ".join(ln["trace"].get("sources", []))] for ln in est["lines"]]
    sheet("By room", hdr, sorted(lr, key=lambda r: (r[0], r[2])), money_cols=range(10, 18), num_cols=(7,),
          widths={4: 36, 19: 50, 20: 50})
    bi = [[k, next(ln["description"] for ln in est["lines"] if ln["code"] == k),
           next(ln["unit"] for ln in est["lines"] if ln["code"] == k),
           sum((Decimal(ln["quantity"]) for ln in est["lines"] if ln["code"] == k), Decimal(0)),
           Decimal(g["material"]), Decimal(g["labour"]), Decimal(g["equipment"]), Decimal(g["total"])]
          for k, g in est["by_item"].items()]
    sheet("By item", ["code", "description", "unit", "quantity", "material", "labour", "equipment", "total"], bi,
          money_cols=range(5, 9), num_cols=(4,), widths={2: 40})
    qr = []
    for r in qto["rooms"]:
        for n, rec in r["quantities"].items():
            qr.append([r["id"], r["name"], r["level"], r["height"], n, rec["value"], rec["unit"], rec["formula"],
                       " ".join(rec["sources"])])
    sheet("Quantities", ["room", "name", "level", "height_m", "quantity", "value", "unit", "formula", "sources"], qr,
          num_cols=(6,), widths={8: 60, 9: 60})
    ar = [["markup order", f] for f in est["markup_formula"]]
    ar += [["line formula", "qty x (1 + waste_pct/100) x material_rate + qty x labour_rate + qty x equipment_rate"],
           ["rounding", "all maths in exact Decimal; amounts rounded to cents (half-up) only for display. "
                        "Displayed line amounts may differ by 1 cent from displayed totals."]]
    ar += [["takeoff assumption", a] for a in qto.get("assumptions", [])]
    ar += [["drawing ambiguity", a] for a in qto.get("ambiguities", [])]
    ar += [["project note", n] for n in p.get("notes", [])]
    ar += [["exclusion", n] for n in p.get("exclusions", [])]
    sheet("Assumptions", ["type", "text"], ar, widths={1: 20, 2: 140})
    wb.save(path)


# ------------------------------------------------------------------ PDF
def write_pdf(est: dict, qto: dict, path):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    p = est["project"]
    lang = p.get("language", "nl")
    T = L[lang]
    ss = getSampleStyleSheet()
    N = ParagraphStyle("n", parent=ss["Normal"], fontName="Helvetica", fontSize=8.5, leading=10.5)
    NR = ParagraphStyle("nr", parent=N, alignment=TA_RIGHT)
    B = ParagraphStyle("b", parent=N, fontName="Helvetica-Bold")
    H1 = ParagraphStyle("h1", parent=ss["Title"], fontName="Helvetica-Bold", fontSize=17, alignment=0, spaceAfter=4)
    H2 = ParagraphStyle("h2", parent=ss["Heading2"], fontName="Helvetica-Bold", fontSize=11, spaceBefore=8, spaceAfter=3)
    SM = ParagraphStyle("sm", parent=N, fontSize=7.2, leading=9, textColor=colors.HexColor("#444444"))
    BAN = ParagraphStyle("ban", parent=B, fontSize=10, textColor=colors.white, backColor=colors.HexColor("#B00020"),
                         borderPadding=4, spaceAfter=8)

    def esc(s):
        return (str(s or "")).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    story = []
    status = est["pricebook"]["meta"].get("status")
    if status:
        story.append(Paragraph(esc(status), BAN))
    story.append(Paragraph(esc(p.get("company") or "") + (" &mdash; " if p.get("company") else "") + T["title"], H1))
    meta = [[T["project"], esc(p["name"]), T["date"], est["date"]],
            [T["client"], esc(p.get("client", "")), T["rev"], esc(p["revision"])],
            [T["address"], esc(p.get("address", "")), T["valid"], esc(p.get("valid_until") or "-")],
            [T["ref"], esc(p.get("reference", "")), T["prepared"], esc(p.get("prepared_by", ""))]]
    mt = Table([[Paragraph(c, B if i % 2 == 0 else N) for i, c in enumerate(r)] for r in meta],
               colWidths=[30 * mm, 70 * mm, 28 * mm, 46 * mm])
    mt.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
                            ("TOPPADDING", (0, 0), (-1, -1), 1.5)]))
    story += [mt, Spacer(1, 4 * mm)]
    cw = [76 * mm, 20 * mm, 14 * mm, 30 * mm, 34 * mm]
    rooms_name = {r["id"]: r["name"] for r in qto["rooms"]}
    groups = {}
    for ln in est["lines"]:
        groups.setdefault(ln["room"], []).append(ln)
    order = [r["id"] for r in qto["rooms"] if r["id"] in groups] + ([None] if None in groups else [])
    for rid in order:
        lns = groups[rid]
        title = T["project_items"] if rid is None else f"{T['room']}: {esc(rid)} &mdash; {esc(rooms_name.get(rid, ''))}"
        BRh = ParagraphStyle("brh", parent=B, alignment=TA_RIGHT)
        data = [[Paragraph(T["desc"], B), Paragraph(T["qty"], BRh), Paragraph(T["unit"], B), Paragraph(T["rate"], BRh),
                 Paragraph(T["amount"], BRh)]]
        sub = Decimal(0)
        for ln in lns:
            sub += Decimal(ln["total"])
            d = f"{esc(ln['description'])} <font size=6.5 color='#666666'>[{esc(ln['code'])}" + \
                (f" &middot; {esc(ln['quantity_name'])}" if ln["quantity_name"] else "") + \
                (f" &middot; NEN 2699 {esc(ln['nen2699'])}" if ln.get("nen2699") else "") + \
                (f" &middot; +{pct_s(Decimal(ln['waste_pct']))} {T['waste']}" if Decimal(ln["waste_pct"]) else "") + "]</font>"
            data.append([Paragraph(d, N), Paragraph(nl_num(Decimal(ln["quantity"]), 2), NR),
                         Paragraph(UNIT_LABEL.get(ln["unit"], ln["unit"]), N), Paragraph(eur(Decimal(ln["unit_rate"])), NR),
                         Paragraph(eur(Decimal(ln["total"])), NR)])
        data.append([Paragraph(T["subtotal"], B), "", "", "", Paragraph(eur(sub), ParagraphStyle("x", parent=NR, fontName="Helvetica-Bold"))])
        tb = Table(data, colWidths=cw, repeatRows=1)
        tb.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DDE3EA")),
                                ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.HexColor("#8899AA")),
                                ("LINEABOVE", (0, -1), (-1, -1), 0.5, colors.HexColor("#8899AA")),
                                ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 1.5),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]))
        story += [Paragraph(title, H2), tb]
    t = est["totals_exact"]
    mp = est["markups_pct"]
    story.append(Paragraph(T["bycat"], H2))
    cd = [[Paragraph(T["cat"], B), Paragraph(T["amount"], ParagraphStyle("brc", parent=B, alignment=TA_RIGHT))]] + \
         [[Paragraph(esc(k), N), Paragraph(eur(Decimal(g["total"])), NR)] for k, g in est["by_category"].items()]
    ct = Table(cd, colWidths=[140 * mm, 34 * mm])
    ct.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DDE3EA")),
                            ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]))
    story.append(ct)
    rows = [(T["direct"], t["direct"], True), (f"{T['cont']} {pct_s(Decimal(mp['contingency_pct']))}", t["contingency"], False),
            (f"{T['oh']} {pct_s(Decimal(mp['overhead_pct']))}", t["overhead"], False),
            (f"{T['profit']} {pct_s(Decimal(mp['profit_pct']))}", t["profit"], False),
            (T["excl"], t["total_excl_btw"], True), (f"{T['btw']} {pct_s(Decimal(mp['btw_pct']))}", t["btw"], False),
            (T["incl"], t["total_incl_btw"], True)]
    BR = ParagraphStyle("br", parent=NR, fontName="Helvetica-Bold", fontSize=9.5)
    td = [[Paragraph(lab, B if b else N), Paragraph(eur(Decimal(v)), BR if b else NR)] for lab, v, b in rows]
    tt = Table(td, colWidths=[140 * mm, 34 * mm])
    tt.setStyle(TableStyle([("LINEABOVE", (0, 0), (-1, 0), 0.6, colors.black),
                            ("LINEABOVE", (0, 4), (-1, 4), 0.6, colors.black),
                            ("LINEABOVE", (0, 6), (-1, 6), 1.0, colors.black),
                            ("BACKGROUND", (0, 6), (-1, 6), colors.HexColor("#EEF1F4")),
                            ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    story += [KeepTogether([Paragraph(T["summary"], H2), tt]), Spacer(1, 5 * mm)]
    if p.get("notes"):
        story.append(KeepTogether([Paragraph(T["notes"], H2)] + [Paragraph("&bull; " + esc(n), N) for n in p["notes"]]))
    if p.get("exclusions"):
        story.append(KeepTogether([Paragraph(T["excl_list"], H2)] +
                                  [Paragraph("&bull; " + esc(n), N) for n in p["exclusions"]]))
    story.append(Spacer(1, 3 * mm))
    src = est["qto_source"].get("drawing") or est["qto_source"]
    story.append(Paragraph(T["disc"].format(valid=esc(p.get("valid_until") or "-"), src=esc(src["path"].split("/")[-1]),
                                            sha=src["sha256"][:12], namb=len(qto.get("ambiguities", [])),
                                            pb=esc(est["pricebook"]["meta"].get("title") or est["pricebook"]["path"].split("/")[-1])), SM))

    def foot(c, d):
        c.saveState()
        c.setFont("Helvetica", 7)
        c.setFillColor(colors.HexColor("#666666"))
        c.drawString(18 * mm, 10 * mm, f"{p['name']} · {T['rev']} {p['revision']} · {est['date']}")
        c.drawRightString(A4[0] - 18 * mm, 10 * mm, f"{T['page']} {d.page}")
        if status:
            c.setFillColor(colors.HexColor("#B00020"))
            c.drawCentredString(A4[0] / 2, A4[1] - 9 * mm, status[:110])
        c.restoreState()
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=15 * mm,
                            bottomMargin=16 * mm, title=f"{T['title']} {p['name']} rev {p['revision']}",
                            author=p.get("prepared_by", ""), subject="Kira3D cost-estimate")
    doc.build(story, onFirstPage=foot, onLaterPages=foot)
