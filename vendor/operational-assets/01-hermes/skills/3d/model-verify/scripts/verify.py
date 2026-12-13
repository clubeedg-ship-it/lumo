#!/usr/bin/env python3
"""model-verify: check a built model against its spec. Machine-readable PASS/FAIL report.

  kira3d verify --spec plan.json --layout layout.json --model-dir out/ --out out/verify/
  kira3d verify ... --render none            # numeric gates only (~5 s)
  kira3d verify ... --questions vq.json      # attach the agent's vision Q&A (advisory, max 3 loops)

Hard gates (FAIL -> exit 2): spec resolves; room targets; IFC opens + ifcopenshell.validate clean;
IFC entity counts; IfcSpace/IfcWall/IfcDoor/IfcWindow/furniture geometry within 1 cm of spec;
GLB loads in trimesh with matching bounds; no furniture-wall / furniture-furniture clash, furniture
inside its room, door swing + approach zones clear.
Advisory (warn): items blocking windows, front clearances, floating table lamps, vision answers "no".
Outputs: verify_report.json, plan_check.png (2D, clashes in red), renders/*_preview.png (visual check).
Last stdout line = JSON {ok, status, failures, warnings, report}. Exit 0 PASS, 2 FAIL, 1 error.
"""
import json
import os
import sys
import time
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

from kira3d_core.build import render_existing, run_cli  # noqa: E402
from kira3d_core.checks import Report, check_clashes, check_glb, check_ifc, check_targets  # noqa: E402
from kira3d_core.plan2d import draw_plan  # noqa: E402
from kira3d_core.spec import SpecError, load_spec, resolve  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spec", required=True)
    ap.add_argument("--layout")
    ap.add_argument("--model-dir", help="dir with model.ifc / model.glb / model.blend (default: --out/..)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--render", default="preview", choices=["none", "preview", "draft"],
                    help="render plan+axo from model.blend for visual inspection")
    ap.add_argument("--views", default="plan,axo")
    ap.add_argument("--questions", help="JSON list [{q, answer: yes|no, note}] from the agent's vision check")
    ap.add_argument("--no-clash", "--shell", dest="shell", action="store_true",
                    help="shell-only model (room-model output): ignore furniture. Auto-on if build_report says furnished=false")
    a = ap.parse_args()
    t0 = time.time()
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    md = Path(a.model_dir).resolve() if a.model_dir else out.parent
    R = Report()
    br = md / "build_report.json"
    if not a.shell and br.exists():
        try:
            if json.loads(br.read_text()).get("furnished") is False:
                a.shell = True
                R.skip("mode.shell", "build_report.json says furnished=false -> furniture ignored (shell check)")
        except Exception:  # noqa: BLE001
            pass
    try:
        spec = load_spec(a.spec, a.layout)
        if a.shell:
            spec["furniture"] = []
        res = resolve(spec)
        R.add("spec.resolve", True, f"spec valid: {len(res['rooms'])} rooms, {len(res['walls'])} walls, "
                                    f"{len(res['openings'])} openings, {len(res['furniture'])} furniture")
    except SpecError as e:
        R.add("spec.resolve", False, f"spec invalid: {e}")
        rep = {"ok": False, "status": "FAIL", "checks": R.checks, "failures": [str(e)], "warnings": []}
        (out / "verify_report.json").write_text(json.dumps(rep, indent=2))
        rep["report"] = str(out / "verify_report.json")
        return rep
    check_targets(res, R)
    furn_in_model = None
    try:
        counts = check_ifc(res, md / "model.ifc", R)
        furn_in_model = counts.get("IfcFurniture", 0) + counts.get("IfcLightFixture", 0) if counts else None
    except Exception as e:  # noqa: BLE001
        R.add("ifc.open", False, f"IFC check crashed: {type(e).__name__}: {e}")
    glb = None
    try:
        glb = check_glb(res, md / "model.glb", R)
    except Exception as e:  # noqa: BLE001
        R.add("glb.load", False, f"GLB load failed: {type(e).__name__}: {e}")
    hl = {}
    if not res["furniture"]:
        R.skip("clash.summary", "no furniture to check (shell model or empty layout)")
    else:
        hl = check_clashes(res, R)
    draw_plan(res, str(out / "plan_check.png"), highlights=hl, title=f"{res['name']} — verify")
    images = {"plan_check": str(out / "plan_check.png")}
    render_timing = {}
    if a.render != "none":
        blend = md / "model.blend"
        if blend.exists():
            try:
                r = render_existing(blend, out / "renders", a.render, [v for v in a.views.split(",") if v])
                for x in r["renders"]:
                    images[f"{x['view']}_{x['preset']}"] = x["file"]
                    render_timing[f"{x['view']}@{x['preset']}"] = x["seconds"]
                R.add("render.visual", True, f"rendered {len(r['renders'])} view(s) for visual inspection",
                      severity="warn")
            except Exception as e:  # noqa: BLE001
                R.add("render.visual", False, f"render failed: {e}", severity="warn")
        else:
            R.skip("render.visual", f"no {blend}")
    qa = []
    if a.questions:
        qa = json.loads(Path(a.questions).read_text())
        for i, q in enumerate(qa):
            ans = str(q.get("answer", "")).lower()
            R.add(f"vision.q{i + 1}", ans == "yes", f"{q.get('q')} -> {ans or 'unanswered'} {q.get('note', '')}",
                  severity="warn")
    fails = [c for c in R.checks if c["status"] == "fail"]
    warns = [c for c in R.checks if c["status"] == "warn"]
    status = "PASS" if not fails else "FAIL"
    rep = {"ok": not fails, "status": status, "name": res["name"], "model_dir": str(md),
           "summary": {"checks": len(R.checks), "pass": sum(c["status"] == "pass" for c in R.checks),
                       "fail": len(fails), "warn": len(warns), "skip": sum(c["status"] == "skip" for c in R.checks)},
           "failures": [c["detail"] for c in fails], "warnings": [c["detail"] for c in warns],
           "expected_counts": res["counts"], "furniture_in_ifc": furn_in_model, "glb": glb,
           "images": images, "render_seconds": render_timing, "vision_questions": qa,
           "next_step": ("Look at images (plan_check + renders). Write 3-6 yes/no questions from the brief, answer them "
                         "from the images, pass with --questions. Fix JSON on any failure; max 3 loops, then escalate."),
           "checks": R.checks, "seconds": round(time.time() - t0, 1)}
    (out / "verify_report.json").write_text(json.dumps(rep, indent=2, default=str))
    rep_short = {k: rep[k] for k in ("ok", "status", "summary", "failures", "warnings", "images", "render_seconds")}
    rep_short["report"] = str(out / "verify_report.json")
    for c in R.checks:
        print(f"[{c['status'].upper():4}] {c['id']}: {c['detail']}")
    return rep_short


if __name__ == "__main__":
    run_cli(main)
