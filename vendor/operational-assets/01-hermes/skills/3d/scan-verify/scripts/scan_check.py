#!/usr/bin/env python3
"""kira3d scan-check: compare a phone scan with the plan -> report, overlay, proposed corrections, wall elevations.

  kira3d scan-check --plan plan.dxf|plan.json --scan scan.{zip,ply,obj,glb,gltf,usdz,json} --out DIR
                    [--level NAME] [--room ID] [--tol-mm 20] [--slice-height 1.0] [--slice-band 0.2]
                    [--search 0.30] [--up auto|y|z|x] [--units-scale K] [--scale-ref LABEL=MM ...|controls.csv]
                    [--controls controls.csv] [--no-elevations] [--elev-scale 50]
  kira3d scan-check --scan bundle.zip --out DIR            # Kira scan bundle: project -> plan via projects.json
Scale refs / controls labels: D07 (dimension id) | FACE_A|FACE_B (wall to wall) | height[:ROOM] | pair:x,y,z;x,y,z
Exit 0 = all checked walls/dimensions PASS, 2 = something FAILs or bad input (read JSON), 1 = tool error.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from scanverify.cli import resolve_project, run_cli  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan")
    ap.add_argument("--scan", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--project")
    ap.add_argument("--projects", help="projects.json (default ~/kira3d-jobs/projects.json)")
    ap.add_argument("--level")
    ap.add_argument("--room")
    ap.add_argument("--tol-mm", type=float, default=20.0)
    ap.add_argument("--slice-height", type=float, default=1.0)
    ap.add_argument("--slice-band", type=float, default=0.20)
    ap.add_argument("--search", type=float, default=0.30)
    ap.add_argument("--up", default="auto")
    ap.add_argument("--units-scale", type=float)
    ap.add_argument("--scale-ref", action="append", default=[])
    ap.add_argument("--controls", action="append", default=[])
    ap.add_argument("--no-elevations", action="store_true")
    ap.add_argument("--elev-scale", type=int, default=50)
    ap.add_argument("--density", type=float, default=700.0)
    a = ap.parse_args()

    def go():
        from scanverify.pipeline import run_check
        from scanverify.scanio import load_bundle, parse_bundle_name
        plan, project, level = a.plan, a.project, a.level
        if not plan:
            if Path(a.scan).suffix.lower() == ".zip":
                import json
                import zipfile
                man = json.loads(zipfile.ZipFile(a.scan).read("manifest.json"))
                project = project or man.get("project") or (parse_bundle_name(a.scan) or {}).get("project")
            if not project:
                raise ValueError("--plan or --project (or a bundle with manifest.project) is required")
            ent = resolve_project(project, a.projects)
            plan = ent["plan"]
            level = level or None
        rep = run_check(plan, a.scan, a.out, level=level, room=a.room, tol_mm=a.tol_mm, slice_h=a.slice_height,
                        slice_band=a.slice_band, search=a.search, up=a.up, units_scale=a.units_scale,
                        scale_refs=a.scale_ref, controls=a.controls, elevations=not a.no_elevations,
                        elev_scale=a.elev_scale, density=a.density, project=project,
                        log=lambda s: print(s, file=sys.stderr))
        out = Path(a.out)
        s = rep["summary"]
        return {"ok": rep["status"] != "FAIL", "status": rep["status"], "level": rep["level"],
                "faces_checked": s["faces_checked"], "faces_fail": s["faces_fail"], "walls_fail": s.get("walls_fail"), "dims_fail": s["dims_fail"],
                "worst_face": s["worst_face"], "scale": {k: rep["scale"].get(k) for k in ("applied_scale", "plan_fit_scale", "true_scale")},
                "registration_inliers": rep["registration"]["stats"]["inlier_frac_3cm"],
                "report": str(out / "report.json"), "report_md": str(out / "report.md"), "overlay": str(out / "overlay.png"),
                "corrections": str(out / "corrections.json"),
                "elevations_pdf": (rep.get("elevations") or {}).get("combined_pdf"), "warnings": rep["warnings"],
                "runtime_s": rep["runtime_s"]}
    run_cli(go)


if __name__ == "__main__":
    main()
