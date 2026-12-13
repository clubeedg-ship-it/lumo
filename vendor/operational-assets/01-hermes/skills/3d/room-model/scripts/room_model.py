#!/usr/bin/env python3
"""room-model: plan spec (JSON/YAML, m or mm) -> parametric shell model.

Outputs in --out: model.ifc (IFC4), model.glb, model.blend, plan.dxf (R2018), plan_2d.png,
resolved.json, build_report.json.  Furniture in the spec is ignored (use furnish-render).

  kira3d room-model --spec plan.json --out out/
  kira3d room-model --spec plan.json --out out/ --render preview --views plan,axo
  kira3d room-model --spec plan.json --out out/ --no-blender      # IFC/DXF/PNG only, ~1 s
Last stdout line = JSON result. Exit 0 ok, 2 spec error (fix JSON), 1 tool error.
"""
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

from kira3d_core.build import build, run_cli  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spec", required=True, help="plan.json / plan.yaml")
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--no-blender", action="store_true", help="skip .blend/.glb (IFC, DXF, 2D PNG only)")
    ap.add_argument("--render", choices=["preview", "draft", "final"], help="optionally render views")
    ap.add_argument("--views", default="plan,axo", help="comma list: plan, axo, eye:<room_id>")
    ap.add_argument("--dxf-unit", default="mm", choices=["mm", "cm", "m"])
    a = ap.parse_args()
    return build(a.spec, a.out, layout=None, furnish=False, preset=a.render,
                 views=[v for v in a.views.split(",") if v], blender=not a.no_blender, dxf_unit=a.dxf_unit)


if __name__ == "__main__":
    run_cli(main)
