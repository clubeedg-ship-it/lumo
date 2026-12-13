# Acceptance proof: real run on hermeslocal, 2026-11-19 (executive check of commit 8f9b2af)

Binaries built fresh from 8f9b2af; state in a scratch OO_STATE_DIR; ce on a scratch CE_PROJECTS_ROOT with the testdata fixture.

## Criteria
1. go build ./... and go vet ./...: clean. go test -count=1 ./...: `ok oo/tests 17.3s`.
2. Registry: 69 oo + 45 ce = 114. All 110 commands in spec sections 3-4 are declared; extras are ce commands/completion/doctor/schema.
3. Goldens: 105 (oo 60, ce 45). No golden yet: oo mail send, plan apply, plan show, snap diff, snap restore, svc start/stop/enable/disable.
4. oo doctor: exit 0, all_ok=false, missing [blender, wa], config.toml absent (defaults), approval=tty,
   protected units: hermes-gateway(.service), ssh-tunnel, oopuo-tunnel, hermes-dashboard.
6. skills/oo/SKILL.md (262 lines) and skills/ce/SKILL.md (181) are committed.

## 5. Real execution (exit code, result)
- oo now / status / svc ls / host ls / repo ls / hermes cron ls / publish ls / hermes gateway status / audit run --scope host: all exit 0, ok, tier R.
- oo host ls: local up, mac up, node2 up. wa: not on this host and not in ~/.local/bin on the Mac.
- Gate, on a scratch repo with a local bare remote:
  - repo push --dry-run: exit 0, plan p:e12a1d8dbd, tier S, preview of commits
  - repo push without a plan: exit 4 NEEDS_APPROVAL
  - plan apply without a TTY: exit 4 NO_TTY (nothing ran)
  - plan apply on a real pty after a new commit: exit 7 STALE_PLAN
  - fresh plan, approver types no: exit 4 REFUSED, remote still empty
  - fresh plan, approver types yes: exit 0, applied, approver tty, remote has both commits, run logged in log.jsonl
- snap create, then file edited, then snap diff (1 changed), then snap restore: file back to v1, pre-restore snapshot taken.
- ce, fixture project:
  - project new: folders + project.yaml
  - model build: glb/obj/stl, bbox 2400x618x2100 mm, 13 pieces; .blend blocked with a fix
  - model verify: 7 checks, pass, 0 errors
  - takeoff: lines from the nesting
  - cost without hours: exit 1 HOURS_MISSING (refuses to guess); with --hours 16 --rate 55: cost 1456.39
  - offer build: rev-001, PDF 1 page
  - cost --margin 0.35, then offer build --new-rev: rev-002
  - offer diff --rev 1 --rev 2: line prices changed, identical=false
  - cut: PLY18/PLY8 cut lists + layouts (csv/svg/dxf/pdf); draw: plan.svg
  - oo shot offer.pdf: 1 PNG
