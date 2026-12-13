---
name: cost-estimate
description: "Kira3D cost estimate: drawing (plan.json / model.ifc / layered DXF) -> traceable quantity takeoff -> nano's price book + specs -> itemised estimate (JSON, XLSX, A4 PDF, EUR, NL format), with diffs on re-runs. The agent never supplies prices."
version: 1.0.0
author: backend-engineer (Hermes) for Kira Group, card t_10625349
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [3d, cost-estimate, quantity-takeoff, begroting, NEN-2580, NEN-2699, BVO, VVO, ifc, dxf, xlsx, pdf]
    category: 3d
---

# cost-estimate: drawings -> quantities -> priced estimate

Kira Group (interior design + building, Netherlands, EUR). **Scripts do all of the maths, and every
number traces back to a drawing element.** Your job as the LLM is to:
- pick the price-book codes for each room surface (specs.yaml);
- report what the tools return;
- ask nano for anything that is missing.

## Rule zero: nano decides every price (binding, 2026-10-18)
- **Never supply, suggest, estimate or look up a price, rate, waste %, markup % or BTW %.** That includes
  "typical" or "example" figures, price databases (SINAPI or similar), web searches and earlier jobs.
- All prices come from nano's `pricebook.csv`. All markups and BTW come from nano's `specs.yaml`. The shipped
  templates are deliberately empty.
- If `kira3d estimate` exits **2** with `missing`, send nano that list word for word and **stop**. Never enter a
  zero, a placeholder or a default to get past it. Writing 0 is nano's decision, not yours.
- Only report what the tool output says. When you present an estimate, quote the totals, lines and
  assumptions from `estimate.json` / `quantities.json`. Do not round, re-add or reinterpret them, and do not
  add commentary about whether a price is "reasonable".
- Synthetic numbers exist only in `tests/fixtures/*TESTFIXTURE*`. Never copy them into a job.

## Workflow
```
kira3d takeoff  --spec plan.json|resolved.json|model.ifc|plan.dxf --out JOB/qto/ [--overrides overrides.yaml]
#  -> read JOB/qto/quantities.json: rooms (ids!), quantities, ambiguities, assumptions
#  -> write JOB/specs.yaml (from templates/specs_TEMPLATE.yaml), map room surfaces -> nano's codes
kira3d estimate --qto JOB/qto/ --pricebook JOB/pricebook.csv --specs JOB/specs.yaml --check   # dry run
kira3d estimate --qto JOB/qto/ --pricebook JOB/pricebook.csv --specs JOB/specs.yaml --out JOB/est/
#  -> est/estimate.json, estimate.xlsx (Summary, By room, By item, Quantities, Assumptions), estimate.pdf (A4)
```
CLI contract (as for all of Kira3D): the last stdout line is one JSON object.
- Exit **0**: ok.
- Exit **2**: input invalid or data missing. Read `missing` / `errors`, fix the files or ask nano, then rerun.
- Exit **1**: tool error. Read stderr, and do not loop more than twice.

**Re-runs.** After a plan change or scan correction, rerun both commands into the **same** `--out` folders.
- The previous files go to `history/`.
- The diffs are written to `qto/qto_diff.json` and `est/estimate_diff.json` + `estimate_diff.md`.

Report the diff (changed quantities and the change in the total).

## Choosing specs (your reasoning step)
1. Read `quantities.json`, using the room `id`s exactly. For a DXF, rooms are zones such as
   `winkel-3`. Each zone's `name` shows its label and height.
2. From the brief (e.g. "porcelain tile 60x60 in the shop, paint the walls"), map surfaces to price-book
   **codes that already exist in nano's price book**:
   `floor` (net_floor_area), `ceiling` (ceiling_area), `walls` (net_wall_area), `walls_gross`,
   `skirting` (skirting_length), `columns` (column_face_area), `doors` / `windows` (counts),
   `stair_edges` (stair_opening_edge_length).
   - Use `"*"` for every room, then override per room. `null` means nothing for that surface.
   - A list such as `[PRIMER, PAINT]` makes two lines.
   - Use `rooms.<id>.items: [{code, quantity: <any quantity name>}]` for anything else.
3. If no fitting code exists, **ask nano** to add one, and give the description, unit and quantity it
   would apply to. Do not invent a code or a rate.
4. Project lines go under `items:`.
   - Lump sums, hire days, demolition, cleaning: `{code, qty, note}`. A manual qty always needs a `note`
     saying where the number came from (the brief, or nano).
   - A measured project total: `{code, quantity: door_count}`. This counts each door once; per-room counts
     list an interior door in both rooms.
5. Ask nano for these if they are not in the brief: `markups` (contingency, overhead AK, profit W&R, BTW %),
   `project.valid_until`, and the revision.
6. Run `--check`, then fix whatever it lists, or ask nano.

## Quantities: what they mean (details: `references/quantities.md`)
- **Plan / IFC**:
  - net floor = inner wall faces (the room's VVO); perimeter = inner faces;
  - skirting = perimeter − door widths;
  - gross wall = perimeter × height; net wall = gross − exact door and window areas;
  - an interior door is deducted in both rooms.
- **Measured DXF** (layers `outline_BVO`, `outline_VVO`, `walls`, `columns`, `stairs`, `doors`, `windows`,
  `room_labels`, `notes`):
  - BVO/VVO per level follow NEN 2580. `vvo_area` is the NEN figure; `net_floor_area` is the finishable
    floor (VVO minus free-standing columns and partitions).
  - Heights come from the `h=` labels. A space with several labels is split along zone lines (notes
    LINEs). Where that is not enough, it is split by Voronoi, and that is listed as ambiguous.
  - Door and window heights are not in a DXF, so they are deducted only if `overrides.yaml` gives them.
  - Fix ambiguities with `--overrides`:
    `rooms: {kelder-1: {height: 2.2}}`, `door_height`, `window_height`, `splitters: [[[x,y],[x,y]]]` (metres).
    Get those numbers from nano or the site measurement, never by guessing.
- A quantity whose value is `null` is unknown (no height, for example). Pricing it exits 2.

## Maths (details: `references/pricing.md`)
- Line total = qty × (1 + waste%) × material + qty × labour + qty × equipment. Waste applies to material only.
- contingency = direct × c%; overhead (AK) = direct × o%; profit (W&R) = (direct + contingency + overhead) × p%.
- excl. BTW = direct + contingency + overhead + profit; BTW = excl × btw%.
- All maths uses exact Decimal. Quantities are stored at 4 decimals. Money is rounded half-up to cents only
  for display. The PDF uses Dutch format (€ 1.234,56).

## Presenting the estimate
Send the PDF and XLSX paths, plus these from `estimate.json`:
- `totals_display` (direct, excl. BTW, BTW, incl. BTW);
- the number of lines;
- every item in `ambiguities`, word for word, so nano can confirm them.

Say that the quantities come from drawing X (sha256 in the PDF) and must be checked on site. Never present a
run made with test-fixture prices as a quote: its PDF carries a red TEST FIXTURE banner.

## Files
- `scripts/takeoff.py`, `scripts/estimate.py`: the CLIs (via `~/opt/bin/kira3d takeoff|estimate`).
- `scripts/costest/`: `qto_plan.py`, `qto_ifc.py`, `qto_dxf.py`, `pricing.py`, `reports.py`, `diff.py`.
- `templates/pricebook_TEMPLATE.csv`: headers only, no rates.
- `templates/specs_TEMPLATE.yaml`: markups are null.
- `references/specs.schema.json` (JSON Schema), `quantities.md`, `pricing.md`.
- `tests/test_all.py`: 76 checks (demo hand calculation, winkel VVO, a total to the cent, exit-2 cases, XLSX/PDF, diffs).
  Fixtures in `tests/fixtures/` are synthetic.

## Install and licences (all OSI open source; CPU without AVX verified)
Venv `~/opt/kira3d-venv` (shared with kira3d). This skill adds the packages pinned in
`scripts/requirements.lock`. Install with `bash scripts/install.sh`.

| package | version | licence | used for |
|---|---|---|---|
| ezdxf | 1.4.5 | MIT | DXF reading |
| shapely (GEOS) | 2.2.0 | BSD-3-Clause (GEOS: LGPL-2.1) | geometry |
| ifcopenshell | 0.9.0.post1 | LGPL-3.0-or-later | IFC takeoff |
| numpy | 2.5.4 | BSD-3-Clause | IFC mesh maths |
| jsonschema | 4.26.0 | MIT | specs validation |
| PyYAML | 6.0.3 | MIT | specs/overrides |
| openpyxl / et-xmlfile | 3.1.5 / 2.0.0 | MIT / MIT | XLSX |
| reportlab | 5.0.1 | BSD | PDF |
| charset-normalizer | 3.5.2 | MIT | reportlab dependency |
| Pillow | 12.3.0 | MIT-CMU | reportlab dependency |
| PyMuPDF | 1.28.2 | AGPL-3.0 | **tests only** (PDF render check); not used by the tools |

All cost-estimate code is original. NEN 2580 (areas) and NEN 2699 (cost codes, optional `nen2699` column)
are used only as terms and codes; no NEN text is included.
