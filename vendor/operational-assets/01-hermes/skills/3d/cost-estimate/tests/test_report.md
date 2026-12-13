# test_report.md: Kira3D cost-estimate skill (card t_10625349)

Date: 2026-10-18. Host: hermeslocal (i5-750, no AVX).
Re-run command: `~/opt/kira3d-venv/bin/python ~/.hermes/skills/3d/cost-estimate/tests/test_all.py --keep <dir>`

**Final run: 76/76 PASS** (`runs/final2/test_results.json`, log `runs/final2.log`). All tests go through
the real CLI (`~/opt/bin/kira3d takeoff|estimate`).

Binding decisions applied (nano, 2026-10-18):
- No prices are shipped. The templates hold headers only, and the markups are `null`.
- All numbers in the tests are synthetic fixtures in `tests/fixtures/*TESTFIXTURE*`, and their PDFs carry a
  red TEST FIXTURE banner.
- Currency is EUR, money is shown in Dutch format, and the area terms are NEN 2580 BVO/VVO.
- NEN 2699 is an optional column.
- BTW comes only from specs.

## 1. Demo apartment: takeoff vs hand calculation (`examples/demo_apartment/plan.json`)

Room polygons are wall centrelines.
- **living**: 5200 × 4200, with 200 mm exterior walls all round. The x = 5200 run mixes interior and exterior
  wall, so the thicker 200 mm applies. Net size 5.000 × 4.000.
- **bedroom**: 3700 × 3200, net 3.500 × 3.000.
- Height 2.700.
- Doors at h 2.100: D1 0.900 (living) and D2 0.800 (living + bedroom).
- Windows at h 1.400: W1 2.000 and W2 1.200 (living), W3 1.200 (bedroom).

| quantity | living hand | tool | bedroom hand | tool |
|---|---|---|---|---|
| net_floor_area m² | 5.0×4.0 = 20.00 | 20.0000 | 3.5×3.0 = 10.50 | 10.5000 |
| ceiling_area m² | 20.00 | 20.0000 | 10.50 | 10.5000 |
| perimeter m | 2×(5+4) = 18.00 | 18.0000 | 2×(3.5+3) = 13.00 | 13.0000 |
| door_width_total m | 0.9+0.8 = 1.70 | 1.7000 | 0.80 | 0.8000 |
| skirting_length m | 18−1.7 = 16.30 | 16.3000 | 13−0.8 = 12.20 | 12.2000 |
| gross_wall_area m² | 18×2.7 = 48.60 | 48.6000 | 13×2.7 = 35.10 | 35.1000 |
| door_area m² | 0.9×2.1+0.8×2.1 = 3.57 | 3.5700 | 0.8×2.1 = 1.68 | 1.6800 |
| window_area m² | 2.0×1.4+1.2×1.4 = 4.48 | 4.4800 | 1.2×1.4 = 1.68 | 1.6800 |
| opening_area m² | 8.05 | 8.0500 | 3.36 | 3.3600 |
| **net_wall_area m²** | 48.60−8.05 = **40.55** | 40.5500 | 35.10−3.36 = **31.74** | 31.7400 |
| door / window count | 2 / 2 | 2 / 2 | 1 / 1 | 1 / 1 |

- The largest deviation is 0.0000.
- Net wall area equals gross minus the exact opening areas (checked per room to 1e-9; tests `T1.*`).
- The project door count is 2 unique doors.
- **Every input route gives the same result** (T2): the IFC from `room-model` (`model.ifc`), the Kira3D layered
  DXF (`plan.dxf` via plan-import), and `resolved.json` all reproduce the table above.

## 2. Winkel/kelder measured DXF (`winkel-kelder-2026-10-18/plan.dxf`)

| level | BVO m² | VVO m² (tool) | target | deviation |
|---|---|---|---|---|
| winkel | 241.7748 | **218.6009** | 218.60 | +0.000 % |
| kelder | 101.9013 | **84.7326**, or 85.0557 incl. the partition doorway DXF:A6 (0.3231 m²) | 84.73–85.06 | in range (±0.5 % band: 84.31–85.49) |

How VVO is computed: the outer VVO polygons, minus the VVO polygons that lie inside them (holes). Each hole is
classified by its overlap with the columns, stairs or walls layer. The winkel zones sum to 218.6010 against
the level's 218.6009.

Heights come from the labels (T3): wall area = wall-face length × labelled height.

| zone | label | height | wall faces m | gross wall m² |
|---|---|---|---|---|
| kelder-1 | none | **unknown** → wall areas `null`; pricing them exits 2 | 29.1005 | null |
| kelder-2 | DXF:BD `h=1.94m` | 1.94 | 25.3352 | 49.1503 |
| winkel-1 | DXF:1CB `h=1.90m` | 1.90 | 15.8801 | 30.1721 |
| winkel-2 | DXF:1CD+1CE `h=3.02m/h=2.75m` | 3.02 (2.75 shown as alternative) | 40.3342 | 121.8093 |
| winkel-3 | DXF:1D0 `h=4.05m` | 4.05 | 32.0974 | 129.9943 |
| winkel-4 | none: region in front of the shopfront doors, cut by the zone line | 2.46, inherited from the nearest label (flagged) | 2.75 | 6.765 |
| winkel-5 | DXF:1D1 `h=2.46m` | 2.46 | 10.2081 | 25.1119 |

**Ambiguities listed by the tool (11)** are in `quantities.json` → `ambiguities` and in the XLSX Assumptions sheet:
1. VVO hole DXF:169 (0.109 m², stub wall 2 on the diagonal) matches no polygon, so its edges count as wall faces.
2. kelder-1 has no height label.
3. The kelder doorway DXF:A6 lies outside VVO, so both totals are reported.
4. The winkel has 3 height labels (1.90 / 3.02 / 4.05) in one region with no zone line between them, so the
   split is a Voronoi guess. Only the 2.46 bay is separated by the drawn "ceiling zone line" (DXF:1C7/1C8).
5. The `3.02/2.75` label is used as 3.02.
6. winkel-4 inherits 2.46 m.
7. to 11. Door and window heights are not in the DXF, so net_wall_area for kelder-2 and winkel-2/3/4/5 does not
   deduct them. `--overrides` fixes this; a smoke test with `door_height`/`window_height`/`kelder-1.height`
   deducted 11.4366 m² in winkel-3.

## 3. Estimate maths: hand calculation to the cent (T4)

Synthetic fixture price book `tests/fixtures/pricebook_TESTFIXTURE.csv`:

| code | material | labour | equipment | waste |
|---|---|---|---|---|
| T-FLOOR | 10 | 5 | 1 | 10 % |
| T-PAINT | "2,50" (Dutch comma on purpose) | 4 | 0 | 5 % |
| T-SKIRT | 3 | 2 | 0 | 10 % |
| T-DOOR | 100 | 50 | 0 | 0 % |
| T-SKIP (per day) | 0 | 0 | 75 | 0 % |
| T-CLEAN (lump) | 0 | 250 | 0 | 0 % |

Specs: `"*"`: floor T-FLOOR, walls T-PAINT, skirting T-SKIRT. Project items: doors by the unique `door_count`,
3 skip days, 1 clean. Markups: contingency 5 %, overhead 8 %, profit 6 %, BTW 21 %.

| line | hand |
|---|---|
| floor living 20×1.1×10 + 20×5 + 20×1 | 340.00 |
| floor bedroom 10.5×1.1×10 + 10.5×5 + 10.5×1 | 178.50 |
| paint living 40.55×1.05×2.5 + 40.55×4 | 268.64375 |
| paint bedroom 31.74×1.05×2.5 + 31.74×4 | 210.2775 |
| skirting living 16.3×1.1×3 + 16.3×2 | 86.39 |
| skirting bedroom 12.2×1.1×3 + 12.2×2 | 64.66 |
| doors 2×150 | 300.00 |
| skip 3×75 | 225.00 |
| clean | 250.00 |
| **direct** | **1923.47125** |
| contingency 5 % of direct | 96.1735625 |
| overhead 8 % of direct | 153.8777 |
| profit 6 % of (direct + contingency + overhead = 2173.5225125) | 130.41135075 |
| **total excl. BTW** | **2303.93386325 → € 2.303,93** |
| BTW 21 % | 483.8261112825 → € 483,83 |
| **total incl. BTW** | **2787.7599745325 → € 2.787,76** |

The tool's `totals_exact` equals the hand Decimal for all 7 totals, and `totals_display` matches to the cent.

## 4. Missing data → exit 2 with a list, never zero (T5)

Each of these cases exits 2, and `missing` names the problem:
- an unknown code;
- a blank labour rate (T-BLANK);
- `btw_pct: null`;
- an absent `profit_pct` key (schema error);
- an empty `valid_until`;
- the empty template price book (9 missing);
- the specs template;
- pricing walls of kelder-1, whose height is unknown.

## 5. Outputs (T6) and traceability (T8)

**XLSX** (openpyxl): sheets Summary, By room, By item, Quantities, Assumptions.

**PDF** (ReportLab):
- A4 (595.3 × 841.9 pt), 2 pages, renders with PyMuPDF;
- contains "€ 2.787,76" and "geldig tot 2026-11-17";
- carries the fixture banner;
- has project, date, revision and validity, plus the drawing's sha256 in the disclaimer.

**Traceability**: every line carries the quantity name, the quantity formula and the source element ids
(e.g. `room:living wall:WALL01…`, `DXF:167 DXF:1D0`). Manual lines carry their note.

## 6. Change re-runs (T7)

In the test, living was widened by 300 mm and both commands were rerun into the same folders.
- `qto_diff.json` shows living net_floor_area +1.2 m² (hand: 0.3 × 4.0).
- `estimate_diff.json`/`.md` show the T-FLOOR living line +€ 20,40 (hand: 1.2 × 17.00) and total incl. BTW +49.73.
- The previous files are kept in `history/`.

## 7. Environment

- `kira3d doctor` stays green (T0).
- `room-model --no-blender` still works (T2).
- Added to the venv, pinned in `cost-estimate/scripts/requirements.lock`: openpyxl 3.1.5, et-xmlfile 2.0.0,
  reportlab 5.0.1, charset-normalizer 3.5.2. All are OSI-licensed and run on the no-AVX CPU.
