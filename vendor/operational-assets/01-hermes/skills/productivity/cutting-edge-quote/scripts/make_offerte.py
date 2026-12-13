#!/usr/bin/env python3
"""Render a Cutting Edge offerte (quote) from JSON into the standard one-page A4 PDF.

Usage:
  make_offerte.py quote.json [--out Offerte-X.pdf] [--html-only]

Stdlib only. PDF is printed by headless Chrome (chrome-headless-shell / Chromium / Chrome).
Writes <out>.html next to the PDF (self-contained: fonts + logo embedded).
"""
import argparse, base64, datetime as dt, glob, html, json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
ASSETS = SKILL / "assets"
MONTHS = {
    "nl": ["januari", "februari", "maart", "april", "mei", "juni", "juli",
           "augustus", "september", "oktober", "november", "december"],
    "en": ["January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December"],
}

# Per-language labels; any key can still be overridden in the JSON.
LANG = {
    "nl": {"doc": "Offerte", "date_lbl": "Datum", "valid_lbl": "Geldig tot",
           "specs_h": "Specificaties", "conds_h": "Voorwaarden", "client_lbl": "Voor",
           "total_label": "Totaal, excl. btw", "col_item": "Onderdeel", "col_amount": "Bedrag",
           "signature": ["Voor akkoord, opdrachtgever — naam, datum, handtekening", "Cutting Edge"]},
    "en": {"doc": "Offer", "date_lbl": "Date", "valid_lbl": "Valid until",
           "specs_h": "Specifications", "conds_h": "Terms", "client_lbl": "Prepared for",
           "total_label": "Total, excl. VAT", "col_item": "Item", "col_amount": "Amount",
           "signature": ["Accepted by client — name, date, signature", "Cutting Edge"]},
}

DEFAULTS = {
    "lang": "nl",
    "sender": "Cutting Edge · info@cuttingedge.world",
    "valid_days": 14,
}


def fmt_date(d: dt.date, lang: str = "nl") -> str:
    return f"{d.day} {MONTHS[lang][d.month - 1]} {d.year}"


def euro(v, lang: str = "nl") -> str:
    """nl: € 7.799 / € 1.234,50 · en: € 7,799 / € 1,234.50 (whole euros unless cents present)."""
    v = round(float(v), 2)
    whole = abs(v - round(v)) < 0.005
    s = f"{v:,.0f}" if whole else f"{v:,.2f}"
    if lang == "nl":
        s = s.replace(",", "X").replace(".", ",").replace("X", ".")
    return "€\u00a0" + s


def b64(path: Path, mime: str) -> str:
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def load(path: str) -> dict:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    lang = raw.get("lang", DEFAULTS["lang"])
    if lang not in LANG:
        sys.exit(f"unsupported lang: {lang} (use {', '.join(LANG)})")
    q = {**DEFAULTS, **LANG[lang], **raw}
    for k in ("title", "subtitle", "intro", "items", "specs", "conditions"):
        if not q.get(k):
            sys.exit(f"missing required field: {k}")
    date = dt.date.fromisoformat(q["date"]) if q.get("date") else dt.date.today()
    q["_date"] = date
    q["_valid_until"] = dt.date.fromisoformat(q["valid_until"]) if q.get("valid_until") \
        else date + dt.timedelta(days=int(q["valid_days"]))
    total = round(sum(float(i["amount"]) for i in q["items"]), 2)
    if "total" in q and abs(float(q["total"]) - total) > 0.005:
        sys.exit(f"total mismatch: items sum to {total}, JSON says {q['total']}")
    q["_total"] = total
    return q


CSS = r"""
@font-face{font-family:'CE Sans';src:url(%(reg)s) format('truetype');font-weight:400}
@font-face{font-family:'CE Sans';src:url(%(bold)s) format('truetype');font-weight:700}
@page{size:A4;margin:0}
*{box-sizing:border-box}
html,body{margin:0;padding:0}
body{font-family:'CE Sans','Liberation Sans',Arial,Helvetica,sans-serif;color:#222;
  text-rendering:geometricPrecision;-webkit-print-color-adjust:exact;print-color-adjust:exact}
.page{width:210mm;height:296mm;padding:53.3px 60px 0;overflow:hidden}
.hero{background:#333;height:128px;display:flex;align-items:center;padding-left:36px;gap:36px}
.hero img{width:69.3px;height:64px;display:block}
.hero h1{margin:0;font-size:25.33px;line-height:1.15;font-weight:700;color:#fff}
.hero .txt{padding-top:2px}
.hero .sub{margin-top:8px;font-size:10.67px;color:#bbb;text-transform:uppercase;letter-spacing:.14em}
.meta{display:flex;justify-content:space-between;margin-top:19px;font-size:11.33px;color:#666;line-height:1.3}
.intro{margin:20px 0 0;font-size:13.33px;line-height:20px;color:#222}
table{width:100%%;border-collapse:collapse;margin-top:16px}
th{background:#eee;height:32px;padding:0 8px;font-size:11.33px;font-weight:700;color:#222;
  text-transform:uppercase;letter-spacing:.06em;text-align:left}
th.amt,td.amt{text-align:right;width:77px;white-space:nowrap}
td{border-top:1px solid #ddd;padding:10px 8px 10px;vertical-align:top}
td .name{font-size:13.33px;font-weight:700;color:#222;line-height:15px}
td .desc{font-size:11.47px;color:#666;line-height:16px}
td.amt{font-size:13.33px;color:#222;line-height:15px}
tr.total td{background:#333;color:#fff;font-size:16px;font-weight:700;padding:12px 8px 12px;line-height:20px;border-top:1px solid #ddd;border-bottom:1px solid #ddd}
h2{margin:30px 0 4px;font-size:13.33px;font-weight:700;color:#333;text-transform:uppercase;letter-spacing:.08em;line-height:16px}
table + h2{margin-top:32px}
.list p{margin:0;font-size:11.47px;line-height:18.3px;color:#555}
.sign{display:flex;gap:45px;margin-top:36px}
.sign div{flex:1;border-top:1px solid #999;padding-top:7px;font-size:11.47px;color:#555}
"""


def render_html(q: dict) -> str:
    css = CSS % {"reg": b64(ASSETS / "fonts/LiberationSans-Regular.ttf", "font/ttf"),
                 "bold": b64(ASSETS / "fonts/LiberationSans-Bold.ttf", "font/ttf")}
    logo = b64(ASSETS / "ce-logo-white.png", "image/png")
    rows = "\n".join(
        f'<tr><td><div class="name">{esc(i["name"])}</div>'
        + (f'<div class="desc">{esc(i["description"])}</div>' if i.get("description") else "")
        + f'</td><td class="amt">{euro(i["amount"], q["lang"])}</td></tr>'
        for i in q["items"])
    specs = "\n".join(f"<p>{esc(s)}</p>" for s in q["specs"])
    conds = "\n".join(f"<p>{esc(s)}</p>" for s in q["conditions"])
    sig = "".join(f"<div>{esc(s)}</div>" for s in q["signature"])
    L = q["lang"]
    client_html = (f'<div class="meta" style="margin-top:4px"><span>{esc(q["client_lbl"])}: {esc(q["client"])}</span></div>'
                   if q.get("client") else "")
    meta_right = f'{q["date_lbl"]}: {fmt_date(q["_date"], L)} · {q["valid_lbl"]} {fmt_date(q["_valid_until"], L)}'
    return f"""<!doctype html>
<html lang="{L}"><head><meta charset="utf-8">
<title>{esc(q['doc'])} — {esc(q['title'])}</title>
<style>{css}</style></head>
<body><div class="page">
<div class="hero"><img src="{logo}" alt="Cutting Edge"><div class="txt">
<h1>{esc(q['doc'])} — {esc(q['title'])}</h1><div class="sub">{esc(q['subtitle'])}</div></div></div>
<div class="meta"><span>{esc(q['sender'])}</span><span>{esc(meta_right)}</span></div>{client_html}
<p class="intro">{esc(q['intro'])}</p>
<table><thead><tr><th>{esc(q['col_item'])}</th><th class="amt">{esc(q['col_amount'])}</th></tr></thead>
<tbody>
{rows}
<tr class="total"><td>{esc(q['total_label'])}</td><td class="amt">{euro(q['_total'], L)}</td></tr>
</tbody></table>
<h2>{esc(q['specs_h'])}</h2><div class="list">
{specs}
</div>
<h2>{esc(q['conds_h'])}</h2><div class="list">
{conds}
</div>
<div class="sign">{sig}</div>
</div></body></html>
"""


def find_chrome() -> str:
    cands = [os.environ.get("CHROME_BIN", "")]
    cands += sorted(glob.glob(os.path.expanduser(
        "~/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell")), reverse=True)
    cands += sorted(glob.glob(os.path.expanduser("~/.cache/ms-playwright/chromium-*/chrome-linux*/chrome")), reverse=True)
    cands += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/Applications/Chromium.app/Contents/MacOS/Chromium"]
    cands += [shutil.which(n) or "" for n in ("chromium", "chromium-browser", "google-chrome", "chrome")]
    for c in cands:
        if c and os.path.exists(c):
            return c
    sys.exit("no Chrome/Chromium found; set CHROME_BIN")


def print_pdf(html_path: Path, pdf_path: Path) -> None:
    env = dict(os.environ)
    deps = os.path.expanduser("~/.local/share/chromium-deps/root/usr/lib/x86_64-linux-gnu")
    if os.path.isdir(deps):
        env["LD_LIBRARY_PATH"] = deps + ((":" + env["LD_LIBRARY_PATH"]) if env.get("LD_LIBRARY_PATH") else "")
    with tempfile.TemporaryDirectory() as prof:
        cmd = [find_chrome(), "--headless", "--no-sandbox", "--disable-gpu", f"--user-data-dir={prof}",
               "--no-pdf-header-footer", "--run-all-compositor-stages-before-draw",
               f"--print-to-pdf={pdf_path}", html_path.resolve().as_uri()]
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120)
    if not pdf_path.exists() or pdf_path.stat().st_size == 0:
        sys.exit("chrome failed:\n" + r.stderr[-2000:])
    pages = len(re.findall(rb"/Type\s*/Page(?![s\w])", pdf_path.read_bytes()))
    if pages != 1:
        print(f"WARNING: {pages} pages — the standard format is ONE A4 page; shorten text.", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("json")
    ap.add_argument("--out", help="PDF path (default: Offerte-<Title>.pdf next to the JSON)")
    ap.add_argument("--html-only", action="store_true")
    a = ap.parse_args()
    q = load(a.json)
    slug = re.sub(r"[^A-Za-z0-9]+", "-", q["title"]).strip("-")
    pdf = Path(a.out) if a.out else Path(a.json).with_name(f"{q['doc']}-{slug}.pdf")
    htm = pdf.with_suffix(".html")
    htm.write_text(render_html(q), encoding="utf-8")
    print(f"html  {htm}")
    if not a.html_only:
        print_pdf(htm, pdf)
        print(f"pdf   {pdf}")
    print(f"total {euro(q['_total'])} excl. btw  ({len(q['items'])} items)")


if __name__ == "__main__":
    main()
