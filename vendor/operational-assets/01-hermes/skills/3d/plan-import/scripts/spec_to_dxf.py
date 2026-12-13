#!/usr/bin/env python3
"""spec_to_dxf: write a Kira3D spec as a layered DXF R2018 plan (the format plan-import reads back).

  kira3d dxf-export --spec plan.json [--layout layout.json] --out plan.dxf [--unit mm|cm|m]
Last stdout line = JSON. Exit 0 ok, 2 spec error, 1 error.
"""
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

import ezdxf  # noqa: E402,F811

from kira3d_core.build import run_cli  # noqa: E402
from kira3d_core.dxf_io import spec_to_dxf  # noqa: E402
from kira3d_core.spec import load_spec, resolve  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spec", required=True)
    ap.add_argument("--layout")
    ap.add_argument("--out", required=True, help="output .dxf path")
    ap.add_argument("--unit", default="mm", choices=["mm", "cm", "m"])
    a = ap.parse_args()
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    res = resolve(load_spec(a.spec, a.layout))
    n = spec_to_dxf(res, a.out, unit=a.unit)
    doc = ezdxf.readfile(a.out)
    aud = doc.audit()
    return {"ok": len(aud.errors) == 0, "dxf": str(Path(a.out).resolve()), "version": doc.dxfversion,
            "unit": a.unit, "entities": n, "audit_errors": len(aud.errors)}


if __name__ == "__main__":
    run_cli(main)
