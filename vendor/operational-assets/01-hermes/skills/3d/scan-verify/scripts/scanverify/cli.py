"""CLI helpers: kira3d contract (last stdout line = JSON; exit 0 ok, 2 check failed / bad input, 1 error)."""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

PROJECTS_DEFAULT = Path.home() / "kira3d-jobs" / "projects.json"


def run_cli(fn):
    from .pipeline import CheckError
    from .planmodel import PlanError
    from .scanio import ScanError
    try:
        res = fn()
        res.setdefault("ok", True)
        print(json.dumps(res, default=str))
        sys.exit(0 if res["ok"] else 2)
    except (CheckError, PlanError, ScanError, FileNotFoundError, ValueError) as e:
        print(f"INPUT ERROR: {e}", file=sys.stderr)
        print(json.dumps({"ok": False, "kind": "input_error", "errors": str(e).splitlines()}))
        sys.exit(2)
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        print(json.dumps({"ok": False, "kind": "error", "errors": [f"{type(e).__name__}: {e}"]}))
        sys.exit(1)


def resolve_project(project: str, projects_path=None) -> dict:
    p = Path(projects_path or PROJECTS_DEFAULT)
    if not p.exists():
        raise FileNotFoundError(f"projects map {p} not found")
    m = json.loads(p.read_text())
    projs = m.get("projects", m)
    ent = projs.get(project)
    if ent is None:
        low = {k.lower(): v for k, v in projs.items() if isinstance(v, (str, dict))}
        ent = low.get(project.lower())
    if ent is None:
        raise ValueError(f"project {project!r} not in {p}; known: {sorted(k for k in projs if not k.startswith('_'))}")
    if isinstance(ent, str):
        ent = {"plan": ent}
    return ent
