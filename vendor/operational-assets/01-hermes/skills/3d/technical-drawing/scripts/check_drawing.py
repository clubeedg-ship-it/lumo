#!/usr/bin/env python3
"""check_drawing.py - automated pre-send checklist for a technical-drawing PDF.

    python3 check_drawing.py DRAWING.pdf [--owner "Company"] [--json] [--markdown OUT.md]

Reads the PDF (pymupdf) and checks the machine-verifiable items of the SKILL.md checklist against
ISO 5457 / 7200 / 128-2 / 128-3 / 5455 / 3098 / 2768-1. Status per item: PASS, FAIL (fix before
sending), WARN (minor / judgement / cannot be fully verified), N/A. Exit code 1 if any FAIL.
Items that need a human eye are listed under MANUAL at the end; answer them yourself.
"""
import argparse, json, math, re, sys
import pymupdf

MM = 25.4 / 72.0
SHEETS = {"A0": (1189, 841), "A1": (841, 594), "A2": (594, 420), "A3": (420, 297), "A4": (297, 210)}
ISO_WIDTHS = [0.13, 0.18, 0.25, 0.35, 0.5, 0.7, 1.0, 1.4, 2.0]
ISO_SCALES = {"50:1", "20:1", "10:1", "5:1", "2:1", "1:1", "1:2", "1:5", "1:10", "1:20", "1:50", "1:100",
              "1:200", "1:500", "1:1000", "1:2000", "1:5000", "1:10000"}
ISO_DASH = {2: [12, 3], 4: [24, 3, 0.5, 3], 6: [24, 3, 0.5, 3, 0.5, 3]}   # ISO 128-2 in units of line width d
FIELD_RX = {   # ISO 7200 fields (NL/EN label patterns)
    "identification number": r"tekeningnummer|drawing n|document n|doc\.? ?no|tekening ?nr",
    "revision index": r"revisie|revision|\brev\b",
    "date of issue": r"\bdatum\b|\bdate\b",
    "sheet number": r"\bblad\b|\bsheet\b",
    "creator": r"getekend|gemaakt|ontworpen|drawn|created|creator|opgesteld",
    "approval person": r"goedgekeurd|akkoord|approved|approval",
    "document type": r"documenttype|document type|tekeningtype|type tekening",
    "scale": r"\bschaal\b|\bscale\b",
}
R = []     # results


def add(item, status, detail, severity="major"):
    R.append(dict(item=item, status=status, detail=detail, severity=severity))


def mm(v): return v * MM


def page_segments(page):
    segs = []   # (x1,y1,x2,y2,width_mm,dash_list, kind) in mm
    for d in page.get_drawings():
        w = d.get("width")
        w = mm(w) if w is not None else None
        ds = d.get("dashes") or ""
        nums = [float(x) for x in re.findall(r"[\d.]+", ds.split("]")[0])] if ds and "[" in ds else []
        stroked = d.get("type") in ("s", "fs", "sf") or d.get("color") is not None
        for it in d["items"]:
            if it[0] == "l":
                segs.append((mm(it[1].x), mm(it[1].y), mm(it[2].x), mm(it[2].y), w, [mm(n) for n in nums], stroked))
            elif it[0] == "re":
                r = it[1]
                for a, b, c, e in ((r.x0, r.y0, r.x1, r.y0), (r.x1, r.y0, r.x1, r.y1), (r.x1, r.y1, r.x0, r.y1), (r.x0, r.y1, r.x0, r.y0)):
                    segs.append((mm(a), mm(b), mm(c), mm(e), w, [mm(n) for n in nums], stroked))
            elif it[0] == "qu":
                q = it[1]
                pts = [q.ul, q.ur, q.lr, q.ll]
                for i in range(4):
                    p, r2 = pts[i], pts[(i + 1) % 4]
                    segs.append((mm(p.x), mm(p.y), mm(r2.x), mm(r2.y), w, [mm(n) for n in nums], stroked))
    return segs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--owner", default="")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--markdown")
    a = ap.parse_args()
    doc = pymupdf.open(a.pdf)
    page = doc[0]
    W, H = mm(page.rect.width), mm(page.rect.height)
    drawings = page.get_drawings()
    segs = page_segments(page)

    # ---- 1 sheet size (ISO 5457 / ISO 216)
    name = next((k for k, (w, h) in SHEETS.items() if abs(W - w) < 1.5 and abs(H - h) < 1.5), None)
    add("Sheet is ISO A-series, landscape (ISO 5457 3.1)", "PASS" if name else "FAIL", f"{W:.1f} x {H:.1f} mm -> {name or 'not an A size'}")
    add("Single page (one sheet per PDF unless multi-sheet intended)", "PASS" if len(doc) == 1 else "WARN", f"{len(doc)} page(s)", "minor")

    # ---- 2 frame: 0.7 mm, 20 mm left, 10 mm others
    cands = [d for d in drawings if d.get("width") and 0.55 < mm(d["width"]) < 0.85 and d["rect"].width > page.rect.width * 0.8 and d["rect"].height > page.rect.height * 0.8]
    if cands:
        d = max(cands, key=lambda d: d["rect"].width * d["rect"].height)
        r = d["rect"]
        L_, T_, R_, B_ = mm(r.x0), mm(r.y0), W - mm(r.x1), H - mm(r.y1)
        ok_w = abs(mm(d["width"]) - 0.7) < 0.06
        ok = abs(L_ - 20) < 0.7 and all(abs(v - 10) < 0.7 for v in (T_, R_, B_))
        add("Frame: continuous 0.7 mm line (ISO 5457 4.2)", "PASS" if ok_w else "FAIL", f"width {mm(d['width']):.2f} mm")
        add("Borders: 20 mm left (filing margin) incl. frame, 10 mm other sides (ISO 5457 4.2)", "PASS" if ok else "FAIL",
            f"left {L_:.1f}, top {T_:.1f}, right {R_:.1f}, bottom {B_:.1f} mm")
        fx0, fy0, fx1, fy1 = mm(r.x0), mm(r.y0), mm(r.x1), mm(r.y1)
    else:
        add("Frame: continuous 0.7 mm line (ISO 5457 4.2)", "FAIL", "no 0.7 mm frame rectangle found")
        add("Borders: 20 mm left, 10 mm other sides (ISO 5457 4.2)", "FAIL", "no frame")
        fx0, fy0, fx1, fy1 = 20, 10, W - 10, H - 10

    # ---- 3 centring marks at the axes
    def has(vertical, top):
        for x1, y1, x2, y2, w, _, _ in segs:
            if w is None or w < 0.5:
                continue
            if vertical and abs(x1 - W / 2) < 1 and abs(x2 - W / 2) < 1 and abs(y1 - y2) > 3:
                lo, hi = min(y1, y2), max(y1, y2)
                if (top and lo < fy0 - 1) or (not top and hi > fy1 + 1):
                    return True
            if not vertical and abs(y1 - H / 2) < 1 and abs(y2 - H / 2) < 1 and abs(x1 - x2) > 3:
                lo, hi = min(x1, x2), max(x1, x2)
                if (top and lo < fx0 - 1) or (not top and hi > fx1 + 1):
                    return True
        return False
    marks = dict(top=has(True, True), bottom=has(True, False), left=has(False, True), right=has(False, False))
    quote = not any(marks.values())      # clean quotation sheet (tdraw sheet.style "quote"): no centring marks / grid on purpose
    if quote:
        add("Four centring marks at the sheet axes (ISO 5457 4.3)", "N/A", "clean quote style: left out on purpose")
    else:
        add("Four centring marks at the sheet axes (ISO 5457 4.3)", "PASS" if all(marks.values()) else "FAIL", str(marks))

    # ---- 4 grid reference
    words = page.get_text("words")      # x0,y0,x1,y1,word,block,line,wordno
    top_nums = [w for w in words if mm(w[3]) < 9.5 and w[4].isdigit()]
    left_letters = [w for w in words if mm(w[2]) < 9.5 and re.fullmatch(r"[A-Z]", w[4])]
    if quote:
        add("Grid reference (letters/numerals in border, no I/O) (ISO 5457 4.4)", "N/A", "clean quote style: left out on purpose")
    else:
        add("Grid reference (letters/numerals in border, no I/O) (ISO 5457 4.4)", "PASS" if len(top_nums) >= 4 and len(left_letters) >= 3 else "FAIL",
            f"{len(top_nums)} column labels, {len(left_letters)} row labels", "minor")

    # ---- 5 line widths
    ws = {}
    for x1, y1, x2, y2, w, dsh, stroked in segs:
        if w:
            ws[round(w, 2)] = ws.get(round(w, 2), 0) + 1
    bad = [w for w in ws if min(abs(w - s) for s in ISO_WIDTHS) > 0.02]
    add("All line widths from ISO 128-2 series 0.13/0.18/0.25/0.35/0.5/0.7/1/1.4/2", "PASS" if not bad else "FAIL",
        f"used {dict(sorted(ws.items()))}; off-series {bad}")
    thin = [w for w in ws if w < 0.24]
    add("Narrow lines >= 0.25 mm (reproduction/reduction safe, ISO 128-2 note)", "PASS" if not thin else "WARN",
        f"widths below 0.25 present: {thin}" if thin else "min width ok", "minor")

    # ---- 6 dash patterns
    probs, seen = [], 0
    for x1, y1, x2, y2, w, dsh, stroked in segs:
        if dsh and w:
            seen += 1
            pat = [d / w for d in dsh]
            ref = ISO_DASH.get(len(pat))
            if not ref:
                probs.append(f"{len(pat)}-element pattern"); continue
            for p, rf in zip(pat, ref):
                if (rf >= 1 and abs(p - rf) / rf > 0.3) or (rf < 1 and p > 1.2):
                    probs.append(f"w={w:.2f} pattern/d={[round(q, 1) for q in pat]} vs ISO {ref}"); break
    uniq = sorted(set(probs))
    add("Dashed / chain line proportions per ISO 128-2 (dash 12d gap 3d; chain 24d,3d,~0.5d,3d)", "N/A" if not seen else ("PASS" if not uniq else "WARN"),
        "no dashed lines" if not seen else ("ok" if not uniq else "; ".join(uniq[:4])), "minor")

    # ---- 7 text height (ISO 3098: >= 2.5 mm capitals; title-block labels 1.8 allowed)
    tb_x0, tb_y0 = W - 10 - 185, H - 10 - 62
    small_fail, small_warn, n = [], [], 0
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            for sp in ln["spans"]:
                if not sp["text"].strip():
                    continue
                n += 1
                cap = sp["size"] * MM * (0.729 if "Vera" in sp["font"] or "DejaVu" in sp["font"] else 0.718)
                x, y = mm(sp["bbox"][0]), mm(sp["bbox"][1])
                in_tb = x > tb_x0 and y > tb_y0
                if cap < 1.72:
                    small_fail.append((round(cap, 2), sp["text"][:25]))
                elif cap < 2.45 and not (in_tb and cap >= 1.72):
                    small_warn.append((round(cap, 2), sp["text"][:25]))
    if small_fail:
        st, dt = "FAIL", f"{len(small_fail)} spans < 1.8 mm cap height, e.g. {small_fail[:3]} (of {n})"
    elif small_warn:
        st, dt = "WARN", f"{len(small_warn)} spans 1.8-2.5 mm cap height outside title-block labels, e.g. {small_warn[:3]}"
    else:
        st, dt = "PASS", f"all {n} text spans >= 2.5 mm cap height (title-block labels >= 1.8)"
    add("Lettering height >= 2.5 mm (labels in title block >= 1.8) (ISO 3098-0/-2, ISO 128-2)", st, dt)

    # ---- text content
    full = page.get_text("text")
    tb_words = [w[4] for w in words if mm(w[0]) > tb_x0 - 5 and mm(w[1]) > tb_y0 - 30]
    tb_text = " ".join(tb_words)
    need = ("identification number", "revision index", "date of issue", "sheet number", "scale") if quote else tuple(FIELD_RX)
    miss = [k for k in need if not re.search(FIELD_RX[k], tb_text, re.I)]
    add("ISO 7200 core fields present in title block (" + ("quote style: id no., revision, date, sheet, scale" if quote else "id no., date, sheet, creator, approval, doc type, scale, revision") + ")",
        "PASS" if not miss else "FAIL", "all labels found" if not miss else f"missing labels: {miss}")
    owner_ok = bool(a.owner) and a.owner.lower() in tb_text.lower()
    add("Legal owner named in title block (ISO 7200, mandatory)", "PASS" if owner_ok else ("WARN" if not a.owner else "FAIL"),
        "owner text found" if owner_ok else ("pass --owner to verify" if not a.owner else f"'{a.owner}' not in title-block area"))
    core_text = " ".join(w[4] for w in words if mm(w[0]) > W - 10 - 182 and mm(w[1]) > H - 10 - 51)
    iso_d = re.search(r"\b\d{4}-\d{2}-\d{2}\b", core_text)
    other_d = re.search(r"\b\d{1,2}[-/.]\d{1,2}[-/.]\d{4}\b", core_text)
    add("Date of issue in ISO 8601 form YYYY-MM-DD (ISO 7200 5.1 / ISO 8601)", "PASS" if iso_d else ("WARN" if other_d else "FAIL"),
        iso_d.group(0) if iso_d else (f"found {other_d.group(0)} (non-ISO format)" if other_d else "no date found"), "minor")
    if quote:
        pass
    else: add("Revision table / change description present", "PASS" if re.search(r"wijziging|description|change|omschrijving", tb_text, re.I) else "WARN",
        "revision table found" if re.search(r"wijziging|description|change|omschrijving", tb_text, re.I) else "only a revision letter, no change log", "minor")
    ratios = set(re.findall(r"(?<![\d.,/])(\d{1,5})\s?:\s?(\d{1,5})(?![\d:])", full))
    norm = {f"{p}:{q}" for p, q in ratios}
    offs = sorted(norm - ISO_SCALES)
    add("Every scale ratio on the sheet is an ISO 5455 recommended scale", "PASS" if not offs else "WARN",
        f"ratios found {sorted(norm)}" + (f"; not recommended: {offs} (OK only if it is a reference to another drawing)" if offs else ""))
    add("Units statement (dimensions in mm)", "PASS" if re.search(r"maten in mm|dimensions? in mm|alle maten|all dimensions", full, re.I) else "FAIL", "regex: 'maten in mm' / 'dimensions in mm'")
    add("'Do not scale' statement", "PASS" if re.search(r"niet meten|do not scale|not to be scaled", full, re.I) else "WARN", "", "minor")
    add("General tolerances stated (ISO 2768-1 class) for all non-toleranced dimensions", "PASS" if re.search(r"ISO ?2768", full) else "FAIL",
        "ISO 2768 found" if re.search(r"ISO ?2768", full) else "no ISO 2768 reference; bent/cut lengths, radii and angles have no tolerance")
    if re.search(r"EN AW|aluminium|aluminum", full, re.I):
        add("Extruded aluminium: profile tolerance standard cited (EN 755-9)", "PASS" if re.search(r"EN ?755-?9", full) else "FAIL", "")
    add("Material specified", "PASS" if re.search(r"materia", full, re.I) else "FAIL", "")
    coat = re.search(r"coat|lak|verf|anodi|galvan", full, re.I)
    if coat:
        zones = [s for s in segs if s[4] and s[4] >= 0.45 and s[5]]
        add("Surface-treatment zone marked with chain thick line (ISO 128-2 type 04.2) + coating note",
            "PASS" if zones else "FAIL", f"{len(zones)} thick chain/dashed segments" if zones else "coating mentioned but no thick chain line in drawing")
        add("Coating spec: thickness (µm), colour/RAL, gloss, standard", "PASS" if re.search(r"µm|um\b|micron", full) and re.search(r"RAL", full) else "WARN", "", "minor")
    else:
        add("Surface-treatment zone marked", "N/A", "no coating text")

    # ---- hatching
    hatch = {}
    for x1, y1, x2, y2, w, dsh, stroked in segs:
        if w and w <= 0.26 and not dsh and math.hypot(x2 - x1, y2 - y1) > 1:
            ang = math.degrees(math.atan2(y2 - y1, x2 - x1)) % 180
            for tgt in (45, 135):
                if abs(ang - tgt) < 1.5:
                    th = math.radians(tgt)
                    c = x1 * math.sin(th) - y1 * math.cos(th)
                    hatch.setdefault(tgt, set()).add(round(c, 2))
    if sum(len(v) for v in hatch.values()) > 6:
        best = max(hatch.values(), key=len)
        offs_sorted = sorted(best)
        diffs = [round(b - a_, 2) for a_, b in zip(offs_sorted, offs_sorted[1:]) if b - a_ > 0.05]
        mode = max(set(diffs), key=diffs.count) if diffs else 0
        ang = [k for k, v in hatch.items() if v is best][0]
        add("Section hatching: narrow continuous 45 deg, spacing >= 0.7 mm (ISO 128-3 7.2)", "PASS" if mode >= 0.7 else "FAIL",
            f"angle {ang} deg, typical spacing {mode:.2f} mm, {len(best)} lines")
    else:
        add("Section hatching: narrow continuous 45 deg, spacing >= 0.7 mm (ISO 128-3 7.2)", "N/A", "no hatching found")

    # ---- word overlaps and frame crossing
    ws_ = [w for w in words if mm(w[3]) > 10 and mm(w[1]) < H - 10]
    overl = []
    for i in range(len(ws_)):
        for j in range(i + 1, len(ws_)):
            p, q = ws_[i], ws_[j]
            if (p[5], p[6]) == (q[5], q[6]):
                continue
            ix = min(p[2], q[2]) - max(p[0], q[0])
            iy = min(p[3], q[3]) - max(p[1], q[1])
            if ix > 0.3 and iy > 0.3:
                area = ix * iy
                if area > 0.2 * min((p[2] - p[0]) * (p[3] - p[1]), (q[2] - q[0]) * (q[3] - q[1])):
                    overl.append((p[4], q[4]))
    add("No overlapping text", "PASS" if not overl else "FAIL", "none" if not overl else f"{len(overl)} overlaps, e.g. {overl[:4]}")
    cross = [w[4] for w in words if (mm(w[0]) < fx0 - 0.2 < mm(w[2]) or mm(w[0]) < fx1 + 0.2 < mm(w[2]) or mm(w[1]) < fy0 - 0.2 < mm(w[3]) or mm(w[1]) < fy1 + 0.2 < mm(w[3]))]
    add("No text crossing the frame line", "PASS" if not cross else "FAIL", "none" if not cross else f"{cross[:5]}")

    # ---- PDF hygiene
    add("Vector content only (no embedded raster)", "PASS" if not page.get_images() else "WARN", f"{len(page.get_images())} images", "minor")
    fonts = doc.get_page_fonts(0)
    nonemb = [f[3] for f in fonts if f[1] in ("n/a", "")]
    add("Fonts embedded (supplier viewer cannot substitute)", "PASS" if not nonemb else "WARN", f"fonts {[f[3] for f in fonts]}" + (f"; not embedded: {nonemb}" if nonemb else ""), "minor")
    add("PDF title metadata set", "PASS" if (doc.metadata or {}).get("title") else "WARN", (doc.metadata or {}).get("title", ""), "minor")

    manual = [
        "Every feature needed to make/quote the part is dimensioned once; nothing is over-dimensioned; no dimension is repeated in a second view.",
        "Dimension lines: >= 10 mm from the outline for the first row, >= 7 mm between rows, never crossing each other; small spans use outside arrows; text readable from bottom/right.",
        "Extension lines: ~1 mm gap at the part, ~2 mm overshoot; arrowheads filled ~15 deg, length ~3 mm.",
        "Each view has its own scale designation (ISO 5455 'SCALE 1:20'); title-block scale lists all scales or says 'as indicated'.",
        "Coating / treatment zones: what is coated (and what is not) is unambiguous from the drawing + legend; open items (RAL) are marked 'TBD' and listed in the transmittal.",
        "Parts list totals recomputed by hand (qty x length) and match the summary; part marks on the parts list match the views.",
        "Wording is the supplier's language (NL for NL suppliers) and uses supplier terms (see SKILL.md term list).",
        "Status field is honest (quotation vs for manufacture) and approver is a named person/role.",
    ]
    if a.json:
        print(json.dumps(dict(file=a.pdf, results=R, manual=manual), indent=2, ensure_ascii=False))
    else:
        w = max(len(r["item"]) for r in R)
        for r in R:
            print(f"[{r['status']:4}] {r['item']}\n        {r['detail']}")
        cnt = {s: sum(1 for r in R if r["status"] == s) for s in ("PASS", "FAIL", "WARN", "N/A")}
        print(f"\nSUMMARY {a.pdf}: {cnt}")
        print("MANUAL (review by eye):")
        for m in manual:
            print("  [ ] " + m)
    if a.markdown:
        with open(a.markdown, "w", encoding="utf-8") as f:
            f.write(f"# Checklist: {a.pdf}\n\n| # | Status | Item | Detail |\n|---|---|---|---|\n")
            for i, r in enumerate(R, 1):
                f.write(f"| {i} | {r['status']} | {r['item']} | {r['detail'].replace('|', '/')} |\n")
    return 1 if any(r["status"] == "FAIL" for r in R) else 0


if __name__ == "__main__":
    sys.exit(main())
