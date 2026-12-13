---
name: model-verify
description: "Kira 3D: verify a built model against its spec — hard numeric gates (dimensions, IFC re-open/validate/counts, GLB load, clashes, door swings) + renders and a red-flagged 2D plan for the agent's own visual check. Machine-readable PASS/FAIL."
version: 1.0.0
author: platform-engineer (Hermes) for Kira Group
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [3d, verification, qa, ifc, clash-detection, bim]
    category: 3d
    related_skills: [kira3d, room-model, furnish-render, plan-import]
---

# model-verify — is the model what the spec says, and is it buildable/usable?

## When to use
After every `room-model` / `furnish-render` build and before sending anything to a client or contractor.
Also as the gate after a DXF import (`plan-import`).

## Command
```
/home/otavio/opt/bin/kira3d verify --spec plan.json [--layout layout.json] --model-dir out/ --out out/verify \
     [--render preview|draft|none] [--views plan,axo] [--questions vq.json] [--shell]
```
- `--render none` = numeric gates only (~5 s). Default `preview` adds plan+axo renders from `model.blend` (~1–2 min).
- `--shell` (auto when `build_report.json` says `furnished:false`) ignores furniture.
OUT: `verify_report.json` (`status` PASS|FAIL, `failures`, `warnings`, every check with numbers),
`plan_check.png` (2D plan; offending items in **red**, blocked door zones shaded), `renders/*_preview.png`.
Exit **0 PASS**, **2 FAIL**, 1 error. Last stdout line: `{ok, status, summary, failures, warnings, images, report}`.

## Hard gates (any → FAIL) — tolerance 1 cm unless stated
| id | check |
|---|---|
| `spec.resolve` | spec valid, geometry derivable |
| `target.<room>.*` | net width/depth (±`tol`) and area (±`tol_area_m2`, default max(0.25 m², 3 %)) vs brief targets |
| `ifc.open`, `ifc.validate` | IFC re-opens with IfcOpenShell; `ifcopenshell.validate` reports 0 issues |
| `ifc.count.*` | IfcWall / IfcDoor / IfcWindow / IfcSpace / furniture counts = spec |
| `ifc.space.<room>` | IfcSpace geometry: net bbox, floor area, height vs spec |
| `ifc.wall.<id>` | wall length (incl. junction extension), thickness, height |
| `ifc.opening.<id>` | OverallWidth/Height, centre along wall (±2 cm), sill z, fills its void |
| `ifc.furniture.placement` | furniture prisms at spec footprints |
| `glb.load` | GLB loads in trimesh; bounds = envelope (±6 cm for sills/casings), height = wall height |
| `clash.wall.*` | furniture penetrating walls |
| `room.contains.*` | furniture outside its room's net polygon |
| `clash.pair.*` | furniture overlapping in plan with intersecting z-ranges (rugs/ceiling fixtures exempt) |
| `door.swing.*`, `door.approach.*` | door leaf quarter-circle and 0.6 m approach zone must be free |
| `height.*` | item taller than the ceiling |
Advisory (WARN, never fail): `window.blocked.*` (tall item in front of a window), `clearance.front.*`
(wardrobe/dresser 0.6, kitchen/fridge 0.9, desk 0.6, toilet 0.5, vanity 0.6 m), `support.*` (table lamp not
on a surface), `vision.q*` (your visual answers).

## Visual check loop (decision D6: numeric gates are binding; vision is advisory, max 3 loops)
1. BEFORE looking, write 3–6 yes/no questions from the brief into `vq.json`, e.g.
   `[{"q": "Is the sofa facing the TV?"}, {"q": "Is there a walkway between bed and wardrobe?"}]`.
2. Open `plan_check.png` and the renders (vision tool), answer each: `{"q": ..., "answer": "yes|no", "note": ...}`.
3. Re-run with `--questions vq.json` so the answers are recorded in the report.
4. Each "no" → a concrete edit to plan.json/layout.json → rebuild → verify. Stop after 3 loops and send the
   human the images + open issues.

## Failure modes
- `ifc.* missing` / counts off → model dir is stale (spec changed after the build): rebuild.
- `ifc.validate` issues → report the first issues to the platform engineer; do not hand-edit IFC.
- `glb.load` bounds off → GLB from a different spec, or an object far outside the envelope.
- Many `clash.*` after a DXF import → furniture layer misread; inspect `plan_check.png`.

## Limits
Clashes are 2.5D (footprint polygons + z-ranges), not mesh-exact; clearances are heuristics, not
building-code compliance (accessibility, fire egress, local norms like NBR 9050 are NOT checked).
The visual check depends on your own vision model reading the images.

## Source provenance in a handoff

For public-data reconstructions, distinguish official register data, derived 3D reconstruction and owner/municipality-approved interior drawings. Source links and exact object IDs belong beside the model, not only buried in a report. Preserve raw responses and verify the exported geometry against them. A render is not source evidence. A web-viewer handoff is verified by a real browser loading the actual model and exercising its controls, not just an HTTP 200 (nano correction, 2026-12-12).
