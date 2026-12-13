#!/usr/bin/env python3
"""kira3d estimate: quantities x nano's price book x specs -> itemised estimate (JSON + XLSX + PDF).

  kira3d estimate --qto qto/ --pricebook pricebook.csv --specs specs.yaml --out est/
  kira3d estimate ... --previous old/estimate.json      # diff against a specific earlier estimate
  kira3d estimate ... --check                           # validate + price, write nothing

Every rate, waste %, markup % and BTW % comes from nano's files. Anything missing -> exit 2 with the full
list (`missing` in the JSON line); it is never replaced by zero or a default.
A re-run into the same --out keeps the previous estimate in est/history/ and writes estimate_diff.json/.md.
Last stdout line = JSON. Exit 0 ok, 2 missing/invalid input, 1 error.
"""
import os
import sys
from pathlib import Path

VENV_PY = Path.home() / "opt" / "kira3d-venv" / "bin" / "python"
try:
    import openpyxl  # noqa: F401
except ImportError:
    if VENV_PY.exists() and Path(sys.executable).resolve() != VENV_PY.resolve():
        os.execv(str(VENV_PY), [str(VENV_PY)] + sys.argv)
    raise
sys.path.insert(0, str(Path(__file__).resolve().parent))

import argparse  # noqa: E402
import datetime as dt  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402
from decimal import Decimal  # noqa: E402

from costest.common import InputError, money, run_cli, sha256  # noqa: E402
from costest.diff import diff_estimates  # noqa: E402
from costest.pricing import compute, load_pricebook, load_specs  # noqa: E402
from costest.reports import eur, write_pdf, write_xlsx  # noqa: E402


def s(v):
    """Decimal -> exact string (normalised, no exponent)."""
    if isinstance(v, Decimal):
        t = format(v, "f")
        return t.rstrip("0").rstrip(".") if "." in t else t
    if isinstance(v, dict):
        return {k: s(x) for k, x in v.items()}
    if isinstance(v, list):
        return [s(x) for x in v]
    return v


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--qto", required=True, help="takeoff dir (with quantities.json) or the file")
    ap.add_argument("--pricebook", required=True)
    ap.add_argument("--specs", required=True)
    ap.add_argument("--out", help="output dir (required unless --check)")
    ap.add_argument("--previous", help="earlier estimate.json to diff against")
    ap.add_argument("--check", action="store_true", help="validate and price only; write nothing")
    a = ap.parse_args()
    qp = Path(a.qto).expanduser()
    if qp.is_dir():
        qp = qp / "quantities.json"
    if not qp.exists():
        raise InputError(f"quantities not found: {qp}", ["run `kira3d takeoff` first"])
    qto = json.loads(qp.read_text())
    if qto.get("schema") != "kira3d/quantities@1":
        raise InputError("not a kira3d/quantities@1 file", [str(qp)])
    pb = load_pricebook(Path(a.pricebook).expanduser())
    spec = load_specs(Path(a.specs).expanduser())
    pre = []
    if not spec["project"].get("valid_until"):
        pre.append("project.valid_until (validity date of the estimate, nano decides)")
    try:
        est = compute(qto, pb, spec)
    except InputError as e:
        if pre:
            e.items = pre + e.items
        raise
    if pre:
        raise InputError("cannot issue estimate: missing data", pre, kind="missing_prices")
    t = est["totals"]
    disp = {k: str(money(v)) for k, v in t.items()}
    if a.check:
        return {"ok": True, "check_only": True, "lines": len(est["lines"]), "totals": disp}
    if not a.out:
        raise InputError("--out is required (or use --check)")
    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    today = spec["project"].get("date") or dt.date.today().isoformat()
    lines = []
    for ln in est["lines"]:
        d = s(ln)
        d["total_display"] = str(money(ln["total"]))
        lines.append(d)
    pbm = {k: v for k, v in pb.items() if k != "items"}
    doc = {"schema": "kira3d/estimate@1", "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "date": today, "currency": spec["currency"], "project": spec["project"],
           "qto_source": {"path": str(qp.resolve()), "sha256": sha256(qp), "drawing": qto.get("source")},
           "pricebook": {**pbm, "sha256": sha256(pb["path"])}, "specs": {"path": str(Path(a.specs).resolve()),
                                                                         "sha256": sha256(a.specs)},
           "markups_pct": s(est["markups_pct"]), "markup_formula": est["markup_formula"],
           "lines": lines, "by_category": s(est["by_category"]), "by_room": s(est["by_room"]),
           "by_item": s(est["by_item"]), "by_nen2699": s(est["by_nen2699"]),
           "totals": s(t), "totals_exact": s(t), "totals_display": disp,
           "rounding": "exact Decimal throughout; *_display = ROUND_HALF_UP to cents (display only)"}
    ej = out / "estimate.json"
    prev_path = Path(a.previous).expanduser() if a.previous else (ej if ej.exists() else None)
    diff = None
    if prev_path and prev_path.exists():
        prev = json.loads(prev_path.read_text())
        if prev_path == ej:
            hist = out / "history"
            hist.mkdir(exist_ok=True)
            shutil.copy2(ej, hist / f"estimate_{prev.get('generated', 'prev').replace(':', '')}.json")
        diff = diff_estimates(prev, doc)
        (out / "estimate_diff.json").write_text(json.dumps(diff, indent=1, ensure_ascii=False))
        md = [f"# Estimate diff: {prev.get('generated')} -> {doc['generated']}", "",
              "| total | old | new | delta |", "|---|---|---|---|"]
        for k, v in diff["totals"].items():
            md.append(f"| {k} | {eur(Decimal(v['old'])) if v['old'] else '-'} | {eur(Decimal(v['new'])) if v['new'] else '-'} "
                      f"| {eur(Decimal(v['delta']))} |")
        md += ["", "| room | code | quantity | status | qty old | qty new | amount delta |", "|---|---|---|---|---|---|---|"]
        for ln in diff["lines"]:
            md.append(f"| {ln['room'] or '-'} | {ln['code']} | {ln['quantity_name'] or '-'} | {ln['status']} | "
                      f"{ln['quantity_old'] or '-'} | {ln['quantity_new'] or '-'} | {eur(Decimal(ln['delta']))} |")
        (out / "estimate_diff.md").write_text("\n".join(md) + "\n")
    ej.write_text(json.dumps(doc, indent=1, ensure_ascii=False))
    write_xlsx(doc, qto, out / "estimate.xlsx")
    write_pdf(doc, qto, out / "estimate.pdf")
    print(f"  direct {eur(t['direct'])}  excl. BTW {eur(t['total_excl_btw'])}  incl. BTW {eur(t['total_incl_btw'])}",
          file=sys.stderr)
    return {"ok": True, "estimate": str(ej), "xlsx": str(out / "estimate.xlsx"), "pdf": str(out / "estimate.pdf"),
            "lines": len(lines), "totals": disp,
            "diff": None if diff is None else {"changed": diff["changed"], "lines_changed": len(diff["lines"]),
                                               "delta_total_incl_btw": diff["totals"].get("total_incl_btw", {}).get("delta"),
                                               "file": str(out / "estimate_diff.md")}}


if __name__ == "__main__":
    run_cli(main)
