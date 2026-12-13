#!/usr/bin/env python3
"""Hermes cron notifier for kira3d scan jobs (stdlib only; run by a no-agent cron job).

Prints every pending result text from ~/kira3d-jobs/scan-jobs/_notify/pending/ (oldest first) and moves it to
sent/. Empty stdout = nothing to deliver (the cron sends nothing). Hermes delivers stdout verbatim to the
cron's `deliver` target (Kira Group Telegram chat). No bot tokens are used here.
"""
import os
import shutil
import sys
from pathlib import Path

root = Path(os.environ.get("KIRA3D_SCAN_JOBS", str(Path.home() / "kira3d-jobs" / "scan-jobs"))) / "_notify"
pend, sent = root / "pending", root / "sent"
if not pend.is_dir():
    sys.exit(0)
sent.mkdir(parents=True, exist_ok=True)
items = sorted(pend.glob("*.txt"))[:5]  # at most 5 per tick; the rest go next tick
out = []
for p in items:
    out.append(p.read_text().strip())
    shutil.move(str(p), sent / p.name)
if out:
    print("\n\n".join(out))
