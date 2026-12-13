"""Build orchestration shared by the room-model and furnish-render skills, plus the CLI contract.

CLI contract (all Kira3D scripts):
  * last stdout line is one JSON object: {"ok": bool, ...}
  * exit 0 = ok, 2 = spec/check failed (fix the JSON and rerun), 1 = tool/runtime error
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import traceback
from pathlib import Path

from . import BLENDER_BIN, BLENDER_SCRIPT, VERSION
from .spec import SpecError, load_spec, resolve, summary_lines


class CheckFailed(Exception):
    """Numeric gate failed (exit 2)."""

    def __init__(self, msg, payload=None):
        super().__init__(msg)
        self.payload = payload or {}


def run_cli(fn):
    """Wrap a main() returning a result dict; enforce the JSON-last-line + exit-code contract."""
    try:
        res = fn()
        res.setdefault("ok", True)
        print(json.dumps(res, default=str))
        sys.exit(0 if res["ok"] else 2)
    except SpecError as e:
        print(f"SPEC ERROR: {e}", file=sys.stderr)
        print(json.dumps({"ok": False, "kind": "spec_error", "errors": str(e).splitlines()}))
        sys.exit(2)
    except CheckFailed as e:
        print(json.dumps({"ok": False, "kind": "check_failed", "errors": [str(e)], **e.payload}, default=str))
        sys.exit(2)
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        print(json.dumps({"ok": False, "kind": "error", "errors": [f"{type(e).__name__}: {e}"]}))
        sys.exit(1)


def run_blender(args: list[str], log_path: Path, timeout: int = 7200) -> dict:
    cmd = [BLENDER_BIN, "-b"] + args
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(f"$ {' '.join(cmd)}\n\n{p.stdout}\n--- stderr ---\n{p.stderr}")
    result = None
    for line in p.stdout.splitlines():
        if line.startswith("KIRA3D_RESULT "):
            result = json.loads(line[len("KIRA3D_RESULT "):])
    if p.returncode != 0 or not result or not result.get("ok"):
        err = (result or {}).get("error") or f"blender exit {p.returncode}; see {log_path}"
        raise RuntimeError(f"Blender step failed: {err}")
    result["wall_seconds"] = round(time.time() - t0, 1)
    return result


def build(spec_path, out_dir, layout=None, furnish=True, preset=None, views=None, blender=True,
          dxf_unit="mm") -> dict:
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    spec = load_spec(spec_path, layout)
    if not furnish:
        spec = dict(spec)
        spec["furniture"] = []
    res = resolve(spec)
    (out / "spec.resolved-input.json").write_text(json.dumps(spec, indent=2))
    (out / "resolved.json").write_text(json.dumps(res, indent=1))
    for line in summary_lines(res):
        print(line)
    outputs = {"resolved": str(out / "resolved.json")}
    timings = {}

    from .ifc_export import export_ifc
    t = time.time()
    counts = export_ifc(res, str(out / "model.ifc"))
    timings["ifc_s"] = round(time.time() - t, 2)
    outputs["ifc"] = str(out / "model.ifc")
    expected = {k: v for k, v in res["counts"].items()}
    for k, v in expected.items():
        if counts.get(k) != v:
            raise RuntimeError(f"IFC count mismatch {k}: wrote {counts.get(k)} expected {v}")

    from .dxf_io import spec_to_dxf
    t = time.time()
    dxf_counts = spec_to_dxf(res, str(out / "plan.dxf"), unit=dxf_unit)
    timings["dxf_s"] = round(time.time() - t, 2)
    outputs["dxf"] = str(out / "plan.dxf")

    from .plan2d import draw_plan
    draw_plan(res, str(out / "plan_2d.png"))
    outputs["plan_2d_png"] = str(out / "plan_2d.png")

    blender_res = None
    if blender:
        args = ["--python", str(BLENDER_SCRIPT), "--", "--resolved", str(out / "resolved.json"),
                "--out", str(out / "renders"), "--blend", str(out / "model.blend"), "--glb", str(out / "model.glb")]
        if furnish:
            args.append("--furnish")
        if preset:
            args += ["--render", preset]
            if views:
                args += ["--views", ",".join(views)]
        blender_res = run_blender(args, out / "logs" / "blender_build.log")
        outputs["blend"] = str(out / "model.blend")
        outputs["glb"] = str(out / "model.glb")
        outputs["renders"] = [r["file"] for r in blender_res.get("renders", [])]
        timings["blender_build_s"] = blender_res.get("build_seconds")
        timings["renders"] = {f"{r['view']}@{r['preset']}": r["seconds"] for r in blender_res.get("renders", [])}
    timings["total_s"] = round(time.time() - t0, 1)
    report = {"ok": True, "kira3d_version": VERSION, "name": res["name"], "out_dir": str(out),
              "counts": counts, "dxf_counts": dxf_counts, "furnished": furnish,
              "rooms": [{k: r[k] for k in ("id", "name", "net_width", "net_depth", "net_area")} for r in res["rooms"]],
              "outputs": outputs, "timings": timings,
              "render_details": (blender_res or {}).get("renders", [])}
    (out / "build_report.json").write_text(json.dumps(report, indent=2))
    report["report"] = str(out / "build_report.json")
    return report


def render_existing(blend_path, out_dir, preset, views) -> dict:
    out = Path(out_dir).resolve()
    args = [str(blend_path), "--python", str(BLENDER_SCRIPT), "--", "--render-only", "--out", str(out),
            "--render", preset]
    if views:
        args += ["--views", ",".join(views)]
    r = run_blender(args, out / f"blender_render_{preset}.log")
    return r
