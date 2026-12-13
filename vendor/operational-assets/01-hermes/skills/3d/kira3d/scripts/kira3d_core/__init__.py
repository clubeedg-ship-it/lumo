"""Kira3D core library (spec resolution, IFC/DXF I/O, plan drawing, checks)."""
import os
from pathlib import Path

CORE_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = CORE_DIR.parent
BLENDER_SCRIPT = SCRIPTS_DIR / "blender" / "build_scene.py"
BLENDER_BIN = os.environ.get("KIRA3D_BLENDER", str(Path.home() / "opt" / "bin" / "kira-blender"))
VERSION = "1.0.0"
