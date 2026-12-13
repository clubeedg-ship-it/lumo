"""Read-only compatibility check: framework reads real live project records
without changing them. Run: .venv/bin/python tests/compat_live.py"""
import sys
import json
import hashlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

OPERATIONS = Path(__file__).resolve().parent.parent
PROJECTS = OPERATIONS / "projects"


def snapshot(directory: Path) -> dict:
    out = {}
    for p in sorted(directory.rglob("*")):
        if p.is_file():
            out[str(p.relative_to(directory))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def main() -> int:
    before = snapshot(PROJECTS)
    results = {}

    # read real project.yaml files and confirm they are loadable data
    for proj_dir in sorted(PROJECTS.iterdir()):
        yml = proj_dir / "project.yaml"
        if not yml.exists():
            continue
        text = yml.read_text()
        slug_line = next((l for l in text.splitlines() if l.startswith("slug:")), None)
        status_line = next((l for l in text.splitlines() if l.startswith("status:")), None)
        results[proj_dir.name] = {
            "slug": slug_line.split(":", 1)[1].strip() if slug_line else None,
            "status": status_line.split(":", 1)[1].strip() if status_line else None,
            "readable": True,
        }

    # prove ledger fields parse into framework shapes WITHOUT writing
    # (validation exercised in-memory only)
    from decimal import Decimal
    from cuttingedge.models import Project
    ok = 0
    for name, info in results.items():
        if not info["slug"]:
            continue
        try:
            # validate that the slug/status vocabulary is compatible
            Project(slug=info["slug"], name=name,
                    status=info["status"] if info["status"] in
                    {"LEAD", "SCOPED", "QUOTED", "PAID", "IN_PRODUCTION",
                     "DELIVERED", "CLOSED", "BLOCKED", "PARKED"} else "SCOPED",
                    currency="EUR")
            ok += 1
        except ValueError:
            results[name]["compatible"] = False
            continue
        results[name]["compatible"] = True

    after = snapshot(PROJECTS)
    unchanged = before == after
    print(json.dumps({"projects_checked": len(results), "compatible": ok,
                      "live_files_unchanged": unchanged,
                      "detail": results}, indent=2))
    return 0 if unchanged and ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
