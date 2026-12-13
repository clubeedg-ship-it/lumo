#!/usr/bin/env python3
"""kira3d scan-pdf-scale: measure the drawing scale of elevation PDFs from their own vector paths.

  kira3d scan-pdf-scale --elevations OUT/elevations/elevations.json
Each elevation's wall outline is drawn in pure blue (layer E-WALL); its paper size is compared with the model
length/height. PASS when every PDF is vector and within ±0.5 % of its nominal scale. Last stdout line = JSON.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from scanverify.cli import run_cli  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--elevations", required=True)
    a = ap.parse_args()

    def go():
        import ezdxf
        from scanverify.elevations import measure_pdf_scale
        el = json.loads(Path(a.elevations).read_text())
        rows = []
        for e in el:
            m = measure_pdf_scale(Path(e["pdf"]), e["length_mm"], e["height_mm"], e["scale"])
            aud = ezdxf.readfile(e["dxf"]).audit()
            rows.append({"face": e["face"], "pdf": e["pdf"], "nominal": f"1:{e['scale']}", **m, "dxf_audit_errors": len(aud.errors)})
        ok = bool(rows) and all(r.get("within_0_5pct") and r.get("vector") and r["dxf_audit_errors"] == 0 for r in rows)
        worst = max((max(abs(r.get("dev_x_pct", 99)), abs(r.get("dev_y_pct", 99))) for r in rows), default=None)
        return {"ok": ok, "count": len(rows), "worst_dev_pct": worst, "rows": rows}
    run_cli(go)


if __name__ == "__main__":
    main()
