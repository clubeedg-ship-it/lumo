#!/usr/bin/env python3
"""tdraw - spec-driven 2D technical drawing generator (vector PDF + PNG preview).

    python3 tdraw.py SPEC.json [-o OUTDIR] [--dpi 150] [--check]
    python3 tdraw.py --example      # print a minimal spec
    python3 tdraw.py --types        # list element types

Sheet conventions follow ISO 5457 (A0-A4 landscape, 20 mm filing border left / 10 mm elsewhere,
0.7 mm frame, centring marks, grid reference), ISO 7200 (title block fields), ISO 128-2 (line
widths + line types), ISO 129-1 (dimension look), ISO 5455 (scales), ISO 3098 (upright sans, cap
height >= 2.5 mm). Only needs reportlab + pymupdf (both already on the Hermes host).
Coordinates in the spec: sheet millimetres, origin top-left of the trimmed sheet, y down.
Elements with a "view" use model millimetres of that view (see views{}).
"""
import ast, json, math, os, string, sys
from reportlab.pdfgen import canvas
from reportlab.lib.units import mm
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
import reportlab

# ------------------------------------------------------------------ constants
SHEETS = {"A0": (1189, 841), "A1": (841, 594), "A2": (594, 420), "A3": (420, 297), "A4": (297, 210)}
ISO_SCALES = ["50:1", "20:1", "10:1", "5:1", "2:1", "1:1", "1:2", "1:5", "1:10", "1:20", "1:50", "1:100",
              "1:200", "1:500", "1:1000", "1:2000", "1:5000", "1:10000"]
ISO_WIDTHS = [0.13, 0.18, 0.25, 0.35, 0.5, 0.7, 1.0, 1.4, 2.0]
CAP = 0.729                       # Bitstream Vera cap height / em
FRAME_W = 0.7                     # ISO 5457 4.2
ARROW_L, ARROW_ANGLE = 3.0, 15.0  # filled arrowhead, 15 deg included angle (ISO 129-1)
EXT_GAP, EXT_OVER = 1.0, 2.0      # extension line: gap at object / overshoot past dim line
LABELS = {
    "nl": dict(owner="Eigenaar", doc_type="Documenttype", project="Project", doc_no="Tekeningnummer",
               rev="Revisie", scale="Schaal", size="Formaat", date="Datum", status="Status", sheet="Blad",
               creator="Getekend door", approver="Goedgekeurd door", tol="Algemene toleranties",
               proj="Projectie", rev_desc="Wijziging", rev_by="Door", pcs="st.", of="van",
               first_issue="Eerste uitgave", notes="OPMERKINGEN", schedule="STUKLIJST",
               cols=["Type", "Vorm", "Aantal", "R\n[mm]", "L\n[mm]", "Hoek\n[°]", "Omhullende\nL × B × H [mm]",
                     "Totaal\n[m]", "Opmerking"], bent="boog", straight="recht", total="Totaal",
               first="1e hoek", third="3e hoek"),
    "en": dict(owner="Owner", doc_type="Document type", project="Project", doc_no="Drawing no.",
               rev="Revision", scale="Scale", size="Size", date="Date", status="Status", sheet="Sheet",
               creator="Drawn by", approver="Approved by", tol="General tolerances",
               proj="Projection", rev_desc="Change", rev_by="By", pcs="pcs", of="of",
               first_issue="First issue", notes="NOTES", schedule="PARTS LIST",
               cols=["Mark", "Shape", "Qty", "R\n[mm]", "L\n[mm]", "Angle\n[°]", "Envelope\nL × W × H [mm]",
                     "Total\n[m]", "Remark"], bent="bent", straight="straight", total="Total",
               first="1st angle", third="3rd angle"),
}


def register_fonts():
    d = os.path.join(os.path.dirname(reportlab.__file__), "fonts")
    for name, f in (("V", "Vera.ttf"), ("V-B", "VeraBd.ttf"), ("V-I", "VeraIt.ttf")):
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, os.path.join(d, f)))


# ------------------------------------------------------------------ safe expressions / formatting
_FUNCS = dict(ceil=math.ceil, floor=math.floor, round=round, sqrt=math.sqrt, sin=math.sin, cos=math.cos,
              pi=math.pi, radians=math.radians, degrees=math.degrees, min=min, max=max, abs=abs)
_OPS = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b,
        ast.Div: lambda a, b: a / b, ast.Pow: lambda a, b: a ** b, ast.Mod: lambda a, b: a % b}


def safe_eval(expr, names):
    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.Name):
            if n.id in names:
                return names[n.id]
            if n.id in _FUNCS:
                return _FUNCS[n.id]
            raise ValueError(f"unknown name {n.id}")
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            return -ev(n.operand) if isinstance(n.op, ast.USub) else ev(n.operand)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS:
            return _FUNCS[n.func.id](*[ev(a) for a in n.args])
        raise ValueError(f"disallowed expression element {type(n).__name__}")
    return ev(ast.parse(expr, mode="eval"))


class NLFormatter(string.Formatter):
    """'{x:nl1}' -> comma decimal with 1 decimal; '{x:nl0}'; plain specs work as usual."""
    def format_field(self, value, spec):
        if spec.startswith("nl") and isinstance(value, (int, float)):
            d = int(spec[2:] or 0)
            return f"{value:.{d}f}".replace(".", ",")
        return super().format_field(value, spec)


FMT = NLFormatter()


def nl(v, d=None, lang="nl"):
    s = f"{v:.{d}f}" if d is not None else (f"{v:.2f}".rstrip("0").rstrip("."))
    return s.replace(".", ",") if lang == "nl" else s


def up_to(v, step):
    return int(math.ceil(v / step - 1e-9) * step)


def envelope(R, L, pw):
    """Bounding box of a flat-laid arc band (centre-line radius R, centre-line length L, band width pw)."""
    th = L / R
    a = th / 2
    Ro, Ri = R + pw / 2, R - pw / 2
    if th <= math.pi:
        return th, 2 * Ro * math.sin(a), Ro - Ri * math.cos(a)
    return th, 2 * Ro, Ro * (1 - math.cos(a))


# ------------------------------------------------------------------ profile generators (model mm, y up)
def prof_u(b, h, t, **_):
    return [(0, 0), (b, 0), (b, h), (b - t, h), (b - t, t), (t, t), (t, h), (0, h)]


def prof_l(b, h, t, **_):
    return [(0, 0), (b, 0), (b, t), (t, t), (t, h), (0, h)]


def prof_rect_tube(b, h, t, **_):   # outer contour only; inner as separate polygon "inner"
    return [(0, 0), (b, 0), (b, h), (0, h)]


def prof_flat(b, t, **_):
    return [(0, 0), (b, 0), (b, t), (0, t)]


PROFILES = {"u": prof_u, "l": prof_l, "rect_tube": prof_rect_tube, "flat": prof_flat}


# ------------------------------------------------------------------ the drawing engine
class Drawing:
    def __init__(self, spec, outdir):
        register_fonts()
        self.spec = spec
        self.lang = spec.get("lang", "nl")
        self.L = LABELS[self.lang]
        meta = spec.get("meta", {})
        self.meta = meta
        size = spec.get("sheet", {}).get("size", "A3")
        self.W, self.H = SHEETS[size]
        self.size = size
        self.sheet_style = spec.get("sheet", {}).get("style", "quote")   # "quote" (clean, default) | "iso" (full ISO 5457/7200 border)
        if self.sheet_style not in ("quote", "iso"):
            raise ValueError("sheet.style must be 'quote' or 'iso'")
        self.left = 20.0                         # ISO 5457 4.2: filing border incl. frame
        self.fx0, self.fy0, self.fx1, self.fy1 = self.left, 10.0, self.W - 10.0, self.H - 10.0
        g = spec.get("line_group", 0.5)          # wide line width; narrow = wide / 2 (ISO 128-2, 2:1)
        self.WIDE, self.NARROW = g, g / 2
        if g not in ISO_WIDTHS or g / 2 not in ISO_WIDTHS:
            self.warn(f"line_group {g}: wide/narrow not both in ISO 128-2 series")
        self.warnings = []
        base = spec.get("output", {}).get("basename") or meta.get("doc_no", "drawing")
        self.base = os.path.join(outdir, base)
        self.pdf_path, self.png_path = self.base + ".pdf", self.base + ".png"
        self.c = canvas.Canvas(self.pdf_path, pagesize=(self.W * mm, self.H * mm), initialFontName="V")
        self.c.setTitle(f"{meta.get('doc_no', '')} rev {meta.get('revision', '')} - {meta.get('title', '')}")
        self.c.setAuthor(meta.get("owner", ""))
        self.c.setSubject(meta.get("subtitle", ""))
        self.c.setKeywords(f"{meta.get('doc_no', '')}; ISO 5457; ISO 7200; ISO 128")
        self.views = spec.get("views", {})
        self.vars = self.build_vars()
        self.extents = {}                        # block name -> (x0, y0, x1, y1) for layout debugging

    # ---------------- helpers
    def warn(self, m):
        print("WARN:", m, file=sys.stderr)
        if hasattr(self, "warnings"):
            self.warnings.append(m)

    def X(self, x): return x * mm
    def Y(self, y): return (self.H - y) * mm

    def tr(self, el, x, y):
        """model->sheet transform for element with optional 'view'."""
        v = self.views.get(el.get("view")) if el.get("view") else None
        if not v:
            return x, y
        ox, oy = v["origin"]
        s = v.get("scale", 1.0)
        return ox + x * s, (oy - y * s) if v.get("ydir", "up") == "up" else (oy + y * s)

    def scale_of(self, el):
        v = self.views.get(el.get("view")) if el.get("view") else None
        return v.get("scale", 1.0) if v else 1.0

    def fmt(self, s):
        try:
            return FMT.vformat(str(s), (), self.vars)
        except (KeyError, IndexError, ValueError) as e:
            self.warn(f"text template error in {s!r}: {e}")
            return str(s)

    def build_vars(self):
        v = {}
        parts = self.spec.get("parts", {})
        pw = self.spec.get("profile_width", 30)
        bent, straight = parts.get("bent", []), parts.get("straight", [])
        m_b = sum(p["qty"] * p["L"] for p in bent) / 1000
        m_s = sum(p["qty"] * p["L"] for p in straight) / 1000
        v.update(n_bent=sum(p["qty"] for p in bent), n_straight=sum(p["qty"] for p in straight),
                 m_bent=m_b, m_straight=m_s, m_tot=m_b + m_s)
        v["n_tot"] = v["n_bent"] + v["n_straight"]
        rnd = self.spec.get("round_to", 10)
        for p in bent:
            th, w, h = envelope(p["R"], p["L"], pw)
            v[f"ang_{p['id']}"] = math.degrees(th)
            v[f"ew_{p['id']}"] = up_to(w, rnd)
            v[f"eh_{p['id']}"] = up_to(h, rnd)
        for k, e in self.spec.get("vars", {}).items():
            v[k] = safe_eval(e[1:], v) if isinstance(e, str) and e.startswith("=") else e
        return v

    # ---------------- line styles (ISO 128-2 types)
    def style(self, ltype, w=None):
        n, wd = self.NARROW, self.WIDE
        table = {   # name: (default width, dash pattern in units of own width or None)
            "continuous_narrow": (n, None),                         # 01.1
            "continuous_wide": (wd, None),                          # 01.2
            "continuous_xwide": (wd * 2, None),                     # 01.3
            "dashed_narrow": (n, [12, 3]),                          # 02.1
            "dashed_wide": (wd, [12, 3]),                           # 02.2
            "chain_narrow": (n, [24, 3, 0.5, 3]),                   # 04.1
            "chain_wide": (wd, [24, 3, 0.5, 3]),                    # 04.2
            "phantom_narrow": (n, [24, 3, 0.5, 3, 0.5, 3]),         # 05.1
            "frame": (FRAME_W, None),
        }
        if ltype not in table:
            raise ValueError(f"unknown line type {ltype}; use {sorted(table)}")
        dw, pat = table[ltype]
        w = w or dw
        return w, ([p * w for p in pat] if pat else None)

    def apply(self, ltype, w=None):
        w, pat = self.style(ltype, w)
        self.c.setLineWidth(w * mm)
        self.c.setDash([p * mm for p in pat]) if pat else self.c.setDash([])
        self.c.setLineCap(0)
        return w

    def line(self, x1, y1, x2, y2, ltype="continuous_narrow", w=None):
        self.apply(ltype, w)
        self.c.line(self.X(x1), self.Y(y1), self.X(x2), self.Y(y2))
        self.c.setDash([])

    def path(self, pts, close=False):
        p = self.c.beginPath()
        p.moveTo(self.X(pts[0][0]), self.Y(pts[0][1]))
        for x, y in pts[1:]:
            p.lineTo(self.X(x), self.Y(y))
        if close:
            p.close()
        return p

    def poly(self, pts, ltype="continuous_wide", close=True, fill=None, w=None):
        self.apply(ltype, w)
        if fill is not None:
            self.c.setFillGray(fill)
        self.c.drawPath(self.path(pts, close), stroke=1, fill=1 if fill is not None else 0)
        self.c.setFillGray(0)
        self.c.setDash([])

    def rect(self, x, y, w, h, ltype="continuous_narrow", wd=None, fill=None):
        self.poly([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], ltype, True, fill, wd)

    def text(self, x, y, s, h=2.5, bold=False, italic=False, align="l", rot=0, gray=0.0):
        """Baseline text. h = capital height in mm (ISO 3098 nominal size)."""
        font = "V-B" if bold else ("V-I" if italic else "V")
        size_pt = h / CAP * mm
        c = self.c
        c.saveState()
        c.setFont(font, size_pt)
        c.setFillGray(gray)
        c.translate(self.X(x), self.Y(y))
        if rot:
            c.rotate(rot)
        {"l": c.drawString, "c": c.drawCentredString, "r": c.drawRightString}[align](0, 0, s)
        c.restoreState()

    def tw(self, s, h=2.5, bold=False):
        return pdfmetrics.stringWidth(s, "V-B" if bold else "V", h / CAP * mm) / mm

    def wrap(self, s, h, width, bold=False):
        return simpleSplit(s, "V-B" if bold else "V", h / CAP * mm, width * mm)

    def arrow(self, tx, ty, dx, dy):
        n = math.hypot(dx, dy)
        dx, dy = dx / n, dy / n
        bx, by = tx - dx * ARROW_L, ty - dy * ARROW_L
        half = ARROW_L * math.tan(math.radians(ARROW_ANGLE / 2))
        px, py = -dy * half, dx * half
        self.c.setFillGray(0)
        self.c.drawPath(self.path([(tx, ty), (bx + px, by + py), (bx - px, by - py)], True), stroke=0, fill=1)

    # ---------------- sheet frame, centring marks, grid reference (ISO 5457)
    def draw_frame(self):
        W, H = self.W, self.H
        self.rect(self.fx0, self.fy0, self.fx1 - self.fx0, self.fy1 - self.fy0, "frame")
        if self.sheet_style == "quote":      # clean sheet: frame only, no centring marks / grid / size label
            return
        # centring marks: at the axes of symmetry, from the grid border (5 mm in) to 10 mm inside the frame
        cx, cy = W / 2, H / 2
        for (a, b, c_, d) in ((cx, 5, cx, self.fy0 + 10), (cx, H - 5, cx, self.fy1 - 10),
                              (5, cy, self.fx0 + 10, cy), (W - 5, cy, self.fx1 - 10, cy)):
            self.line(a, b, c_, d, "frame")
        self.extents["centring_mark_top"] = (cx - 0.5, self.fy0, cx + 0.5, self.fy0 + 10)
        self.extents["centring_mark_bottom"] = (cx - 0.5, self.fy1 - 10, cx + 0.5, self.fy1)
        self.extents["centring_mark_left"] = (self.fx0, cy - 0.5, self.fx0 + 10, cy + 0.5)
        self.extents["centring_mark_right"] = (self.fx1 - 10, cy - 0.5, self.fx1, cy + 0.5)
        if not self.spec.get("sheet", {}).get("grid", True):
            return
        # grid reference: 50 mm fields from the centring marks, remainder in the corner fields
        letters = [ch for ch in string.ascii_uppercase if ch not in "IO"]
        for axis, centre, lo, hi in (("x", cx, self.fx0, self.fx1), ("y", cy, self.fy0, self.fy1)):
            cuts = [centre + 50 * k for k in range(-int((centre - lo) // 50), int((hi - centre) // 50) + 1)]
            cuts = [lo] + [c_ for c_ in cuts if lo + 1 < c_ < hi - 1] + [hi]
            for i in range(len(cuts) - 1):
                mid = (cuts[i] + cuts[i + 1]) / 2
                lab = str(i + 1) if axis == "x" else letters[i]
                if axis == "x":
                    for yy in (4.3, H - 0.7):
                        self.text(mid, yy, lab, 3.5, align="c")
                    if i:
                        self.line(cuts[i], 0, cuts[i], 5, "continuous_narrow", 0.35)
                        self.line(cuts[i], H - 5, cuts[i], H, "continuous_narrow", 0.35)
                else:
                    for xx in (2.5, W - 2.5):
                        self.text(xx, mid + 1.75, lab, 3.5, align="c")
                    if i:
                        self.line(0, cuts[i], 5, cuts[i], "continuous_narrow", 0.35)
                        self.line(W - 5, cuts[i], W, cuts[i], "continuous_narrow", 0.35)
        self.text(self.W - 12, self.H - 1.6, self.size, 2.5, align="r")  # size designation, bottom border right

    # ---------------- title block (ISO 7200) + revision table
    def draw_title_block_quote(self):
        """Slim title block for supplier quotation sheets: title, doc no, rev, date, scale, sheet, status,
        owner line and general tolerance. No revision table, creator/approver or projection cells."""
        m, L = self.meta, self.L
        TBW, rows = 170.0, [12.0, 10.0, 9.0]
        TBH = sum(rows)
        x0, y0 = self.fx1 - TBW, self.fy1 - TBH
        self.title_origin = (x0, y0)
        self.rect(x0, y0, TBW, TBH, "continuous_wide")
        ys = [y0, y0 + rows[0], y0 + rows[0] + rows[1]]
        for yy in ys[1:]:
            self.line(x0, yy, x0 + TBW, yy, "continuous_narrow")
        tsz = 4.6
        while self.tw(m.get("title", ""), tsz, True) > TBW - 4 and tsz > 3.2:
            tsz -= 0.1
        self.text(x0 + 2, ys[0] + 5.6, m.get("title", ""), tsz, bold=True)
        if m.get("subtitle"):
            self.text(x0 + 2, ys[0] + 10.2, m["subtitle"], 2.2)
        sheet_s = f"{m.get('sheet_no', 1)} {L['of']} {m.get('sheets_total', 1)}"
        cells = [("doc_no", m.get("doc_no", ""), 50), ("rev", m.get("revision", ""), 14), ("date", m.get("date", ""), 28),
                 ("scale", m.get("scale", ""), 34), ("sheet", sheet_s, 18), ("status", m.get("status", ""), 26)]
        xx = x0
        for k, (key, val, cw) in enumerate(cells):
            if k:
                self.line(xx, ys[1], xx, ys[2], "continuous_narrow")
            self.text(xx + 1.5, ys[1] + 2.8, L[key], 1.8, gray=0.35)
            big = key == "doc_no"
            s_, size = str(val), (3.5 if big else 2.5)
            while self.tw(s_, size, big) > cw - 3 and size > 1.8:
                size -= 0.1
            if self.tw(s_, size, big) > cw - 3:
                self.warn(f"title-block field {key!r} overflows: {s_!r}")
            self.text(xx + 1.5, ys[1] + 7.8, s_, size, bold=big)
            xx += cw
        own = " · ".join(v for v in (m.get("owner", ""), m.get("address", "")) if v)
        osz = 2.2
        while self.tw(own, osz) > 122 and osz > 1.8:
            osz -= 0.1
        if self.tw(own, osz) > 122:
            self.warn("title-block owner/address line too long: shorten meta.address")
        self.text(x0 + 2, ys[2] + 5.4, own, osz)
        self.line(x0 + 128, ys[2], x0 + 128, y0 + TBH, "continuous_narrow")
        self.text(x0 + 129.5, ys[2] + 3.0, L["tol"], 1.8, gray=0.35)
        self.text(x0 + 129.5, ys[2] + 6.8, m.get("tolerances", ""), 2.2)
        proj = {"first": L["first"], "third": L["third"]}.get(m.get("projection"))
        if proj:
            self.text(x0 + TBW - 2, ys[0] + 5.6, f"{L['proj']}: {proj}", 2.2, align="r")
        self.extents["title_block"] = (x0, y0, x0 + TBW, y0 + TBH)

    def draw_title_block(self):
        if self.sheet_style == "quote":
            return self.draw_title_block_quote()
        m, L = self.meta, self.L
        TBW, TBH = 180.0, 50.0
        x0, y0 = self.fx1 - TBW, self.fy1 - TBH
        self.title_origin = (x0, y0)
        self.rect(x0, y0, TBW, TBH, "continuous_wide")
        rows = [9, 14, 9, 9, 9]
        ys = [y0]
        for r in rows:
            ys.append(ys[-1] + r)
        for yy in ys[1:-1]:
            self.line(x0, yy, x0 + TBW, yy, "continuous_narrow")
        # row 1: legal owner
        self.text(x0 + 2, ys[0] + 6.2, m.get("owner", ""), 3.5, bold=True)
        if m.get("address"):
            self.text(x0 + TBW - 2, ys[0] + 6.0, m["address"], 2.5, align="r")
        # row 2: title + supplementary title
        tsz = 5.0
        while self.tw(m.get("title", ""), tsz, True) > TBW - 4 and tsz > 3.5:
            tsz -= 0.1
        self.text(x0 + 2, ys[1] + 6.4, m.get("title", ""), tsz, bold=True)
        self.text(x0 + 2, ys[1] + 11.8, m.get("subtitle", ""), 2.5)
        sheet_s = f"{m.get('sheet_no', 1)} {L['of']} {m.get('sheets_total', 1)}"
        proj = {"first": L["first"], "third": L["third"]}.get(m.get("projection"), "—")
        scale = m.get("scale", "")
        rows_cells = [
            [("project", m.get("project", ""), 45), ("doc_type", m.get("doc_type", ""), 45),
             ("doc_no", m.get("doc_no", ""), 60), ("rev", m.get("revision", ""), 30)],
            [("scale", scale, 38), ("size", self.size, 22), ("date", m.get("date", ""), 32),
             ("status", m.get("status", ""), 48), ("sheet", sheet_s, 40)],
            [("creator", m.get("creator", ""), 45), ("approver", m.get("approver", ""), 45),
             ("tol", m.get("tolerances", ""), 56), ("proj", proj, 34)],
        ]
        for ri, cells in enumerate(rows_cells):
            yt = ys[2 + ri]
            xx = x0
            for k, (key, val, cw) in enumerate(cells):
                if k:
                    self.line(xx, yt, xx, yt + 9, "continuous_narrow")
                self.text(xx + 1.5, yt + 3.0, L[key], 1.8, gray=0.35)
                big = key == "doc_no"
                s = str(val)
                size = 3.5 if big else 2.5
                while self.tw(s, size, big) > cw - 3 and size > 1.8:
                    size -= 0.1
                if self.tw(s, size, big) > cw - 3:
                    self.warn(f"title-block field {key!r} overflows: {s!r}")
                self.text(xx + 1.5, yt + 7.4, s, size, bold=big)
                xx += cw
        # revision table directly above the title block (newest last, max 5 rows kept)
        revs = m.get("revisions") or [{"rev": m.get("revision", "A"), "date": m.get("date", ""),
                                       "desc": L["first_issue"], "by": m.get("creator", "")}]
        revs = revs[-5:]
        rh = 5.0
        ry = y0 - rh * (len(revs) + 1)
        self.rect(x0, ry, TBW, rh * (len(revs) + 1), "continuous_wide")
        cw = [24, 28, 98, 30]
        heads = [L["rev"], L["date"], L["rev_desc"], L["rev_by"]]
        xs = [x0]
        for w_ in cw:
            xs.append(xs[-1] + w_)
        for xv in xs[1:-1]:
            self.line(xv, ry, xv, y0, "continuous_narrow")
        for i in range(len(revs) + 1):
            if i:
                self.line(x0, ry + rh * i, x0 + TBW, ry + rh * i, "continuous_narrow")
            row = heads if i == 0 else [revs[i - 1].get(k, "") for k in ("rev", "date", "desc", "by")]
            for j, s in enumerate(row):
                self.text(xs[j] + 1.5, ry + rh * i + 3.6, str(s), 2.5, bold=(i == 0))
                if self.tw(str(s), 2.5, i == 0) > cw[j] - 2:
                    self.warn(f"revision table cell overflows: {s!r}")
        self.extents["title_block"] = (x0, ry, x0 + TBW, y0 + TBH)
        if m.get("projection") in ("first", "third"):
            self.draw_projection_symbol(x0 + 166.5, ys[4] + 1.5, m["projection"])

    def draw_projection_symbol(self, x, y, kind):
        """ISO 5456-2 first/third angle symbol (frustum + two concentric circles), ~ 11 x 6 mm."""
        s = 1.0
        cone = [(x, y + 1.5), (x + 5 * s, y), (x + 5 * s, y + 6 * s), (x, y + 4.5 * s)]
        cx = x + 8.6 * s
        if kind == "first":
            self.poly(cone, "continuous_narrow", True)
            for r in (3.0, 1.6):
                self.apply("continuous_narrow"); self.c.circle(self.X(cx), self.Y(y + 3), r * mm, stroke=1, fill=0)
        else:
            cx2 = x + 3.0
            for r in (3.0, 1.6):
                self.apply("continuous_narrow"); self.c.circle(self.X(cx2), self.Y(y + 3), r * mm, stroke=1, fill=0)
            self.poly([(x + 6.4, y + 1.5), (x + 11.4, y), (x + 11.4, y + 6), (x + 6.4, y + 4.5)], "continuous_narrow", True)

    # ---------------- dimensions (ISO 129-1 look)
    def dim_text_val(self, el, v):
        if "text" in el:
            return self.fmt(el["text"])
        d = el.get("decimals")
        return nl(v, d, self.lang) if d is not None else nl(round(v, 2), None, self.lang)

    def dim_h(self, el):
        s = self.scale_of(el)
        x1, ref = self.tr(el, el["x1"], el.get("ref_y", 0))
        x2, ref2 = self.tr(el, el["x2"], el.get("ref_y2", el.get("ref_y", 0)))
        sign = 1 if el.get("off", 10) > 0 else -1
        yl = ref + el.get("off", 10)
        txt = self.dim_text_val(el, abs(el["x2"] - el["x1"]))
        th = el.get("h", 2.5)
        if not el.get("no_ext"):
            for xx, yy in ((x1, ref), (x2, ref2)):
                self.line(xx, yy + sign * EXT_GAP, xx, yl + sign * EXT_OVER)
        self.draw_dim_line(x1, yl, x2, yl, txt, th, el.get("txt_pos"), horizontal=True)
        self.extents.setdefault("dims", []).append((min(x1, x2), yl - 4, max(x1, x2), yl + 4))

    def dim_v(self, el):
        x_ref = el.get("ref_x", 0)
        xr, y1 = self.tr(el, x_ref, el["y1"])
        xr2, y2 = self.tr(el, el.get("ref_x2", x_ref), el["y2"])
        sign = 1 if el.get("off", 10) > 0 else -1
        xl = xr + el.get("off", 10)
        txt = self.dim_text_val(el, abs(el["y2"] - el["y1"]))
        th = el.get("h", 2.5)
        if not el.get("no_ext"):
            for xx, yy in ((xr, y1), (xr2, y2)):
                self.line(xx + sign * EXT_GAP, yy, xl + sign * EXT_OVER, yy)
        self.draw_dim_line(xl, y1, xl, y2, txt, th, el.get("txt_pos"), horizontal=False)
        self.extents.setdefault("dims", []).append((xl - 4, min(y1, y2), xl + 4, max(y1, y2)))

    def draw_dim_line(self, xa, ya, xb, yb, txt, th, txt_pos, horizontal):
        """Filled arrowheads inside when they fit with the text; otherwise arrows outside (ISO 129-1)."""
        length = abs(xb - xa) if horizontal else abs(yb - ya)
        need = 2 * ARROW_L + 1
        fits_text = self.tw(txt, th) + 2 < length
        inside = length >= need and (fits_text or txt_pos == "out")
        if horizontal:
            lo, hi = min(xa, xb), max(xa, xb)
            if inside:
                self.line(lo, ya, hi, ya); self.apply("continuous_narrow")
                self.arrow(lo, ya, -1, 0); self.arrow(hi, ya, 1, 0)
            else:
                self.line(lo - ARROW_L - 3, ya, hi + ARROW_L + 3, ya)
                self.arrow(lo, ya, 1, 0); self.arrow(hi, ya, -1, 0)
            if fits_text and inside:
                self.text((lo + hi) / 2, ya - 1.0, txt, th, align="c")
            else:
                self.text(hi + ARROW_L + 4, ya + th / 2, txt, th)
        else:
            lo, hi = min(ya, yb), max(ya, yb)
            if inside:
                self.line(xa, lo, xa, hi)
                self.arrow(xa, lo, 0, -1); self.arrow(xa, hi, 0, 1)
            else:
                self.line(xa, lo - ARROW_L - 3, xa, hi + ARROW_L + 3)
                self.arrow(xa, lo, 0, 1); self.arrow(xa, hi, 0, -1)
            if fits_text and inside:
                self.text(xa - 1.0, (lo + hi) / 2, txt, th, align="c", rot=90)  # reads from the right
            else:
                self.text(xa - 1.0, hi + ARROW_L + 4 + self.tw(txt, th) / 2 + 1, txt, th, align="c", rot=90)

    # ---------------- hatching (ISO 128-3 sec. 7.2: narrow continuous, 45 deg, spacing >= 0.7 mm)
    def hatch(self, pts, spacing=1.5, ltype="continuous_narrow"):
        if spacing < 0.7:
            self.warn("hatch spacing < 0.7 mm (ISO 128-2/-3 minimum)")
        c = self.c
        c.saveState()
        c.clipPath(self.path(pts, True), stroke=0, fill=0)
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        self.apply(ltype)
        k = 0.0
        while k <= (x1 - x0) + (y1 - y0):
            c.line(self.X(x0 + k), self.Y(y0), self.X(x0 + k - (y1 - y0)), self.Y(y1))
            k += spacing * math.sqrt(2)   # spacing measured perpendicular to the lines
        c.restoreState()

    # ---------------- element renderers
    def el_text(self, el):
        x, y = self.tr(el, el["x"], el["y"])
        self.text(x, y, self.fmt(el["text"]), el.get("h", 2.5), el.get("bold", False), el.get("italic", False),
                  el.get("align", "l"), el.get("rot", 0), el.get("gray", 0.0))

    def el_line(self, el):
        x1, y1 = self.tr(el, el["x1"], el["y1"])
        x2, y2 = self.tr(el, el["x2"], el["y2"])
        self.line(x1, y1, x2, y2, el.get("ltype", "continuous_narrow"), el.get("w"))

    def el_polygon(self, el):
        pts = el.get("pts")
        if "profile" in el:
            p = el["profile"]
            pts = PROFILES[p["kind"]](**{k: v for k, v in p.items() if k != "kind"})
        sp = [self.tr(el, x, y) for x, y in pts]
        if el.get("hatch"):
            self.hatch(sp, el.get("hatch_spacing", 1.5))
        self.poly(sp, el.get("ltype", "continuous_wide"), el.get("close", True), el.get("fill"), el.get("w"))

    def el_rect(self, el):
        x, y = self.tr(el, el["x"], el["y"])
        s = self.scale_of(el)
        v = self.views.get(el.get("view")) if el.get("view") else None
        up = (v or {}).get("ydir", "up") == "up" if v else False
        w, h = el["w"] * s, el["h"] * s
        if up:
            y -= h
        self.rect(x, y, w, h, el.get("ltype", "continuous_narrow"), el.get("w_line"))

    def el_dim_h(self, el): self.dim_h(el)
    def el_dim_v(self, el): self.dim_v(el)

    def el_leader(self, el):
        pts = [self.tr(el, *p) for p in el["pts"]]
        self.poly(pts, "continuous_narrow", False)
        self.arrow(pts[0][0], pts[0][1], pts[0][0] - pts[1][0], pts[0][1] - pts[1][1]) if el.get("arrow", True) else None
        lx, ly = pts[-1]
        self.text(lx + (1.5 if el.get("align", "l") == "l" else -1.5), ly + 0.9, self.fmt(el["text"]), el.get("h", 2.5),
                  align=el.get("align", "l"))

    def el_notes(self, el):
        x, y, w = el["x"], el["y"], el.get("w", 100)
        h = el.get("h", 2.5)
        lead = el.get("leading", h * 1.7)
        title = el.get("title", self.L["notes"])
        if title:
            self.text(x, y, title, 3.5, bold=True)
            y += 3.5 * 1.8
        for i, item in enumerate(el["items"], 1):
            self.text(x, y, f"{i}.", h)
            for ln in self.wrap(self.fmt(item), h, w - 6):
                self.text(x + 6, y, ln, h)
                y += lead
            y += lead * 0.25
        self.extents[el.get("name", f"notes@{x},{el['y']}")] = (x, el["y"], x + w, y)

    def el_legend(self, el):
        x, y = el["x"], el["y"]
        h = el.get("h", 2.5)
        lead = el.get("leading", 5.5)
        sw = el.get("sample_w", 14)
        w_total = el.get("w", 105)
        for it in el["items"]:
            if "ltype" in it:
                self.line(x, y - h / 2, x + sw, y - h / 2, it["ltype"], it.get("w"))
            lines = self.wrap(self.fmt(it["text"]), h, w_total - sw - 3)
            for ln in lines:
                self.text(x + sw + 2.5, y, ln, h, italic=it.get("italic", False))
                y += h * 1.6
            y += lead - h * 1.6
        self.extents[el.get("name", f"legend@{x},{el['y']}")] = (x, el["y"] - h, x + w_total, y)

    def el_table(self, el):
        cols, rows = el["columns"], el["rows"]
        h = el.get("h", 2.5)
        rh, hh = el.get("row_h", 5.0), el.get("head_h", 8.5)
        x0, y0 = el["x"], el["y"]
        tw = sum(c["w"] for c in cols)
        total = el.get("total")
        height = hh + rh * len(rows) + (rh if total else 0)
        if el.get("title"):
            self.text(x0, y0 - 2.2, el["title"], 3.5, bold=True)
        self.rect(x0, y0, tw, height, "continuous_wide")
        xs = [x0]
        for c in cols:
            xs.append(xs[-1] + c["w"])
        for xv in xs[1:-1]:
            self.line(xv, y0, xv, y0 + height)
        self.line(x0, y0 + hh, x0 + tw, y0 + hh, "continuous_wide")

        def cell(i, ytop, hgt, s, bold=False, lines=1):
            col = cols[i]
            s = self.fmt(s) if not isinstance(s, (int, float)) else str(s)
            parts = s.split("\n")
            if len(parts) == 1:
                yb = ytop + hgt / 2 + h / 2
                ys_ = [yb]
            else:
                ys_ = [ytop + hgt / 2 - 0.9 + k * (h + 1.4) for k in range(len(parts))]
                ys_ = [yy + h / 2 for yy in ys_]
            for ln, yy in zip(parts, ys_):
                if self.tw(ln, h, bold) > col["w"] - 2:
                    self.warn(f"table cell overflow: {ln!r} in column {col.get('title', i)}")
                if col.get("align", "c") == "c":
                    self.text(xs[i] + col["w"] / 2, yy, ln, h, bold, align="c")
                else:
                    self.text(xs[i] + 1.5, yy, ln, h, bold)
        for i, c in enumerate(cols):
            cell(i, y0, hh, c["title"], True)
        for ri, row in enumerate(rows):
            yt = y0 + hh + ri * rh
            if ri:
                self.line(x0, yt, x0 + tw, yt)
            for i, v in enumerate(row):
                cell(i, yt, rh, v)
        if total:
            yt = y0 + hh + rh * len(rows)
            self.line(x0, yt, x0 + tw, yt, "continuous_wide")
            for i, v in enumerate(total):
                cell(i, yt, rh, v, True)
        self.extents[el.get("name", "table")] = (x0, y0, x0 + tw, y0 + height)

    def el_schedule(self, el):
        """Parts list computed from spec.parts (bent arcs + straight bars) incl. envelope and totals."""
        L = self.L
        pw = self.spec.get("profile_width", 30)
        rnd = self.spec.get("round_to", 10)
        ph = self.spec.get("profile_height", pw)
        parts = self.spec.get("parts", {})
        rows = []
        for p in parts.get("bent", []):
            th, w, hh = envelope(p["R"], p["L"], pw)
            rows.append([p["id"], L["bent"], p["qty"], p["R"], p["L"], nl(math.degrees(th), 1, self.lang),
                         f"{up_to(w, rnd)} × {up_to(hh, rnd)} × {ph}", nl(p["qty"] * p["L"] / 1000, 2, self.lang),
                         p.get("remark", "")])
        for p in parts.get("straight", []):
            rows.append([p["id"], L["straight"], p["qty"], "—", p["L"], "—", f"{p['L']} × {pw} × {ph}",
                         nl(p["qty"] * p["L"] / 1000, 2, self.lang), p.get("remark", "")])
        v = self.vars
        total = [L["total"], "", v["n_tot"], "", "", "", "", nl(v["m_tot"], 2, self.lang),
                 self.fmt(el.get("total_remark", "{n_bent} + {n_straight}"))]
        widths = el.get("widths", [11, 15, 16, 14, 14, 14, 40, 17, 48])
        cols = [{"title": t, "w": w, "align": "l" if i == 8 else "c"} for i, (t, w) in enumerate(zip(L["cols"], widths))]
        t = dict(type="table", x=el["x"], y=el["y"], columns=cols, rows=rows, total=total, title=el.get("title", L["schedule"]),
                 h=el.get("h", 2.5), row_h=el.get("row_h", 5.0), head_h=el.get("head_h", 9.0), name="schedule")
        self.el_table(t)

    def el_bent_parts(self, el):
        """Flat-laid arc bands with dashed envelope + two envelope dimensions each, flowing in a region."""
        pw = self.spec.get("profile_width", 30)
        rnd = self.spec.get("round_to", 10)
        s = el.get("scale", 1 / 20.0)
        parts = {p["id"]: p for p in self.spec["parts"]["bent"]}
        ids = el.get("order") or list(parts)
        x0, y0, W = el["x"], el["y"], el["w"]
        gap_x, gap_y = el.get("gap_x", 6), el.get("gap_y", 6)
        xc, yc, row_h = x0, y0, 0.0
        for pid in ids:
            p = parts[pid]
            th, w, h = envelope(p["R"], p["L"], pw)
            ew, eh = w * s, h * s
            cell_w = max(ew + 12, 44)
            cell_h = 15.5 + eh + 9
            if xc > x0 and xc + cell_w > x0 + W:
                xc, yc, row_h = x0, yc + row_h + gap_y, 0.0
            self.text(xc, yc + 4.2, pid, 3.5, bold=True)
            self.text(xc + 6.0, yc + 4.2, f"{p['qty']}×", 2.5)
            self.text(xc, yc + 9.0, f"R{p['R']} · L {p['L']} · {nl(math.degrees(th), 1, self.lang)}°", 2.5)
            ex, ey = xc + 0.5, yc + 12.0
            Ro, Ri, a, n = (p["R"] + pw / 2) * s, (p["R"] - pw / 2) * s, th / 2, 360
            cx, cy = ex + ew / 2, ey + Ro
            outer = [(cx + Ro * math.sin(-a + 2 * a * i / n), cy - Ro * math.cos(-a + 2 * a * i / n)) for i in range(n + 1)]
            inner = [(cx + Ri * math.sin(a - 2 * a * i / n), cy - Ri * math.cos(a - 2 * a * i / n)) for i in range(n + 1)]
            self.rect(ex, ey, ew, eh, "dashed_narrow")
            self.poly(outer + inner, "continuous_wide", True, fill=0.8)
            self.dim_h(dict(x1=ex, x2=ex + ew, ref_y=ey + eh, off=8.0, text=str(up_to(w, rnd)), no_ext=False))
            self.dim_v(dict(y1=ey, y2=ey + eh, ref_x=ex + ew, off=8.0, text=str(up_to(h, rnd))))
            xc += cell_w + gap_x
            row_h = max(row_h, cell_h)
            self.extents.setdefault("bent_parts", []).append((xc - cell_w - gap_x, yc, xc - gap_x, yc + cell_h))
        self.extents["bent_parts_end_y"] = yc + row_h

    def el_box(self, el):
        """Framed box with a title and lines of text (e.g. quotation summary)."""
        x, y, w = el["x"], el["y"], el["w"]
        h = el.get("h", 2.5)
        lead = el.get("leading", 5.0)
        lines = [self.fmt(s) for s in el["lines"]]
        height = el.get("height") or (9.5 + lead * len(lines) + 1)
        self.rect(x, y, w, height, "continuous_wide")
        self.text(x + 2, y + 6, el["title"], 3.5, bold=True)
        for i, ln in enumerate(lines):
            if self.tw(ln, h) > w - 4:
                self.warn(f"box line overflow: {ln!r}")
            self.text(x + 2, y + 12 + i * lead, ln, h)
        self.extents[el.get("name", "box")] = (x, y, x + w, y + height)

    TYPES = ["text", "line", "polygon", "rect", "dim_h", "dim_v", "leader", "notes", "legend", "table",
             "schedule", "bent_parts", "box"]

    def render(self):
        self.draw_frame()
        for el in self.spec.get("elements", []):
            t = el["type"]
            if t not in self.TYPES:
                raise ValueError(f"unknown element type {t}; known: {self.TYPES}")
            getattr(self, "el_" + t)(el)
        self.draw_title_block()
        self.c.showPage()
        self.c.save()
        import pymupdf
        doc = pymupdf.open(self.pdf_path)
        doc[0].get_pixmap(dpi=self.spec.get("output", {}).get("dpi", 150)).save(self.png_path)
        return self.pdf_path, self.png_path

    def check_overlaps(self):
        """Layout sanity: block extents (notes/table/box/legend/title) must not overlap each other or the frame."""
        blocks = {k: v for k, v in self.extents.items() if isinstance(v, tuple)}
        names = list(blocks)
        for i in range(len(names)):
            a = blocks[names[i]]
            if a[0] < self.fx0 or a[1] < self.fy0 or a[2] > self.fx1 or a[3] > self.fy1:
                self.warn(f"block {names[i]} leaves the drawing frame: {tuple(round(q, 1) for q in a)}")
            for j in range(i + 1, len(names)):
                b = blocks[names[j]]
                if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                    self.warn(f"blocks overlap: {names[i]} {tuple(round(q) for q in a)} x {names[j]} {tuple(round(q) for q in b)}")


EXAMPLE = {
    "lang": "en", "sheet": {"size": "A3"}, "line_group": 0.5,
    "meta": {"owner": "Example Ltd", "address": "Street 1, City", "title": "Flat bar 40 x 5",
             "subtitle": "Quotation drawing", "doc_type": "Part drawing", "project": "Demo", "doc_no": "EX-001",
             "revision": "A", "date": "2026-01-31", "status": "For quotation", "scale": "1:1",
             "creator": "Example Ltd", "approver": "Example Ltd", "tolerances": "ISO 2768-1 m",
             "revisions": [{"rev": "A", "date": "2026-01-31", "desc": "First issue", "by": "Example Ltd"}]},
    "views": {"v1": {"origin": [60, 120], "scale": 1.0, "ydir": "up"}},
    "elements": [
        {"type": "text", "x": 30, "y": 30, "text": "SECTION - SCALE 1:1", "h": 3.5, "bold": True},
        {"type": "polygon", "view": "v1", "profile": {"kind": "flat", "b": 40, "t": 5}, "hatch": True},
        {"type": "dim_h", "view": "v1", "x1": 0, "x2": 40, "ref_y": 0, "off": 12},
        {"type": "dim_v", "view": "v1", "y1": 0, "y2": 5, "ref_x": 40, "off": 10},
        {"type": "notes", "x": 30, "y": 160, "w": 120, "items": ["Dimensions in mm. Do not scale the drawing."]},
    ],
}


def load_spec(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("spec", nargs="?")
    ap.add_argument("-o", "--out", help="output directory (default: next to the spec)")
    ap.add_argument("--dpi", type=int)
    ap.add_argument("--check", action="store_true", help="run check_drawing.py on the result")
    ap.add_argument("--example", action="store_true")
    ap.add_argument("--types", action="store_true")
    a = ap.parse_args(argv)
    if a.example:
        print(json.dumps(EXAMPLE, indent=2)); return 0
    if a.types:
        print("\n".join(Drawing.TYPES)); return 0
    if not a.spec:
        ap.error("spec required")
    spec = load_spec(a.spec)
    if a.dpi:
        spec.setdefault("output", {})["dpi"] = a.dpi
    out = a.out or os.path.dirname(os.path.abspath(a.spec))
    os.makedirs(out, exist_ok=True)
    d = Drawing(spec, out)
    pdf, png = d.render()
    d.check_overlaps()
    print(pdf); print(png)
    print(f"warnings: {len(d.warnings)}")
    if a.check:
        import subprocess
        here = os.path.dirname(os.path.abspath(__file__))
        return subprocess.call([sys.executable, os.path.join(here, "check_drawing.py"), pdf,
                                "--owner", spec.get("meta", {}).get("owner", "")])
    return 1 if d.warnings and spec.get("strict") else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
