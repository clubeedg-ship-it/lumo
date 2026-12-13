"""Final acceptance runner: full suite, fresh scenario, negative gates,
calc regression, live compat. Prints PASS/FAIL per item."""
import subprocess
import sys
import json
import tempfile
from pathlib import Path

OPS = Path("/home/diorno/cuttingedge/operations")
PY = OPS / ".venv/bin/python"
results = []


def check(name, cmd, cwd=OPS, expect_rc=0):
    p = subprocess.run([str(PY)] + cmd, capture_output=True, text=True, cwd=str(cwd))
    ok = p.returncode == expect_rc
    results.append((name, ok, (p.stdout[-300:] + p.stderr[-300:]) if not ok else ""))
    return p


# 1. full test suite
p = subprocess.run([str(PY), "-m", "pytest", "tests", "-q"],
                   capture_output=True, text=True, cwd=str(OPS))
tail = p.stdout.strip().splitlines()[-1]
results.append(("pytest full suite", p.returncode == 0 and "failed" not in tail, tail))

# 2. fresh scenario in temporary store
store = tempfile.mkdtemp(prefix="ce-accept-")
p = subprocess.run([str(PY), "-m", "cuttingedge.cli", "scenario",
                    "--store", store], capture_output=True, text=True, cwd=str(OPS))
if p.returncode != 0:
    results.append(("scenario", False, p.stderr[-500:]))
else:
    d = json.loads(p.stdout)
    checks = [
        d["offer_total"] == "2785.71",
        d["readiness_ok_after_approval"] is True,
        d["commitment"]["blocked_before_approval"] is False,  # was not ready
        d["ingestion"]["idempotent"] is True,
        d["ingestion"]["unknown_needs_review"] is True,
        d["inspection"]["failed_first"] == "FAIL",
        d["inspection"]["passed_after_fix"] == "PASS",
        d["financials"]["profit"] == "1300.00",
        d["financials"]["incomplete_count"] == 1,
        d["changes"]["rejected_retained"] == "REJECTED",
    ]
    results.append(("scenario e2e (all 10 assertions)",
                    all(checks), json.dumps(d)[:400]))

# 3. negative gate proofs (each must exit non-zero)
neg = [
    ("skip transition blocked", ["package", "transition", "demo-project",
                                 "design", "CLOSED"]),  # INTENDED -> CLOSED skips 8 stages
    ("unapproved check rejected", ["evidence", "add", "ev-x", "--project",
                                   "demo-project", "--kind", "CHECK",
                                   "--summary", "s", "--by", "k",
                                   "--source", "x"]),
    ("bad margin rejected", ["offer", "build", "o-x", "--margin", "1.5"]),
    ("unsafe id rejected", ["project", "get", "../../etc"]),
]
for name, args in neg:
    p = subprocess.run([str(PY), "-m", "cuttingedge.cli"] + args +
                       ["--store", store], capture_output=True, text=True, cwd=str(OPS))
    results.append((f"negative: {name}", p.returncode != 0, p.stdout[-200:]))

# 4. calc regression
p = subprocess.run([str(PY), "projects/sweet-tree-palm/03-procurement/takeoff.py"],
                   capture_output=True, text=True, cwd=str(OPS))
results.append(("calc regression (takeoff.py)",
                p.returncode == 0 and "mitre" in p.stdout, p.stderr[-300:]))

# 5. live compat read-only
p = subprocess.run([str(PY), "tests/compat_live.py"],
                   capture_output=True, text=True, cwd=str(OPS))
try:
    compat = json.loads(p.stdout)
    ok = p.returncode == 0 and compat["live_files_unchanged"] and \
        compat["compatible"] == compat["projects_checked"] == 7
except Exception:
    compat, ok = None, False
results.append(("live compat read-only (7 projects)", ok,
                json.dumps(compat)[:200] if compat else p.stderr[-300:]))

print()
all_ok = True
for name, ok, detail in results:
    print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not ok:
        all_ok = False
        print(f"      {detail}")
print()
print("ALL ACCEPTANCE CHECKS PASSED" if all_ok else "ACCEPTANCE FAILURES PRESENT")
sys.exit(0 if all_ok else 1)
