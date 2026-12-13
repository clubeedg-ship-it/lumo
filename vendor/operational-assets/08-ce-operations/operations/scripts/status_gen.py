#!/usr/bin/env python3
"""Regenerate operations/STATUS.md from every projects/*/project.yaml.

Otto's one read screen. Never hand-edit STATUS.md — run this instead:
    python3 operations/scripts/status_gen.py

Pure stdlib. Tolerant of missing keys (reports them as gaps, never crashes).
"""
import sys, datetime
from pathlib import Path

OPS = Path(__file__).resolve().parents[1]        # .../operations
PROJECTS = OPS / "projects"
OUT = OPS / "STATUS.md"

# Lifecycle order for sorting (active jobs first, dead last)
ORDER = {s: i for i, s in enumerate(
    ["IN_PRODUCTION", "PAID", "QUOTED", "SCOPED", "LEAD",
     "DELIVERED", "CLOSED", "BLOCKED", "PARKED"])}


def load_yaml(p: Path) -> dict:
    """Minimal YAML reader for our flat contract files. Falls back to PyYAML if present."""
    try:
        import yaml  # noqa
        return yaml.safe_load(p.read_text()) or {}
    except Exception:
        pass
    # tiny fallback: only reads the top-level scalars/one-line maps we need
    data, cur = {}, None
    for raw in p.read_text().splitlines():
        line = _strip_comment(raw.rstrip())
        if not line or line.lstrip().startswith("#"):
            continue
        if not line.startswith(" ") and ":" in line:
            k, _, v = line.partition(":")
            k, v = k.strip(), v.strip()
            if v == "":
                data[k] = {}
                cur = k
            elif v.startswith("{"):
                data[k] = _flow_map(v)
                cur = None
            else:
                data[k] = _scalar(v)
                cur = None
        elif line.startswith("  ") and cur and ":" in line:
            k, _, v = line.strip().partition(":")
            if isinstance(data.get(cur), dict):
                data[cur][k.strip()] = _scalar(v.strip())
    return data


def _strip_comment(line: str) -> str:
    """Drop an inline ' #...' comment not inside quotes. Keep leading-# handled by caller."""
    q = None
    for i, ch in enumerate(line):
        if ch in "\"'":
            q = None if q == ch else (q or ch)
        elif ch == "#" and q is None and i > 0 and line[i - 1] == " ":
            return line[:i].rstrip()
    return line


def _flow_map(v: str) -> dict:
    inner = v.strip().lstrip("{").rstrip("}")
    out = {}
    for part in inner.split(","):
        if ":" in part:
            k, _, val = part.partition(":")
            out[k.strip()] = _scalar(val.strip())
    return out


def _scalar(v: str):
    v = v.strip().strip('"').strip("'")
    if v in ("null", "none", "~", ""):
        return None
    return v


def cell(x):
    return "—" if x in (None, "", "none") else str(x)


def main():
    rows = []
    for pf in sorted(PROJECTS.glob("*/project.yaml")):
        d = load_yaml(pf)
        slug = d.get("slug") or pf.parent.name
        status = (d.get("status") or "LEAD")
        nm = d.get("next_milestone") or {}
        if isinstance(nm, dict):
            gate = cell(nm.get("what"))
            owner = cell(nm.get("owner"))
            dl = cell(nm.get("deadline"))
            milestone = f"{gate} ({owner}" + (f", {dl}" if dl != "—" else "") + ")"
        else:
            milestone = cell(nm)
        led = d.get("ledger") or {}
        owed = led.get("owed") if isinstance(led, dict) else None
        cur = (led.get("currency") if isinstance(led, dict) else None) or "EUR"
        owed_s = f"{owed} {cur}" if owed not in (None, "", 0, "0") else "—"
        blocked = cell(d.get("blocked_on"))
        rows.append((ORDER.get(status, 99), slug, status, milestone, blocked, owed_s))

    rows.sort(key=lambda r: (r[0], r[1]))
    now = datetime.date.today().isoformat()
    lines = [
        "# cuttingedge — STATUS",
        f"_generated {now} by scripts/status_gen.py — do not hand-edit_",
        "",
        "| job | status | next milestone (owner, deadline) | blocked | € owed |",
        "|---|---|---|---|---|",
    ]
    for _, slug, status, milestone, blocked, owed_s in rows:
        lines.append(f"| {slug} | {status} | {milestone} | {blocked} | {owed_s} |")
    if not rows:
        lines.append("| _no jobs yet_ | | | | |")
    lines.append("")
    OUT.write_text("\n".join(lines))
    print(f"wrote {OUT} — {len(rows)} job(s)")


if __name__ == "__main__":
    main()
