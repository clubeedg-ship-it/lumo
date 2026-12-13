# Workflow map: nano's Hermes usage (draft v0, 2026-11-18)

Source: every tool call in Hermes state.db, all profiles, 14 Oct to 18 Nov 2026.
That is 44,897 calls in 690 sessions. Calls are classified by the paths and commands they touch.
"Fail" is the share of calls whose result was an error or a non-zero exit code.

## Where the effort goes

| Area | Calls | Share | Fail |
|---|---|---|---|
| Running Hermes itself (card polling 13.8k, cron, config) | 23,376 | 52% | 4% |
| Generic reads/shell, no domain | 5,687 | 13% | 5% |
| OOPUO system (sigma, telos, metasystem, router, verbs) | 3,867 | 9% | 5% |
| Memory/recall (LCM, hindsight) | 3,696 | 8% | 18% |
| Cutting Edge, all workflows | 5,514 | 12% | 2-7% |
| Voice / WhatsApp / lifelog | 1,545 | 3% | 6% |
| Mac (ssh/scp) | 680 | 1.5% | 15% |
| Publish / network | 461 | 1% | 9% |

Reading: more than half of all agent work is spent operating Hermes (mostly polling cards), not doing your work.
Recall fails 1 in 5 times and the Mac fails 1 in 7.

## 1. Cutting Edge (client projects)

Project data lives in `~/cutting-edge/operations/projects/<p>/` (project.yaml, journal.md, 01-design, 02-offer, 03-procurement, 04-site).

| Workflow | Today | Problem | Command |
|---|---|---|---|
| Inbox / client + supplier mail | `mailgate search/read/reply/send` (435 calls, 52 sessions); repeated "check mailboxes" sessions | mail is not linked to projects | `ce mail [project]` (threads for a project), `inbox` (digest across accounts + WhatsApp) |
| Sourcing parts / vendors | web search, curl duckduckgo, Arc on the Mac for BR-blocked sites, vendor emails; skill `supplier-quote-comparison` | each search starts from zero; quotes end up spread across mail and chat | `ce source <part>` (search + RFQ draft + log in project), `ce quotes <project>` (compare table) |
| 3D model | `build_geometry -> build_blender -> verify_model` copied per project; kira3d skills | copies drift; fixes don't reach other projects | `ce model build\|verify` |
| 3D viewer / client page | `viewer.js` x6 live + ~12 in rollback dirs, `build-site.sh` x3, client-status pages | the same viewer forked 6 times | `ce view` (one shared viewer), `ce page` |
| CAD, drawings, cut lists | `cutplan.py`, `piece_list.py`, `floorplan.py`, `tdraw.py` (skill, x3 profiles), `mkdxf.py` | per-project scripts | `ce draw`, `ce cut` (all from the same model) |
| Cost, budget, profit | `takeoff.py` x2 + x3 skill copies, `materials.py`, `calc/engine.py` (shared, under-used), planning xlsx | takeoff and margin are recomputed by hand per project | `ce cost` (quantities -> materials -> engine -> budget, margin, scenarios) |
| Offer document | `build_offer.py`, `_v2`, `_v3`, `offer-template.html`, PDF render + vision check | revisions tracked as filenames | `ce offer` (numbered revisions, diff, PDF) |
| Procurement / supplier portal | `make_cart_rfq.py`; `lom.js`...`lom9.js` (Playwright upload of .stp + quantities) | script rewritten 9 times | `ce rfq <supplier>` |
| Status, planning, canvas | `STATUS.md`, `status_gen.py`, `build_canvas.py`, canopy cron (paused) | status rebuilt by hand in sessions | `ce status [project]`, `ce canvas` |
| Publish to subdomain | `oopuo add` (38 calls, works) vs 101 ad-hoc `tailscale serve/funnel` | the right tool exists but isn't used | `ce publish <dir\|port> <sub>` (= oopuo add + check + snapshot) |
| Visual check of any output | ~667 hand-written headless Chromium/Playwright calls in 53 sessions, 11% failing | Chromium setup redone each time | `shot <url\|html\|pdf\|glb>` |
| Rollback | `rollback/t_*`, `site.rollback-*` dirs | manual copies | `ce snap` / `ce rollback` |

## 2. OOPUO system (sigma, telos, metasystem, router, verbs)

| Workflow | Today | Command |
|---|---|---|
| Read a repo / spec end to end | `sed -n`, `head`, `grep` sweeps | `peek`, `repos` |
| Study external repos | api.github.com / raw / `gh` (~270 calls), clones | `ghread owner/repo[/path]` |
| Build + test loop (Go core, Python) | `go test`, `go vet`, pytest re-runs | `check` (rerun failures, report delta, count repeats) |
| Live stores (sigma :8841, core :7460) | curl + `python -c` JSON parsing | `svc`, `pick` |
| Recall prior design decisions | LCM expand/grep, DRIFT.md | `hist <query>` |

## 3. Hermes platform

| Workflow | Today | Command |
|---|---|---|
| Config / profile / tools edits | edit <-> `hermes config/tools/profile` loop (34 sessions) | `hcfg set` (backup, apply, read back, says if /new or reload is needed) |
| Cron health | nothing; inspection-pass has failed 222x in a row | `cron doctor` (failing jobs + reason) |
| Skills | the same skill copied into default, bouwer, partner | `skill sync` (one source, linked) |
| Cold start | 112 sessions open with read, date, read | session-start brief: time, services, dirty repos, failing crons, Mac reachable |
| Services | systemctl/journalctl/ss/curl chains (~2,000) | `svc <unit> [restart]`, `wait` |
| Python envs | ~900 commands juggling PYTHONPATH / venvs | `py <venv>` |

## 4. Communications

| Workflow | Today | Command |
|---|---|---|
| WhatsApp | `wa sql/health/pull/search` | (exists) feeds `inbox` |
| Voice agent / Qwen Omni | service + logs + Mac | `svc`, `mac` |
| Lifelog / transcripts | `lifelog`, `transcripts` CLIs | (exist) |

## 5. Mac and devices

| Workflow | Today | Command |
|---|---|---|
| Run / copy on the Mac | ~1,400 ssh, 187 scp, timeouts from 5 to 20 s, 15% failing | `mac run\|copy\|ping` (one timeout, says why it failed) |
| Mac dev loop (Swift app) | edit -> scp -> ssh run, ~45 rounds | `mac sync <dir> -- <cmd>` |
| BR-blocked sites | Arc via osascript | `mac web <url>` |

## 6. Network, publishing, security

| Workflow | Today | Command |
|---|---|---|
| Expose an app | oopuo, tailscale serve/funnel, cloudflared | `publish` (one path, public or tailnet-only) |
| Audits | ad-hoc sessions (spyware, intrusion, hardening) | `audit` (fixed checklist, diff vs last run) |

## Shared primitives (used by everything above)

`peek` (bounded output + handle), `pick` (JSON fields), `wait` (condition + timeout),
`svc`, `py`, `now`, `hist`, `shot`, `repos`, `ghread`.
Every command: capped output, JSON envelope with next steps, tier (read / reversible / destructive);
mutating commands need your approval.
