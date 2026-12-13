#!/usr/bin/env python3
"""kira3d doctor: install receipt + self-test (versions, paths, CPU flags, optional Cycles render test).

  kira3d doctor                 # versions + import checks (~3 s)
  kira3d doctor --render-test   # + tiny Cycles CPU render with OIDN (~30-60 s on the i5-750)
Last stdout line = JSON. Exit 0 ok, 1 something missing.
"""
import importlib.metadata as md
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HOME = Path.home()
BLENDER = HOME / "opt" / "bin" / "kira-blender"


def sh(cmd, timeout=120):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout + p.stderr


def main():
    render_test = "--render-test" in sys.argv
    r = {"ok": True, "host": platform.node(), "python": sys.version.split()[0], "python_exe": sys.executable,
         "paths": {"blender_dir": str((HOME / "opt" / "blender").resolve()), "blender_wrapper": str(BLENDER),
                   "syslibs": str(HOME / "opt" / "blender-syslibs"), "venv": str(HOME / "opt" / "kira3d-venv"),
                   "skills": str(HOME / ".hermes" / "skills" / "3d"), "cli": str(HOME / "opt" / "bin" / "kira3d")},
         "libs": {}, "problems": []}
    for k in ("numpy", "ifcopenshell", "trimesh", "ezdxf", "shapely", "jsonschema", "pyyaml", "pillow", "pygltflib", "pymupdf"):
        try:
            r["libs"][k] = md.version(k)
        except md.PackageNotFoundError:
            r["libs"][k] = None
            r["problems"].append(f"missing python lib {k}")
    try:
        import ifcopenshell.geom  # noqa: F401  (C++ kernel: proves no-AVX compatibility)
        import shapely.geometry as g
        assert g.box(0, 0, 1, 1).area == 1
    except Exception as e:  # noqa: BLE001
        r["problems"].append(f"native import failed: {e}")
    try:  # 3d/scan-verify: own modules + PyMuPDF native lib (no-AVX check) + a tiny vector PDF
        sys.path.insert(0, str(HOME / ".hermes" / "skills" / "3d" / "scan-verify" / "scripts"))
        import pymupdf
        from scanverify import analyze, correct, elevations, pipeline, planmodel, scanio, synth  # noqa: F401
        _d = pymupdf.open()
        _d.new_page().draw_rect(pymupdf.Rect(10, 10, 50, 50))
        assert len(_d[0].get_drawings()) == 1
        r["scan_verify"] = "ok"
    except Exception as e:  # noqa: BLE001
        r["problems"].append(f"scan-verify self-check failed: {e}")
    flags = set()
    try:
        for line in open("/proc/cpuinfo"):
            if line.startswith("flags"):
                flags = set(line.split(":")[1].split())
                break
        r["cpu"] = {"model": next((ln.split(":")[1].strip() for ln in open("/proc/cpuinfo") if ln.startswith("model name")), "?"),
                    "cores": os.cpu_count(), "sse4_2": "sse4_2" in flags, "avx": "avx" in flags, "avx2": "avx2" in flags}
    except OSError:
        pass
    code, out = sh([str(BLENDER), "-b", "--python-expr",
                    "import bpy,sys;print('KV',bpy.app.version_string,'|',sys.version.split()[0])"])
    kv = [ln for ln in out.splitlines() if ln.startswith("KV ")]
    if code == 0 and kv:
        bv, bpy_py = kv[0][3:].split("|")
        r["blender"] = bv.strip()
        r["blender_python"] = bpy_py.strip()
    else:
        r["problems"].append("blender failed to start: " + out[-400:])
    try:
        r["gpu_devices"] = "none required (Cycles device=CPU)"
    except Exception:  # noqa: BLE001
        pass
    if render_test and "blender" in r:
        td = tempfile.mkdtemp(prefix="kira3d_doctor_")
        expr = ("import bpy,time;s=bpy.context.scene;bpy.ops.mesh.primitive_monkey_add();"
                "bpy.ops.object.camera_add(location=(0,-4,1),rotation=(1.4,0,0));s.camera=bpy.context.object;"
                "bpy.ops.object.light_add(type='SUN');s.render.engine='CYCLES';s.cycles.device='CPU';"
                "s.cycles.samples=16;s.cycles.use_denoising=True;s.cycles.denoiser='OPENIMAGEDENOISE';"
                "s.cycles.use_guiding=True;s.render.resolution_x=320;s.render.resolution_y=240;"
                f"s.render.filepath='{td}/t.png';t=time.time();bpy.ops.render.render(write_still=True);"
                "print('RT',round(time.time()-t,1))")
        t0 = time.time()
        code, out = sh([str(BLENDER), "-b", "--python-expr", expr], timeout=600)
        rt = [ln for ln in out.splitlines() if ln.startswith("RT ")]
        ok = code == 0 and rt and Path(td, "t.png").exists()
        r["render_test"] = {"ok": bool(ok), "engine": "CYCLES CPU + OIDN + path guiding", "render_s": float(rt[0][3:]) if rt else None,
                            "wall_s": round(time.time() - t0, 1), "png": str(Path(td, "t.png"))}
        if not ok:
            r["problems"].append("render test failed: " + out[-600:])
    r["ok"] = not r["problems"]
    print(json.dumps(r, indent=2))
    print(json.dumps({"ok": r["ok"], "blender": r.get("blender"), "problems": r["problems"]}))
    sys.exit(0 if r["ok"] else 1)


if __name__ == "__main__":
    main()
