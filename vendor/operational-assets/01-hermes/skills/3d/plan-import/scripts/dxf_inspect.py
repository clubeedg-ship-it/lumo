#!/usr/bin/env python3
"""dxf_inspect: summarise an unknown DXF so the agent can map its layers (and see it).

  kira3d dxf-inspect --dxf in.dxf --out out/       # out/dxf_inspect.json + out/dxf_preview.png
Prints layers x entity types, $INSUNITS, extents, texts (first 200), closed polylines (first 200).
Last stdout line = JSON summary. Exit 0 ok, 1 error.
"""
import json
import math
import os
import sys
from pathlib import Path

VENV_PY = Path.home() / "opt" / "kira3d-venv" / "bin" / "python"
try:
    import ezdxf
except ImportError:
    if VENV_PY.exists() and Path(sys.executable).resolve() != VENV_PY.resolve():
        os.execv(str(VENV_PY), [str(VENV_PY)] + sys.argv)
    raise
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "kira3d" / "scripts"))

import argparse  # noqa: E402

from PIL import Image, ImageDraw  # noqa: E402

from kira3d_core.build import run_cli  # noqa: E402
from kira3d_core.dxf_io import inspect_dxf  # noqa: E402

PALETTE = [(30, 30, 30), (200, 40, 40), (40, 120, 40), (40, 80, 200), (180, 120, 0), (140, 40, 160), (0, 140, 140),
           (120, 120, 120)]


def preview(path, png, size=1400):
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()
    segs, arcs = [], []
    layers = sorted({e.dxf.layer for e in msp})
    col = {lay: PALETTE[i % len(PALETTE)] for i, lay in enumerate(layers)}
    for e in msp:
        t = e.dxftype()
        try:
            if t == "LINE":
                segs.append((e.dxf.layer, (e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)))
            elif t == "LWPOLYLINE":
                pts = [tuple(p) for p in e.get_points("xy")]
                if e.closed:
                    pts.append(pts[0])
                segs += [(e.dxf.layer, a, b) for a, b in zip(pts, pts[1:])]
            elif t in ("ARC", "CIRCLE"):
                a0 = e.dxf.start_angle if t == "ARC" else 0
                a1 = e.dxf.end_angle if t == "ARC" else 360
                if a1 < a0:
                    a1 += 360
                n = 24
                c, r = e.dxf.center, e.dxf.radius
                pts = [(c.x + r * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
                        c.y + r * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]
                segs += [(e.dxf.layer, a, b) for a, b in zip(pts, pts[1:])]
        except Exception:  # noqa: BLE001
            continue
    if not segs:
        return None
    xs = [p[0] for s in segs for p in s[1:]]
    ys = [p[1] for s in segs for p in s[1:]]
    w, h = max(xs) - min(xs) or 1, max(ys) - min(ys) or 1
    sc = (size - 80) / max(w, h)
    W, H = int(w * sc) + 80, int(h * sc) + 80 + 20 * len(layers)
    img = Image.new("RGB", (W, H), "white")
    dr = ImageDraw.Draw(img)
    for lay, a, b in segs:
        dr.line([(40 + (a[0] - min(xs)) * sc, H - 40 - 20 * len(layers) - (a[1] - min(ys)) * sc),
                 (40 + (b[0] - min(xs)) * sc, H - 40 - 20 * len(layers) - (b[1] - min(ys)) * sc)], fill=col[lay], width=2)
    for i, lay in enumerate(layers):
        dr.rectangle([10, H - 20 * (i + 1) - 5, 24, H - 20 * (i + 1) + 5], fill=col[lay])
        dr.text((30, H - 20 * (i + 1) - 6), lay, fill=(0, 0, 0))
    img.save(png)
    return png


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dxf", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    info = inspect_dxf(a.dxf)
    (out / "dxf_inspect.json").write_text(json.dumps(info, indent=2))
    png = preview(a.dxf, str(out / "dxf_preview.png"))
    for lay, types in sorted(info["layers"].items()):
        print(f"layer {lay:<16} {types}")
    return {"ok": True, "insunits": info["insunits"], "extents": info["extents"], "layers": info["layers"],
            "n_texts": len(info["texts"]), "n_closed_polylines": len(info["closed_polylines"]),
            "report": str(out / "dxf_inspect.json"), "preview_png": png}


if __name__ == "__main__":
    run_cli(main)
