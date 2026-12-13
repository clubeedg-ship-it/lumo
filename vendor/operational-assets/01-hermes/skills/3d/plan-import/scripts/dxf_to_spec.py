#!/usr/bin/env python3
"""plan-import: DXF floor plan -> Kira3D spec (plan.json [+ layout.json]).

  kira3d dxf-import --dxf plan.dxf --out out/                 # writes out/plan.json, out/layout.json, import_report.json
  kira3d dxf-import --dxf plan.dxf --out out/ --units mm --layer-rooms ROOMS --layer-doors DOORS
  kira3d dxf-import --dxf plan.dxf --out out/ --reference original_plan.json --reference-layout original_layout.json
       (round-trip check: compares the imported spec with the original; FAIL -> exit 2)

Layer convention: see ~/.hermes/skills/3d/plan-import/SKILL.md. Run dxf_inspect.py first on foreign DXFs.
Last stdout line = JSON. Exit 0 ok, 2 import/round-trip check failed, 1 error.
"""
import json
import os
import sys
from pathlib import Path

VENV_PY = Path.home() / "opt" / "kira3d-venv" / "bin" / "python"
try:
    import shapely  # noqa: F401
    import ezdxf  # noqa: F401
except ImportError:
    if VENV_PY.exists() and Path(sys.executable).resolve() != VENV_PY.resolve():
        os.execv(str(VENV_PY), [str(VENV_PY)] + sys.argv)
    raise
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "kira3d" / "scripts"))

import argparse  # noqa: E402

from kira3d_core.build import CheckFailed, run_cli  # noqa: E402
from kira3d_core.dxf_io import dxf_to_spec  # noqa: E402
from kira3d_core.spec import load_spec, resolve, validate  # noqa: E402


def compare(ref, imp, tol=0.002):
    """Compare two resolved models: rooms, openings, furniture (ids + geometry)."""
    diffs = []
    rr = {r["id"]: r for r in ref["rooms"]}
    ri = {r["id"]: r for r in imp["rooms"]}
    if set(rr) != set(ri):
        diffs.append(f"room ids differ: {sorted(rr)} vs {sorted(ri)}")
    for k in set(rr) & set(ri):
        for f in ("net_width", "net_depth", "net_area"):
            if abs(rr[k][f] - ri[k][f]) > tol:
                diffs.append(f"room {k} {f}: {rr[k][f]} vs {ri[k][f]}")
    if len(ref["walls"]) != len(imp["walls"]):
        diffs.append(f"wall count {len(ref['walls'])} vs {len(imp['walls'])}")
    orr = {o["id"]: o for o in ref["openings"]}
    oi = {o["id"]: o for o in imp["openings"]}
    if set(orr) != set(oi):
        diffs.append(f"opening ids differ: {sorted(orr)} vs {sorted(oi)}")
    for k in set(orr) & set(oi):
        a, b = orr[k], oi[k]
        for f in ("width", "height", "z0"):
            if abs(a[f] - b[f]) > tol:
                diffs.append(f"opening {k} {f}: {a[f]} vs {b[f]}")
        if max(abs(a["center"][0] - b["center"][0]), abs(a["center"][1] - b["center"][1])) > tol:
            diffs.append(f"opening {k} centre {a['center']} vs {b['center']}")
        if a["kind"] == "door" and (a["opens_into"] != b["opens_into"] or a["hinge"] != b["hinge"]):
            diffs.append(f"door {k} swing {a['opens_into']}/{a['hinge']} vs {b['opens_into']}/{b['hinge']}")
    fr = {f["id"]: f for f in ref["furniture"]}
    fi = {f["id"]: f for f in imp["furniture"]}
    if set(fr) != set(fi):
        diffs.append(f"furniture ids differ: missing {sorted(set(fr) - set(fi))} extra {sorted(set(fi) - set(fr))}")
    for k in set(fr) & set(fi):
        a, b = fr[k], fi[k]
        if a["type"] != b["type"]:
            diffs.append(f"furniture {k} type {a['type']} vs {b['type']}")
        if max(abs(x - y) for x, y in zip(a["center"] + a["size"], b["center"] + b["size"])) > tol:
            diffs.append(f"furniture {k} centre/size {a['center']}{a['size']} vs {b['center']}{b['size']}")
        if abs(((a["facing_deg"] - b["facing_deg"] + 180) % 360) - 180) > 0.5:
            diffs.append(f"furniture {k} facing {a['facing_deg']} vs {b['facing_deg']}")
        if abs(a["z0"] - b["z0"]) > tol:
            diffs.append(f"furniture {k} z0 {a['z0']} vs {b['z0']}")
    return diffs


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dxf", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--units", choices=["mm", "cm", "m"], help="override $INSUNITS")
    ap.add_argument("--name")
    for key, default in (("rooms", "A-AREA"), ("room-labels", "A-AREA-IDEN"), ("doors", "A-DOOR"),
                         ("door-labels", "A-DOOR-IDEN"), ("windows", "A-GLAZ"), ("window-labels", "A-GLAZ-IDEN"),
                         ("furniture", "A-FURN"), ("furniture-labels", "A-FURN-IDEN")):
        ap.add_argument(f"--layer-{key}", default=default)
    ap.add_argument("--wall-height", type=float, help="metres (if the DXF has no KIRA3D meta)")
    ap.add_argument("--exterior-wall", type=float, help="exterior wall thickness, metres")
    ap.add_argument("--interior-wall", type=float, help="interior wall thickness, metres")
    ap.add_argument("--reference", help="original plan.json for a round-trip comparison")
    ap.add_argument("--reference-layout")
    a = ap.parse_args()
    layers = {"rooms": a.layer_rooms, "room_labels": a.layer_room_labels, "doors": a.layer_doors,
              "door_labels": a.layer_door_labels, "windows": a.layer_windows, "window_labels": a.layer_window_labels,
              "furniture": a.layer_furniture, "furniture_labels": a.layer_furniture_labels}
    defaults = {}
    if a.wall_height:
        defaults["wall_height"] = a.wall_height
    if a.exterior_wall:
        defaults["exterior_wall_thickness"] = a.exterior_wall
    if a.interior_wall:
        defaults["interior_wall_thickness"] = a.interior_wall
    spec, rep = dxf_to_spec(a.dxf, units=a.units, layers=layers, defaults=defaults or None, name=a.name)
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    furniture = spec.pop("furniture")
    validate(spec)
    (out / "plan.json").write_text(json.dumps(spec, indent=2))
    (out / "layout.json").write_text(json.dumps({"schema": "kira3d/layout@1", "units": "m", "furniture": furniture},
                                                indent=2))
    imp = resolve(load_spec(out / "plan.json", out / "layout.json"))
    rep["resolved"] = {"rooms": [{k: r[k] for k in ("id", "net_width", "net_depth", "net_area")} for r in imp["rooms"]],
                       "counts": imp["counts"]}
    rep["outputs"] = {"plan": str(out / "plan.json"), "layout": str(out / "layout.json")}
    ok = True
    if a.reference:
        ref = resolve(load_spec(a.reference, a.reference_layout))
        diffs = compare(ref, imp)
        rep["roundtrip"] = {"reference": a.reference, "differences": diffs, "equal": not diffs}
        ok = not diffs
    (out / "import_report.json").write_text(json.dumps(rep, indent=2))
    rep["report"] = str(out / "import_report.json")
    rep["ok"] = ok
    if not ok:
        raise CheckFailed("round-trip differences found", {"differences": rep["roundtrip"]["differences"],
                                                           "report": rep["report"]})
    return rep


if __name__ == "__main__":
    run_cli(main)
