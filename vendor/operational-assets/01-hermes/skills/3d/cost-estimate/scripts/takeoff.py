#!/usr/bin/env python3
"""kira3d takeoff: drawing -> quantity takeoff (quantities.json + quantities.csv), every number traceable.

  kira3d takeoff --spec plan.json --out qto/            # Kira3D plan spec (or resolved.json)
  kira3d takeoff --spec model.ifc --out qto/            # IFC (IfcSpace/IfcDoor/IfcWindow/IfcColumn)
  kira3d takeoff --spec plan.dxf  --out qto/ [--overrides overrides.yaml]
        measured DXF (layers outline_BVO/outline_VVO/walls/columns/doors/windows/room_labels) or a
        Kira3D layered DXF (A-AREA ...; imported through plan-import first)

overrides.yaml (all optional, DXF only):  rooms: {kelder-1: {height: 2.20}} | door_height: 2.10 |
  window_height: 1.50 | splitters: [[[x1,y1],[x2,y2]], ...]   (metres, drawing coordinates)
A re-run into the same --out keeps the previous file in qto/history/ and writes qto/qto_diff.json.
Last stdout line = JSON. Exit 0 ok, 2 input invalid, 1 error.
"""
import os
import sys
from pathlib import Path

VENV_PY = Path.home() / "opt" / "kira3d-venv" / "bin" / "python"
try:
    import shapely  # noqa: F401
except ImportError:
    if VENV_PY.exists() and Path(sys.executable).resolve() != VENV_PY.resolve():
        os.execv(str(VENV_PY), [str(VENV_PY)] + sys.argv)
    raise
sys.path.insert(0, str(Path(__file__).resolve().parent))

import argparse  # noqa: E402
import csv  # noqa: E402
import datetime as dt  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402

import yaml  # noqa: E402

from costest.common import QUANTITY_UNITS, InputError, run_cli, sha256  # noqa: E402
from costest.diff import diff_quantities  # noqa: E402

COUNT_UNIQUE = {"door_count": "door", "window_count": "window"}


def totals(data: dict) -> dict:
    out = {}
    names = sorted({n for r in data["rooms"] for n in r["quantities"]})
    for n in names:
        vals = [(r["id"], r["quantities"].get(n, {}).get("value")) for r in data["rooms"] if n in r["quantities"]]
        unknown = [rid for rid, v in vals if v is None]
        s = round(sum(v for _, v in vals if v is not None), 4)
        rec = {"value": s, "unit": QUANTITY_UNITS.get(n, data["rooms"][0]["quantities"][n]["unit"]),
               "formula": f"sum over {len(vals)} rooms"}
        if n in COUNT_UNIQUE:
            kinds = {COUNT_UNIQUE[n]}
            uniq = sorted({o["id"] for o in data["openings"] if o["kind"] in kinds})
            rec = {"value": len(uniq), "unit": "un", "formula": "unique elements (an interior door touches 2 rooms)",
                   "sources": uniq, "sum_over_rooms": s}
        if unknown:
            rec["unknown_in_rooms"] = unknown
            rec["formula"] += f" (EXCLUDES {len(unknown)} rooms with unknown value)"
        out[n] = rec
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spec", required=True, help="plan.json | resolved.json | model.ifc | plan.dxf")
    ap.add_argument("--out", required=True)
    ap.add_argument("--overrides", help="YAML with heights/door_height/window_height/splitters (DXF)")
    a = ap.parse_args()
    src = Path(a.spec).expanduser().resolve()
    if not src.exists():
        raise InputError(f"spec not found: {src}", [str(src)])
    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    ovr = {}
    if a.overrides:
        ovr = yaml.safe_load(Path(a.overrides).read_text()) or {}
        if not isinstance(ovr, dict):
            raise InputError("overrides must be a YAML mapping")
    suf = src.suffix.lower()
    ref = src.name
    if suf == ".ifc":
        from costest.qto_ifc import takeoff_ifc
        data, kind = takeoff_ifc(str(src), ref), "ifc"
    elif suf == ".dxf":
        import ezdxf
        from costest.qto_dxf import is_measured_dxf, takeoff_measured_dxf
        doc = ezdxf.readfile(str(src))
        if is_measured_dxf(doc):
            data, kind = takeoff_measured_dxf(str(src), ovr, ref), "dxf-measured"
        else:
            names = {ly.dxf.name for ly in doc.layers}
            if "A-AREA" not in names:
                raise InputError("DXF has neither outline_VVO (measured plan) nor A-AREA (Kira3D plan) layers",
                                 ["run `kira3d dxf-inspect` and trace/convert the plan first"])
            from costest.qto_plan import KIRA3D_SCRIPTS  # noqa: F401  (sys.path)
            from kira3d_core.dxf_io import dxf_to_spec
            from kira3d_core.spec import resolve, validate
            spec, _ = dxf_to_spec(str(src))
            spec.pop("furniture", None)
            validate(spec)
            from costest.qto_plan import takeoff_resolved
            data, kind = takeoff_resolved(resolve(spec), ref), "dxf-kira3d"
    elif suf in (".json", ".yaml", ".yml"):
        from costest.qto_plan import load_resolved, takeoff_resolved
        data, kind = takeoff_resolved(load_resolved(src), ref), "plan"
    else:
        raise InputError(f"unsupported spec type {suf}", ["use .json/.yaml plan, .ifc or .dxf"])
    res = {"schema": "kira3d/quantities@1",
           "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "source": {"path": str(src), "sha256": sha256(src), "kind": kind, "overrides": ovr or None},
           "units": {"length": "m", "area": "m2", "count": "un"},
           "precision": "quantities rounded to 4 decimals; nothing else is rounded before pricing",
           **data}
    res["totals"] = totals(res)
    qj = out / "quantities.json"
    diff = None
    if qj.exists():
        prev = json.loads(qj.read_text())
        hist = out / "history"
        hist.mkdir(exist_ok=True)
        shutil.copy2(qj, hist / f"quantities_{prev.get('generated', 'prev').replace(':', '')}.json")
        diff = diff_quantities(prev, res)
        (out / "qto_diff.json").write_text(json.dumps(diff, indent=1, ensure_ascii=False))
    qj.write_text(json.dumps(res, indent=1, ensure_ascii=False))
    with open(out / "quantities.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["room", "room_name", "level", "height_m", "quantity", "value", "unit", "formula", "sources"])
        for r in res["rooms"]:
            for n, rec in r["quantities"].items():
                w.writerow([r["id"], r["name"], r["level"], r["height"], n,
                            "" if rec["value"] is None else rec["value"], rec["unit"], rec["formula"],
                            " ".join(rec["sources"])])
        for n, rec in res["totals"].items():
            w.writerow(["TOTAL", "", "", "", n, rec["value"], rec["unit"], rec["formula"], ""])
    short = {r["id"]: {k: r["quantities"][k]["value"] for k in ("net_floor_area", "perimeter", "skirting_length",
                                                                  "gross_wall_area", "net_wall_area") if k in r["quantities"]}
             for r in res["rooms"]}
    for r in res["rooms"]:
        print(f"  {r['id']:<12} h={r['height']}  " + "  ".join(f"{k}={v}" for k, v in short[r["id"]].items()), file=sys.stderr)
    return {"ok": True, "kind": kind, "quantities": str(qj), "csv": str(out / "quantities.csv"),
            "rooms": short, "levels": [{k: lv.get(k) for k in ("id", "bvo_area", "vvo_area", "vvo_area_incl_thresholds")
                                        if k in lv} for lv in res["levels"]],
            "ambiguities": len(res["ambiguities"]), "diff": None if diff is None else
            {"changed": diff["changed"], "n_changes": len(diff["changes"]), "file": str(out / "qto_diff.json")}}


if __name__ == "__main__":
    run_cli(main)
