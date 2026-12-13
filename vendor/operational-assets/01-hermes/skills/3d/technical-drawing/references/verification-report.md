# Verification report: technical-drawing skill (card t_694c8afb, 2026-10-19)

Commands (clean shell: `env -i HOME=$HOME PATH=<python dir>:/usr/bin:/bin`):

    cd /home/otavio/.hermes/skills/3d/technical-drawing
    python3 scripts/tdraw.py examples/CE-LC-PC-001_coater.json -o examples/output --check     # exit 0
    python3 scripts/check_drawing.py <seed>.pdf --owner CuttingEdge                          # exit 1 (5 FAIL)
Seed = /home/otavio/cutting-edge/operations/projects/bar-led-canopy/drawings/CE-LC-PC-001_A_U-profiel-30x30x30x3_poedercoaten.pdf (read only).
Regenerated = examples/output/CE-LC-PC-001_B_U-profiel-30x30x30x3_poedercoaten.pdf + .png (rev B, spec examples/CE-LC-PC-001_coater.json).
Raw outputs: examples/output/{seed,regenerated}-checklist.{txt,md}.

## A. Automated items (check_drawing.py, 28 items)
| Item | Seed A | Regenerated B |
|---|---|---|
| Sheet ISO A, landscape | PASS | PASS |
| Single page | PASS | PASS |
| Frame 0.7 mm | PASS | PASS |
| Borders 20 mm left / 10 mm others (ISO 5457 4.2) | **FAIL** 10/10/10/10 | PASS 20/10/10/10 |
| Four centring marks | PASS | PASS |
| Grid reference (ISO 5457 4.4) | **FAIL** none | PASS 8 x 6 |
| Line widths in ISO series | PASS | PASS |
| Narrow lines >= 0.25 mm | WARN hatch 0.18 | PASS |
| Dash/chain proportions (ISO 128-2) | WARN (e.g. dashed 6d/4d, chain 14d/2.4d/2d) | PASS |
| Lettering >= 2.5 mm (labels >= 1.8) | **FAIL** 24 spans 1.65 mm, more 1.8-2.4 | PASS (290 spans) |
| ISO 7200 fields | **FAIL** no approver, no document type | PASS |
| Legal owner | PASS | PASS |
| Date ISO 8601 | WARN 19-10-2026 | PASS 2026-10-19 |
| Revision table | WARN letter only | PASS |
| Scales from ISO 5455 | WARN 1:25 (reference to the source drawing, not a view scale) | PASS 2:1, 1:20 |
| Units statement | PASS | PASS |
| Do-not-scale statement | PASS | PASS |
| General tolerances ISO 2768-1 | **FAIL** none | PASS (m) |
| EN 755-9 cited | PASS | PASS |
| Material | PASS | PASS |
| Coating zone thick chain + note | PASS | PASS |
| Coating spec (µm, RAL, standard) | PASS | PASS |
| Hatching 45 deg, >= 0.7 mm | PASS 0.92 mm | PASS 1.50 mm |
| No overlapping text | PASS | PASS |
| No text over frame | PASS | PASS |
| Vector only | PASS | PASS |
| Fonts embedded | WARN Helvetica base-14 | PASS (Vera embedded) |
| PDF title | PASS | PASS |
Totals: seed 17 PASS / 5 FAIL / 6 WARN; regenerated 28 PASS / 0 FAIL / 0 WARN.

## B. Manual items (reviewed by eye on the PNG, 2026-10-19)
| Item | Seed A | Regenerated B |
|---|---|---|
| Each feature dimensioned once | PASS | PASS |
| Dim spacing (first row >= 10, rows >= 7 mm) | WARN envelope dims 5.5 mm (horizontal) / 4 mm (vertical) from the envelope; section 11 mm ok | WARN envelope dims 8 mm (>= 7, < 10 for first row); section 11 mm ok |
| Extension gap/overshoot, arrow ~15 deg x 3 mm | WARN gap 1.0, overshoot 1.5, arrow 2.5 x 0.85 mm (~19 deg) | PASS 1.0 / 2.0 / 3 mm, 15 deg |
| Scale named on each view | PASS | PASS |
| Coating zones unambiguous | **FAIL** legend says "buitenzijde + bovenranden flenzen" but the chain line does not run over the flange top edges (zoom checked) | PASS chain line on both sides, bottom and both flange tops |
| Parts-list totals re-added | PASS 94 + 84 = 178 pcs, 119.50 + 122.88 = 242.38 m | PASS same figures (computed from spec; summary text matches seed: 242,4 m, 0,096 / 0,174 m2/m, 0,68 kg/m, 165 kg) |
| Language NL / supplier terms | PASS | PASS |
| Honest status, named approver | **FAIL** no approver | WARN approver = company placeholder; nano must name a person/role |
| Rounded envelope dims vs true-scale geometry | WARN rounded up to 10 mm, disclosed in the header text only | WARN same; disclosed in header text |

## C. Concrete SOP deviations in the seed (for the executive)
Material (fix before the drawing goes out again):
1. No general tolerance statement (ISO 2768-1 class). Bent lengths, radii, angles and cut lengths are untoleranced; EN 755-9 only covers the profile cross-section. Ask the bender for the class they hold.
2. Title block lacks ISO 7200 mandatory fields: approval person and document type. "Getekend" holds the company, not a person.
3. Text too small: 24 spans at 1.65 mm capital height (6.5 pt Helvetica), more at 1.8-2.4 mm; ISO 3098 / ISO 128 practice is >= 2.5 mm (title-block labels >= 1.8).
4. Coating zone line does not cover the flange top edges although the legend and note 4 say it does.
5. Frame borders 10 mm on all sides; ISO 5457 4.2 wants 20 mm on the left (filing margin).
Minor:
6. No grid reference (ISO 5457 4.4).
7. Date written 19-10-2026; ISO 7200/ISO 8601 form is 2026-10-19.
8. Only a revision letter, no revision table with a change description.
9. Dashed/chain geometry not per ISO 128-2 proportions (dashed 6d/4d vs 12d/3d; chain thick 14d/2.4d/2d vs 24d/3d/dot/3d). Hatch 0.18 mm below the 0.25 mm narrow-line floor.
10. Dimension rows on the bent parts only 4-5.5 mm from the envelope; extension line overshoot 1.5 mm; arrowhead ~19 deg.
11. Helvetica not embedded (viewer may substitute); centring marks do not enter the drawing space (acceptable: form is free).
12. "1:25" appears in the source note (reference to the design drawing); not an ISO 5455 scale, harmless but flagged by the checker.
Not deviations: quantities and geometry are reproduced exactly (same parts list and summary figures). Pieces G, H, S1-S6 carry "added" remarks in both versions.

## D. Limits of this verification
- Dash proportions (12d/3d, 24d/3d/0.5d/3d) and arrow/extension-line values come from standard text recalled or from secondary sources; ISO 128-2 and ISO 129-1 originals were not read (paywalled). Treat those two checks as WARN-class guidance.
- The checker cannot judge dimension completeness or correctness; that stays with the human/LLM reviewer.
- The projection-symbol drawing (first/third angle) was not compared against the ISO 5456-2 figure; the coater drawing does not use it.
