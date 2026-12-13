#!/usr/bin/env python3
"""furnish-render: plan (+ layout) -> furnished model + headless Cycles CPU renders.

Outputs in --out: model.blend, model.glb, model.ifc (with IfcFurniture/IfcLightFixture), plan.dxf,
plan_2d.png, renders/<view>_<preset>.png, build_report.json (with per-view render seconds).

  kira3d furnish-render --spec plan.json --layout layout.json --out out/ --preset draft
  kira3d furnish-render --spec plan.json --layout layout.json --out out/ --preset final --views plan,axo,eye:living
  kira3d furnish-render --render-only out/model.blend --out out/ --preset final --views axo
Presets (Cycles CPU + OpenImageDenoise): preview 640px/16spp, draft 800px/24spp, final 1280px/48spp + path guiding.
Last stdout line = JSON result. Exit 0 ok, 2 spec error, 1 tool error.
"""
import json
import os
import sys
from pathlib import Path

VENV_PY = Path.home() / "opt" / "kira3d-venv" / "bin" / "python"
try:
    import shapely  # noqa: F401
    import ifcopenshell  # noqa: F401
except ImportError:
    if VENV_PY.exists() and Path(sys.executable).resolve() != VENV_PY.resolve():
        os.execv(str(VENV_PY), [str(VENV_PY)] + sys.argv)
    raise
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "kira3d" / "scripts"))

import argparse  # noqa: E402

from kira3d_core.build import build, render_existing, run_cli  # noqa: E402
from kira3d_core.spec import load_spec  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spec", help="plan.json (may also contain furniture)")
    ap.add_argument("--layout", help="layout.json with a furniture list (overrides same ids in spec)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--preset", default="draft", choices=["none", "preview", "draft", "final"])
    ap.add_argument("--views", help="comma list: plan, axo, eye:<room_id>. Default: spec.render.views or plan,axo")
    ap.add_argument("--render-only", metavar="BLEND", help="re-render an existing model.blend (no rebuild)")
    ap.add_argument("--dxf-unit", default="mm", choices=["mm", "cm", "m"])
    a = ap.parse_args()
    views = [v for v in (a.views or "").split(",") if v]
    if a.render_only:
        if a.preset == "none":
            raise SystemExit("--render-only needs a preset")
        r = render_existing(a.render_only, Path(a.out) / "renders", a.preset, views or None)
        return {"ok": True, "renders": r["renders"],
                "timings": {f"{x['view']}@{x['preset']}": x["seconds"] for x in r["renders"]}}
    if not a.spec:
        ap.error("--spec is required unless --render-only")
    if not views:
        views = load_spec(a.spec, a.layout).get("render", {}).get("views") or ["plan", "axo"]
    rep = build(a.spec, a.out, layout=a.layout, furnish=True, preset=None if a.preset == "none" else a.preset,
                views=views, dxf_unit=a.dxf_unit)
    print(json.dumps(rep["timings"]), file=sys.stderr)
    return rep


if __name__ == "__main__":
    run_cli(main)
