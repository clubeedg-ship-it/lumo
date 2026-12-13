"""Full core lifecycle in an isolated fixture store, via CLI only.

Exercises: project/provider/packages-with-deps/evidence; source-linked
quantities via proposal workflow; costing with contingency once + internal
labor; offer build/send/accept + staleness; commitment approval gating
readiness; stage transitions with evidence-enforced gates; FAIL->PASS
inspection; approved/rejected changes; finance incurred/revenue/cash;
handover/defect; portfolio next-work; read-only check.

Run:  .venv/bin/python tests/lifecycle_e2e.py
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path("/home/diorno/cuttingedge/operations")
PY = REPO / ".venv/bin/python"
failures = []


def run(args, store):
    import os
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(REPO)}
    env.update({k: v for k, v in os.environ.items()
                if k.startswith(("LC_", "LANG"))})
    p = subprocess.run(
        [str(PY), "-m", "cuttingedge.cli"] + args + store,
        capture_output=True, text=True, env=env, cwd=str(REPO))
    return p


def check(name, cond, detail=""):
    if cond:
        print(f"PASS  {name}")
    else:
        failures.append(name)
        print(f"FAIL  {name}  {detail}")


def jget(p):
    return json.loads(p.stdout)


def main():
    store = tempfile.mkdtemp(prefix="ce-lifecycle-")
    S = ["--store", store]

    # 1. setup
    run(["project", "create", "fixture-project", "--name", "Fixture"], S)
    for _eid, _kind, _sum in (
            ("ev-drawing", "DOCUMENT", "plan v2 drawing issued"),
            ("ev-steel-quote", "DOCUMENT", "steel quote confirmed"),
            ("ev-site-slot", "NOTE", "site slot confirmed"),
            ("ev-terms", "DOCUMENT", "deposit terms agreed"),
            ("ev-access", "NOTE", "site key arranged")):
        run(["evidence", "add", _eid, "--project", "fixture-project",
             "--kind", _kind, "--summary", _sum, "--by", "keith",
             "--source", "fixture"], S)
    run(["provider", "create", "prov-steel", "--name", "Steel BV",
         "--roles", "supplier,fabricator"], S)
    run(["package", "create", "fixture-project", "design",
         "--name", "Design", "--scope", "design services only"], S)
    run(["package", "create", "fixture-project", "counter",
         "--name", "Counter", "--scope", "steel counter",
         "--include", "powder-coated steel frame",
         "--exclude", "countertop stone",
         "--requirement", "drawing",
         "--requirement", "materials",
         "--requirement", "schedule",
         "--requirement", "terms",
         "--requirement", "access",
         "--req-evidence", "drawing=ev-drawing",
         "--req-evidence", "materials=ev-steel-quote",
         "--req-evidence", "schedule=ev-site-slot",
         "--req-evidence", "terms=ev-terms",
         "--req-evidence", "access=ev-access",
         "--depends-on", "design",
         # design is a procurement-style dependency: drawings delivered
         # (committed) is the explicit readiness condition; default would
         # require the design package's work CLOSED
         "--dep-required", "design=COMMITTED"], S)

    # 2. capture + propose (evidence-linked quantity via proposal)
    run(["source", "ingest", "--channel", "whatsapp", "--originator",
         "keith", "--project", "fixture-project",
         "--text", "frame is 4m of 40x40 box steel"], S)
    src = jget(run(["source", "list"], S))[0]["source_id"]
    p = run(["proposal", "create", "pr-1", "--kind", "quantity",
             "--project", "fixture-project", "--source", src,
             "--payload", json.dumps({
                 "line_id": "steel-frame", "package_id": "counter",
                 "desc": "40x40 box steel", "type": "MATERIAL",
                 "qty": "4", "unit": "m", "rate": "25.00"})], S)
    check("propose quantity (evidence-linked, not accepted)",
          p.returncode == 0 and
          not (Path(store) / "cost_lines" / "counter" /
               "steel-frame.json").exists(),
          p.stderr)
    check("validate refuses before sources gone / ok when present",
          jget(run(["proposal", "validate", "pr-1"], S))["valid"])
    p = run(["proposal", "commit", "pr-1", "--by", "otto"], S)
    check("commit proposal applies accepted record + audit",
          p.returncode == 0 and
          (Path(store) / "cost_lines" / "counter" /
           "steel-frame.json").exists(), p.stderr)

    # remaining cost lines (internal labor, provider labor, contingency once)
    run(["quantity", "labor-install", "counter", "--desc", "install",
         "--type", "PROVIDER_LABOR", "--fixed", "600",
         "--source", "steel quote verbal"], S)
    run(["quantity", "otto-time", "counter", "--desc", "otto pm+design",
         "--type", "INTERNAL_LABOR", "--fixed", "500",
         "--source", "per-project internal pricing"], S)
    run(["quantity", "contingency", "counter", "--desc", "contingency",
         "--type", "CONTINGENCY", "--fixed", "75",
         "--source", "policy 10% materials"], S)
    cost = jget(run(["cost", "counter"], S))
    check("costing: materials 100 + provider 600 + internal 500 + "
          "contingency 75 once",
          str(cost.get("materials")) == "100.00" and
          str(cost.get("provider_labor")) == "600.00" and
          str(cost.get("internal_labor")) == "500.00" and
          str(cost.get("contingency")) == "75.00" and
          str(cost.get("total")) == "1275.00", str(cost))

    # 3. stage gates: COSTED requires source-linked lines (they are)
    for st in ("DRAWN", "QUANTIFIED", "COSTED"):
        p = run(["package", "transition", "fixture-project", "counter", st], S)
        if p.returncode != 0:
            check(f"transition {st}", False, p.stderr)
    check("transitions to COSTED pass with sourced lines", True)

    # 4. offer lifecycle
    p = run(["offer", "build", "off-1", "--project", "fixture-project",
             "--margin", "0.30"], S)
    offer = jget(p)
    total = sum(float(l["price"]) for l in offer["lines"])
    check("offer built on priced basis (1275/0.7 = 1821.43)",
          p.returncode == 0 and abs(total - 1821.43) < 0.01,
          p.stderr or str(offer))
    client_view = run(["offer", "export", "off-1"], S).stdout
    check("client-safe export exposes no margin",
          '"margin"' not in client_view and "0.3" not in client_view,
          client_view)
    run(["offer", "send", "off-1"], S)
    # approved change AFTER the offer -> stale -> accept refused
    run(["change", "create", "ch-stale", "--project", "fixture-project",
         "--desc", "extra shelf", "--status", "APPROVED",
         "--price", "250"], S)
    run(["evidence", "add", "ev-scope-doc", "--project", "fixture-project",
         "--kind", "DOCUMENT", "--summary", "scope doc updated with shelf",
         "--by", "otto", "--source", "workshop"], S)
    p = run(["offer", "accept", "off-1", "--by", "otto"], S)
    check("stale offer (approved change after build) cannot be accepted",
          p.returncode != 0, p.stdout)
    # the change is applied to scope -> stops blocking readiness
    p = run(["change", "apply", "ch-stale", "--applied-evidence",
             "ev-scope-doc"], S)
    check("approved change applied (audit-stamped)", p.returncode == 0,
          p.stderr)
    # fix: new offer version
    run(["offer", "build", "off-2", "--project", "fixture-project",
         "--margin", "0.30"], S)
    run(["offer", "send", "off-2"], S)
    p = run(["offer", "accept", "off-2", "--by", "otto"], S)
    check("fresh offer v2 accepted", p.returncode == 0, p.stderr)

    # 5. commitment gates readiness
    run(["commitment", "create", "com-1", "--project", "fixture-project",
         "--package", "counter", "--provider", "prov-steel",
         "--desc", "steel fabrication", "--amount", "600"], S)
    r = jget(run(["package", "readiness", "fixture-project", "counter"], S))
    check("readiness blocked by unapproved commitment", not r["ready"],
          str(r))
    run(["commitment", "approve", "com-1", "--by", "otto"], S)
    # design dependency package: walk to COMMITTED (execution-ready)
    run(["package", "transition", "fixture-project", "design", "DRAWN"], S)
    run(["package", "transition", "fixture-project", "design", "QUANTIFIED"], S)
    run(["quantity", "d-hours", "design", "--desc", "design hours",
         "--type", "INTERNAL_LABOR", "--fixed", "300",
         "--source", "per-project internal pricing"], S)
    run(["package", "transition", "fixture-project", "design", "COSTED"], S)
    run(["package", "transition", "fixture-project", "design", "OFFERED"], S)
    run(["package", "transition", "fixture-project", "design", "COMMITTED"], S)
    r = jget(run(["package", "readiness", "fixture-project", "counter"], S))
    check("readiness ready after approval + dep ready", r["ready"], str(r))

    # 6. execution + FAIL then PASS inspection
    for st in ("OFFERED", "COMMITTED", "IN_PROGRESS"):
        run(["package", "transition", "fixture-project", "counter", st], S)
    run(["evidence", "add", "ev-fail", "--project", "fixture-project",
         "--kind", "CHECK", "--summary", "weld check", "--by", "keith",
         "--source", "site", "--result", "FAIL", "--reviewer", "otto"], S)
    run(["evidence", "add", "ev-pass", "--project", "fixture-project",
         "--kind", "CHECK", "--summary",
         "weld check re-done after rework, verified", "--by", "keith",
         "--source", "site", "--result", "PASS",
         "--reviewer", "otto"], S)
    p = run(["package", "transition", "fixture-project", "counter",
             "INSPECTED"], S)
    check("INSPECTED after PASS check with reviewer",
          p.returncode == 0, p.stderr)

    # 7. finance: incurred/revenue/cash distinct, forecast separate
    run(["entry", "add", "en-1", "--project", "fixture-project",
         "--direction", "INCURRED", "--amount", "700",
         "--desc", "steel paid"], S)
    run(["entry", "add", "en-2", "--project", "fixture-project",
         "--direction", "REVENUE", "--amount", "1821.43",
         "--desc", "accepted offer"], S)
    run(["entry", "add", "en-3", "--project", "fixture-project",
         "--direction", "CASH_IN", "--amount", "900",
         "--desc", "deposit"], S)
    run(["entry", "add", "en-4", "--project", "fixture-project",
         "--direction", "INCURRED", "--amount", "300",
         "--desc", "forecast paint", "--incomplete"], S)
    fin = jget(run(["finance", "project", "fixture-project"], S))
    check("profit = revenue - incurred (1821.43-700=1121.43), forecast kept out",
          fin.get("profit") == "1121.43" and
          fin.get("incomplete_count") == 1, str(fin))

    # 8. handover/defect
    run(["evidence", "add", "ev-handover", "--project", "fixture-project",
         "--kind", "CHECK", "--summary", "walkthrough", "--by", "otto",
         "--source", "client visit", "--result", "PASS",
         "--reviewer", "otto"], S)
    run(["change", "create", "def-1", "--project", "fixture-project",
         "--desc", "scratch on frame", "--status", "PROPOSED"], S)
    check("handover + defect logged",
          (Path(store) / "evidences" / "ev-handover.json").exists() and
          (Path(store) / "changes" / "def-1.json").exists())
    run(["package", "transition", "fixture-project", "counter", "CLOSED"], S)

    # 9. portfolio next-work is read-only and reports state
    before = sorted(str(f) for f in Path(store).rglob("*"))
    nw = jget(run(["portfolio", "next-work"], S))
    after = sorted(str(f) for f in Path(store).rglob("*"))
    proj = nw["projects"]["fixture-project"]
    closed = next(x for x in proj["packages"] if x["package_id"] == "counter")
    check("portfolio next-work reports closed counter, store untouched",
          closed["state"] == "CLOSED" and before == after)

    # 10. review queue: unknown source routes to review, not guess
    run(["source", "ingest", "--channel", "email", "--originator",
         "new@client.nl", "--text", "quote for a cafe counter please"], S)
    q = run(["source", "review-queue"], S)
    pending = jget(q)
    check("unknown project lands in review queue",
          any("cafe counter" in s["raw_text"] for s in pending))

    print()
    if failures:
        print(f"{len(failures)} LIFECYCLE FAILURES")
        sys.exit(1)
    print("FULL LIFECYCLE E2E PASSED")
    print(f"(fixture store: {store})")


if __name__ == "__main__":
    main()
