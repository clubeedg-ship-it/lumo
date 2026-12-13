# Core contract acceptance matrix — CuttingEdge framework (2026-09-15)

Corrected 2026-09-15 by the core correctness pass (CORE-CORRECTNESS-RESULT.md):
dependency/readiness/defect/finance gates below were tightened where the
original rows over-claimed. Four corrections, each test-pinned:
finance unknown != zero (e2c5596), dependency requires COMPLETED work
(bb09cd7), physical readiness declared+evidenced with service N/A
(a0f5b6f), defect-closure close gate + change-apply evidence (5b4224d).

Every core contract requirement mapped to its CLI surface and its test
proof. Test files live in operations/tests/; run everything with
`./ce.sh tests`, `./ce.sh acceptance`, `./ce.sh lifecycle` (from
operations/). External integrations (Werkspot, CAD/PDF parsing,
transcription, image generation) are parked separately at the bottom —
not hidden, not claimed.

Legend: AC = tests/acceptance.py, LC = tests/lifecycle_e2e.py,
unit = named pytest file.

## 1–4. Intake / capture / constraints / design direction

| Requirement | CLI | Proof |
|---|---|---|
| Verbatim capture, provenance, idempotent | `source ingest`, `sync whatsapp/email` | AC: ingestion idempotent; unit: test_connector_whatsapp, test_ingestion |
| Unknown project routes to review, never guessed | `source review-queue` | LC: "unknown project lands in review queue"; unit: test_contextual_intake |
| Candidate routing ≠ accepted (alias matches → review) | `source inspect/resolve --by` | unit: test_contextual_intake, test_integration_intake |
| Evidence windows kept as raw evidence only | `source inspect` (context span) | unit: test_contextual_intake |
| Constraints/unknowns stay None, never zero | — | unit: test_costing (unknowns counted, not zeroed) |
| Image generation NOT implemented | — | parked (see bottom) |

## 5–7. Commercial / layout / technical

| Requirement | CLI | Proof |
|---|---|---|
| Internal labor priced per project, recovered in price, detail hidden | `quantity ... --type INTERNAL_LABOR` | AC scenario: 1950/0.7=2785.71; unit: test_offer_contract |
| Paid design excluded from new offer, kept in history | `offer build --exclude` | AC scenario; unit: test_offer_contract |
| Multi-source conflicting revisions flagged | `source ingest` multi-project → review | unit: test_ingestion |
| Versioned evidence; CHECK needs result+reviewer | `evidence add --kind CHECK --result --reviewer` | AC negative: unapproved check rejected; unit: test_entities |

## 8. Quantities

| Requirement | CLI | Proof |
|---|---|---|
| Deterministic net/waste/rounding; missing input = unknown | `quantity`, `cost` | unit: test_costing; calc regression (takeoff.py) in AC |
| Every number source-linked; unknown ≠ zero | COSTED gate refuses unsourced lines | LC transitions; unit: test_stage_gates |
| No silent overwrite | `quantity` refuses existing id unless `--force` | unit: test_referential_integrity::test_quantity_overwrite_requires_explicit_flag |

## 9–11. Products / costing / client offer

| Requirement | CLI | Proof |
|---|---|---|
| Provider quotes w/ price/lead-time | `quote create` | unit: test_cli_connectors; refs validated: test_referential_integrity |
| Costing by group; contingency once; duplicate lines rejected | `cost <pkg>` | LC: totals check; unit: test_costing |
| Per-package margins, cost/(1−margin), cents | `offer build` | AC scenario; unit: test_offer_margins |
| Offer refuses unknown cost basis (or flags incomplete) | `offer build` | unit: test_offer_unknowns |
| Client-safe output: no margin/internal data | `offer export` | LC: "client-safe export exposes no margin"; unit: test_offer_safety |
| Offer lifecycle + staleness | `offer send/accept` | LC: stale accept refused, v2 accepted; unit: test_offer_lifecycle |

## 12–13. Procurement / readiness

| Requirement | CLI | Proof |
|---|---|---|
| Commitments separate from payment; approval gate | `commitment create/approve` | LC: readiness blocked→ready; unit: test_gates |
| Readiness: unapproved commitments + unapplied approved changes block | `package readiness` | LC checks; unit: test_stage_gates |
| Package scope/inclusions/exclusions | `package create --include/--exclude` | unit: test_package_dependencies |
| Dependencies gate readiness (dep work CLOSED by default; lower bar only via explicit --dep-required) | `package create --depends-on [--dep-required dep=STATE]` | LC: dep walked to COMMITTED; unit: test_dependency_required_state (COMMITTED dep does not unblock), test_package_dependencies |
| Physical readiness: requirements declared AND evidenced (drawing/materials/schedule/terms/access); service packages explicit N/A; empty checks never ready | `package create --requirement/--req-evidence/--service-only` | unit: test_physical_readiness |

## 14–15. Execution/QC / provider evaluation

| Requirement | CLI | Proof |
|---|---|---|
| Stage transitions evidence-enforced; skips blocked; backward allowed | `package transition` | AC negative (skip now genuinely INTENDED→CLOSED); unit: test_stage_gates |
| Photo ≠ inspection; PASS check + reviewer required | INSPECTED gate | LC: FAIL→PASS then INSPECTED; unit: test_stage_gates |
| Evaluations, no invented ratings | `evaluation add/get` | unit: test_accessibility |

## 16. Changes

| Requirement | CLI | Proof |
|---|---|---|
| Approved change needs price; rejected retained as history | `change create` | AC scenario; unit: test_gates |
| Approved change after offer invalidates it | `offer accept` staleness gate | LC + unit: test_offer_lifecycle |
| Applied change stops blocking readiness | `change apply` | LC; unit: test_stage_gates |

## 17–18. Handover/defects / financial close

| Requirement | CLI | Proof |
|---|---|---|
| Walkthrough evidence + defect records | `evidence add`, `change create` | LC: handover+defect logged |
| Defect closure gate: FAIL checks block CLOSED unless closed by later PASS naming defect or applied change WITH evidence | `package transition CLOSED` | unit: test_defect_closure |
| Change apply requires --applied-evidence (timestamp alone is not applied scope) | `change apply --applied-evidence` | LC; unit: test_defect_closure |
| Incurred/revenue/cash distinct; profit = revenue − incurred only when BOTH observed, else profit unknown (None) + missing_inputs named; partial bases labelled; forecast excluded | `entry add`, `finance project/portfolio` | LC: 1121.43 w/ incomplete=1; unit: test_finance_unknowns, test_finance_scoping |
| Entries scoped to known projects; no duplicate ids | `entry add` | unit: test_finance_scoping |

## 19. Portfolio + agent workflow

| Requirement | CLI | Proof |
|---|---|---|
| Read-only portfolio next-work (actionable/missing per project) | `portfolio next-work` | LC (read-only proof); live: `./ce.sh live` (7 real projects, no writes, no invented data) |
| Inspect → propose → validate → commit, proposals ≠ accepted | `proposal create/validate/commit/reject` | LC steps 1–3; unit: test_proposal_workflow (unlinked never committed, commit needs --by, audit stamped); package kind: unit test_package_proposal (same-project deps, no overwrite, idempotent reject, committed cannot reject); live: 2 VALIDATED package proposals on real sources (pr-live-palm-prototype-branch, pr-live-burger-fin-wall-design), 0 committed |
| Persistence: atomic writes, id validation, audit, idempotent ingestion | — | unit: test_persistence, test_store, test_audit_idempotency |
| Cross-project costs rejected | quote/commitment ref checks | unit: test_referential_integrity |
| Live 7-project compatibility, files untouched | `tests/compat_live.py` | AC |

## Parked external integrations (NOT implemented — per latest priority)

- Werkspot auto-fetch: no adapter exists. Needs a real .eml export or
  documented endpoint. Nothing to build against today.
- CAD/PDF parsing: measurements enter by hand with `--source`. Needs a
  DWG/PDF reader.
- Audio/video transcription: needs an adapter (media worker stopped).
- Design image generation: needs an image model integration.
- WhatsApp is capture-backed via kira-brain-wa (run-once sync); email is
  .eml export-backed. Both are honest channels; neither is a live API.

## Load-bearing unresolved policy

- Hourly-overrun nonpayment policy intentionally NOT invented
  (warn/escalate only) — Otto's call, not a code gap.
- EUR 3000 design floor remains tentative, unenforced, per contract.
