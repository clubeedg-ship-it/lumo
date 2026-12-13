#!/usr/bin/env python3
"""cost-estimate acceptance tests (no pytest needed).

  ~/opt/kira3d-venv/bin/python ~/.hermes/skills/3d/cost-estimate/tests/test_all.py [--keep DIR]

Runs the real CLI (`~/opt/bin/kira3d takeoff|estimate`) and checks:
  T1 demo takeoff == hand calculation (0.01)          T2 IFC / Kira-DXF / resolved routes == plan route
  T3 winkel/kelder VVO within 0.5 % + label heights    T4 estimate == hand-computed total to the cent
  T5 missing price / blank rate / null markup / template -> exit 2 with a list (never zero)
  T6 XLSX sheets (openpyxl) + PDF renders (PyMuPDF) with disclaimer and Dutch money format
  T7 change re-run -> qto_diff.json + estimate_diff.json show the change
  T8 traceability: every estimate line carries quantity name, formula and source element ids
All prices used here are TEST FIXTURES (tests/fixtures/*TESTFIXTURE*), synthetic numbers, not prices.
"""
import json
import subprocess
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
SK = HERE.parent
KIRA = str(Path.home() / "opt" / "bin" / "kira3d")
DEMO = Path.home() / ".hermes/skills/3d/kira3d/examples/demo_apartment/plan.json"
WINKEL = Path("/home/otavio/kira3d-jobs/winkel-kelder-2026-10-18/plan.dxf")
FX = HERE / "fixtures"
RESULTS = []


def run(*args):
    p = subprocess.run([KIRA, *map(str, args)], capture_output=True, text=True)
    last = p.stdout.strip().splitlines()[-1] if p.stdout.strip() else "{}"
    return p.returncode, json.loads(last), p


def check(name, cond, detail):
    RESULTS.append({"test": name, "pass": bool(cond), "detail": detail})
    print(("PASS " if cond else "FAIL ") + name + " :: " + str(detail))


def close(a, b, tol=0.01):
    return a is not None and abs(a - b) <= tol


# ---------------------------------------------------------------------------------------------
# Hand calculation for the demo apartment (plan.json, mm). Room rects are wall CENTRELINES.
# living  rect 0..5200 x 0..4200; all 4 walls exterior-run 200 mm (x=5200 run mixes interior 0..3200 and
#         exterior 3200..4200 -> thicker = 200)  => net 5.000 x 4.000
# bedroom rect 5200..8900 x 0..3200; W wall = x=5200 run (200), E/S/N exterior 200 => net 3.500 x 3.000
# height 2.700. Doors h 2.100: D1-entry 0.900 (living), D2-bedroom 0.800 (living+bedroom).
# Windows h 1.400: W1 2.000 + W2 1.200 (living), W3 1.200 (bedroom).
HAND = {
    "living": {"net_floor_area": 5.0 * 4.0,                      # 20.00
               "ceiling_area": 20.0,
               "perimeter": 2 * (5.0 + 4.0),                     # 18.00
               "door_count": 2, "door_width_total": 0.9 + 0.8,  # 1.70
               "skirting_length": 18.0 - 1.7,                   # 16.30
               "gross_wall_area": 18.0 * 2.7,                   # 48.60
               "door_area": 0.9 * 2.1 + 0.8 * 2.1,              # 3.57
               "window_count": 2, "window_area": 2.0 * 1.4 + 1.2 * 1.4,   # 4.48
               "opening_area": 3.57 + 4.48,                     # 8.05
               "net_wall_area": 48.6 - 8.05},                   # 40.55
    "bedroom": {"net_floor_area": 3.5 * 3.0,                     # 10.50
                "ceiling_area": 10.5,
                "perimeter": 2 * (3.5 + 3.0),                    # 13.00
                "door_count": 1, "door_width_total": 0.8,
                "skirting_length": 13.0 - 0.8,                  # 12.20
                "gross_wall_area": 13.0 * 2.7,                  # 35.10
                "door_area": 0.8 * 2.1,                         # 1.68
                "window_count": 1, "window_area": 1.2 * 1.4,    # 1.68
                "opening_area": 1.68 + 1.68,                    # 3.36
                "net_wall_area": 35.1 - 3.36},                  # 31.74
}


def t1_t2(tmp):
    code, res, p = run("takeoff", "--spec", DEMO, "--out", tmp / "demo_qto")
    check("T1.exit", code == 0, f"exit {code}")
    q = json.loads((tmp / "demo_qto/quantities.json").read_text())
    rooms = {r["id"]: r for r in q["rooms"]}
    worst = 0.0
    for rid, exp in HAND.items():
        for n, v in exp.items():
            got = rooms[rid]["quantities"][n]["value"]
            worst = max(worst, abs(got - v))
            check(f"T1.{rid}.{n}", close(got, v), f"tool {got} vs hand {v:.4f}")
        qq = rooms[rid]["quantities"]
        check(f"T1.{rid}.net=gross-openings", abs(qq["net_wall_area"]["value"] -
                                                  (qq["gross_wall_area"]["value"] - qq["door_area"]["value"] -
                                                   qq["window_area"]["value"])) < 1e-9,
              f"{qq['net_wall_area']['value']} = {qq['gross_wall_area']['value']} - {qq['door_area']['value']} - "
              f"{qq['window_area']['value']}")
    check("T1.totals.door_count_unique", q["totals"]["door_count"]["value"] == 2, q["totals"]["door_count"])
    # T2: other routes
    code, res, p = run("room-model", "--spec", DEMO, "--out", tmp / "demo_model", "--no-blender")
    check("T2.room-model still works", code == 0, f"exit {code}")
    for label, spec in (("ifc", tmp / "demo_model/model.ifc"), ("kira-dxf", tmp / "demo_model/plan.dxf"),
                        ("resolved", tmp / "demo_model/resolved.json")):
        c2, r2, _ = run("takeoff", "--spec", spec, "--out", tmp / f"demo_qto_{label}")
        q2 = json.loads((tmp / f"demo_qto_{label}/quantities.json").read_text())
        r2m = {r["id"]: r for r in q2["rooms"]}
        diffs = [(rid, n, r2m[rid]["quantities"][n]["value"], v) for rid, exp in HAND.items() for n, v in exp.items()
                 if not close(r2m[rid]["quantities"][n]["value"], v)]
        check(f"T2.{label}==hand", c2 == 0 and not diffs, f"exit {c2}, mismatches {diffs}")
    return worst


def t3(tmp):
    if not WINKEL.exists():
        check("T3.winkel", False, f"missing {WINKEL}")
        return
    code, res, p = run("takeoff", "--spec", WINKEL, "--out", tmp / "winkel_qto")
    check("T3.exit", code == 0, f"exit {code}")
    q = json.loads((tmp / "winkel_qto/quantities.json").read_text())
    lv = {x["id"]: x for x in q["levels"]}
    w, k = lv["winkel"]["vvo_area"], lv["kelder"]
    check("T3.winkel VVO within 0.5% of 218.60", abs(w - 218.60) / 218.60 <= 0.005, f"{w} m2 ({(w / 218.60 - 1) * 100:+.3f} %)")
    lo, hi = 84.73 * 0.995, 85.06 * 1.005
    check("T3.kelder VVO within 0.5% of 84.73-85.06", lo <= k["vvo_area"] <= hi and lo <= k["vvo_area_incl_thresholds"] <= hi,
          f"excl doorway {k['vvo_area']} / incl doorway {k['vvo_area_incl_thresholds']} m2")
    labels = {"kelder-2": 1.94, "winkel-1": 1.90, "winkel-2": 3.02, "winkel-3": 4.05, "winkel-5": 2.46}
    rooms = {r["id"]: r for r in q["rooms"]}
    for rid, h in labels.items():
        r = rooms[rid]
        g = r["quantities"]["gross_wall_area"]
        wf = r["quantities"]["wall_face_length"]["value"]
        check(f"T3.{rid} height from label", r["height"] == h and "label" in r["height_source"] and
              close(g["value"], wf * h, 0.001), f"h={r['height']} ({r['height_source']}); gross {g['value']} = {wf} x {h}")
    check("T3.kelder-1 unlabelled -> unknown (not guessed)", rooms["kelder-1"]["quantities"]["gross_wall_area"]["value"] is None,
          rooms["kelder-1"]["height_source"])
    check("T3.ambiguities listed", len(q["ambiguities"]) >= 5, f"{len(q['ambiguities'])} listed")
    zs = sum(r["quantities"]["vvo_area"]["value"] for r in q["rooms"] if r["level"] == "winkel")
    check("T3.zones sum to level VVO", abs(zs - w) < 0.005, f"sum zones {zs:.4f} vs level {w}")


def hand_estimate():
    """Independent hand calculation (Decimal) for tests/fixtures (synthetic numbers)."""
    Dd = Decimal
    lines = [
        # floor: qty*(1+10%)*10 + qty*5 + qty*1
        Dd("20") * Dd("1.10") * 10 + Dd("20") * 5 + Dd("20") * 1,          # 340.00
        Dd("10.5") * Dd("1.10") * 10 + Dd("10.5") * 5 + Dd("10.5") * 1,    # 178.50
        # paint: qty*(1+5%)*2.50 + qty*4
        Dd("40.55") * Dd("1.05") * Dd("2.5") + Dd("40.55") * 4,            # 268.64375
        Dd("31.74") * Dd("1.05") * Dd("2.5") + Dd("31.74") * 4,            # 210.2775
        # skirting: qty*(1+10%)*3 + qty*2
        Dd("16.3") * Dd("1.10") * 3 + Dd("16.3") * 2,                      # 86.39
        Dd("12.2") * Dd("1.10") * 3 + Dd("12.2") * 2,                      # 64.66
        Dd("2") * 150,                                                    # 2 unique doors x (100 + 50)
        Dd("3") * 75,                                                     # skip hire 3 days
        Dd("250"),                                                        # clean lump
    ]
    direct = sum(lines)                                   # 1923.47125
    cont = direct * Dd("0.05")                            # 96.1735625
    oh = direct * Dd("0.08")                              # 153.8777
    prof = (direct + cont + oh) * Dd("0.06")              # 130.41135075
    excl = direct + cont + oh + prof                      # 2303.93386325
    btw = excl * Dd("0.21")                               # 483.8261112825
    return {"direct": direct, "contingency": cont, "overhead": oh, "profit": prof, "total_excl_btw": excl,
            "btw": btw, "total_incl_btw": excl + btw}


def t4_t8(tmp):
    pb = FX / "pricebook_TESTFIXTURE.csv"
    sp = FX / "specs_TESTFIXTURE_demo.yaml"
    code, res, p = run("estimate", "--qto", tmp / "demo_qto", "--pricebook", pb, "--specs", sp, "--out", tmp / "demo_est")
    check("T4.exit", code == 0, f"exit {code} {p.stderr[-300:]}")
    est = json.loads((tmp / "demo_est/estimate.json").read_text())
    hand = hand_estimate()
    for k, v in hand.items():
        got = Decimal(est["totals_exact"][k])
        check(f"T4.{k} exact", got == v, f"tool {got} vs hand {v}")
        check(f"T4.{k} to the cent", est["totals_display"][k] == str(v.quantize(Decimal('0.01'))),
              f"{est['totals_display'][k]} vs {v.quantize(Decimal('0.01'))}")
    # T5 missing data -> exit 2, never zero
    import yaml
    s = yaml.safe_load(sp.read_text())
    cases = {}
    s1 = json.loads(json.dumps(s)); s1["rooms"]["*"]["ceiling"] = "NO-SUCH-CODE"; cases["unknown code"] = s1
    s2 = json.loads(json.dumps(s)); s2["rooms"]["*"]["walls"] = "T-BLANK"; cases["blank labour rate"] = s2
    s3 = json.loads(json.dumps(s)); s3["markups"]["btw_pct"] = None; cases["null btw"] = s3
    s4 = json.loads(json.dumps(s)); del s4["markups"]["profit_pct"]; cases["absent profit key"] = s4
    s5 = json.loads(json.dumps(s)); s5["project"]["valid_until"] = ""; cases["no validity date"] = s5
    for name, sx in cases.items():
        f = tmp / f"specs_{name.replace(' ', '_')}.yaml"
        f.write_text(yaml.safe_dump(sx))
        c, r, pp = run("estimate", "--qto", tmp / "demo_qto", "--pricebook", pb, "--specs", f, "--out", tmp / "x")
        check(f"T5.{name} -> exit 2 + list", c == 2 and r.get("ok") is False and (r.get("missing") or r.get("errors")),
              f"exit {c}: {(r.get('missing') or r.get('errors'))[:2]}")
    c, r, _ = run("estimate", "--qto", tmp / "demo_qto", "--pricebook", SK / "templates/pricebook_TEMPLATE.csv",
                  "--specs", sp, "--check")
    check("T5.empty template price book -> exit 2", c == 2 and len(r.get("missing", [])) >= 3, f"exit {c}, {len(r.get('missing', []))} missing")
    c, r, _ = run("estimate", "--qto", tmp / "demo_qto", "--pricebook", pb, "--specs", SK / "templates/specs_TEMPLATE.yaml", "--check")
    check("T5.specs template -> exit 2", c == 2, f"exit {c}: {r.get('missing', [])[:2]}")
    c, r, _ = run("estimate", "--qto", tmp / "winkel_qto", "--pricebook", pb, "--specs", sp, "--check")
    check("T5.unknown wall area (kelder-1, no height) -> exit 2", c == 2 and any("kelder-1" in m for m in r.get("missing", [])),
          [m for m in r.get("missing", []) if "kelder-1" in m][:1])
    # T6 outputs
    import openpyxl
    wb = openpyxl.load_workbook(tmp / "demo_est/estimate.xlsx")
    need = ["Summary", "By room", "By item", "Quantities", "Assumptions"]
    check("T6.xlsx sheets", all(n in wb.sheetnames for n in need), wb.sheetnames)
    import pymupdf
    doc = pymupdf.open(tmp / "demo_est/estimate.pdf")
    txt = "".join(pg.get_text() for pg in doc)
    exp_total = "€ 2.787,76"
    check("T6.pdf renders", doc.page_count >= 1 and doc[0].get_pixmap(dpi=40).width > 0, f"{doc.page_count} pages")
    check("T6.pdf Dutch money + total", exp_total in txt, exp_total)
    check("T6.pdf validity disclaimer + fixture banner", "geldig tot 2026-11-17" in txt and "TEST FIXTURE" in txt, "found")
    check("T6.pdf A4", abs(doc[0].rect.width - 595.27) < 1 and abs(doc[0].rect.height - 841.89) < 1, doc[0].rect)
    # T8 traceability
    bad = [ln["code"] for ln in est["lines"] if ln["surface"] != "extra" and
           not (ln["quantity_name"] and ln["trace"].get("formula") and ln["trace"].get("sources"))]
    manual = [ln["code"] for ln in est["lines"] if ln["surface"] == "extra" and not (ln["trace"].get("note") or ln["trace"].get("sources"))]
    check("T8.trace", not bad and not manual, f"untraced {bad + manual}; e.g. {est['lines'][0]['trace']}")
    # T7 change re-run: widen living by 300 mm (and shift bedroom)
    plan = json.loads(DEMO.read_text())
    plan["rooms"][0]["rect"][2] += 300
    plan["rooms"][1]["rect"][0] += 300
    plan["doors"][1]["at"][0] += 300
    plan["windows"][2]["at"][0] += 300
    plan["rooms"][0].pop("target", None); plan["rooms"][1].pop("target", None)
    f = tmp / "plan_changed.json"
    f.write_text(json.dumps(plan))
    c, r, _ = run("takeoff", "--spec", f, "--out", tmp / "demo_qto")
    d = json.loads((tmp / "demo_qto/qto_diff.json").read_text())
    ch = {(x["room"], x["quantity"]): x for x in d["changes"]}
    check("T7.qto diff", c == 0 and close(ch[("living", "net_floor_area")]["delta"], 0.3 * 4.0, 1e-4),
          f"living net_floor_area delta {ch[('living', 'net_floor_area')]['delta']} (hand 0.3 x 4.0 = 1.2)")
    c, r, _ = run("estimate", "--qto", tmp / "demo_qto", "--pricebook", pb, "--specs", sp, "--out", tmp / "demo_est")
    ed = json.loads((tmp / "demo_est/estimate_diff.json").read_text())
    fl = [x for x in ed["lines"] if x["room"] == "living" and x["code"] == "T-FLOOR"]
    # floor line delta by hand: 1.2 m2 x (1.1 x 10 + 5 + 1) = 20.40
    check("T7.estimate diff", c == 0 and fl and Decimal(fl[0]["delta"]) == Decimal("20.40") and
          (tmp / "demo_est/estimate_diff.md").exists() and any((tmp / "demo_est/history").iterdir()),
          f"living T-FLOOR delta {fl[0]['delta'] if fl else None} (hand 20.40); total delta {ed['totals']['total_incl_btw']['delta']}")


def t9(tmp):
    """Winkel/kelder DXF -> estimate (test fixture prices); kelder-1 walls deliberately unpriced (no height)."""
    if not (tmp / "winkel_qto/quantities.json").exists():
        return
    c, r, p = run("estimate", "--qto", tmp / "winkel_qto", "--pricebook", FX / "pricebook_TESTFIXTURE.csv",
                  "--specs", FX / "specs_TESTFIXTURE_winkel.yaml", "--out", tmp / "winkel_est")
    est = json.loads((tmp / "winkel_est/estimate.json").read_text()) if c == 0 else {"lines": []}
    q = json.loads((tmp / "winkel_qto/quantities.json").read_text())
    nfa = {x["id"]: x["quantities"]["net_floor_area"]["value"] for x in q["rooms"]}
    fl = {ln["room"]: Decimal(ln["total"]) for ln in est["lines"] if ln["code"] == "T-FLOOR"}
    ok_fl = all(fl[k] == Decimal(repr(v)) * Decimal("1.1") * 10 + Decimal(repr(v)) * 6 for k, v in nfa.items())
    check("T9.winkel estimate", c == 0 and ok_fl and not any(ln["room"] == "kelder-1" and ln["code"] == "T-PAINT"
                                                             for ln in est["lines"]),
          f"exit {c}; {len(est['lines'])} lines; floor lines = nfa x 17.00 per room; total {r.get('totals', {}).get('total_incl_btw')}")


def main():
    keep = sys.argv[sys.argv.index("--keep") + 1] if "--keep" in sys.argv else None
    tmp = Path(keep) if keep else Path(tempfile.mkdtemp(prefix="costest_"))
    tmp.mkdir(parents=True, exist_ok=True)
    c, r, _ = run("doctor")
    check("T0.doctor green", c == 0 and r.get("ok"), r)
    t1_t2(tmp)
    t3(tmp)
    t4_t8(tmp)
    t9(tmp)
    n_ok = sum(x["pass"] for x in RESULTS)
    (tmp / "test_results.json").write_text(json.dumps(RESULTS, indent=1, default=str, ensure_ascii=False))
    print(json.dumps({"ok": n_ok == len(RESULTS), "passed": n_ok, "total": len(RESULTS), "dir": str(tmp)}))
    sys.exit(0 if n_ok == len(RESULTS) else 2)


if __name__ == "__main__":
    main()
