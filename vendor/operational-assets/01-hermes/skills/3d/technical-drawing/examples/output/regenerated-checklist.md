# Checklist: examples/output/CE-LC-PC-001_B_U-profiel-30x30x30x3_poedercoaten.pdf

| # | Status | Item | Detail |
|---|---|---|---|
| 1 | PASS | Sheet is ISO A-series, landscape (ISO 5457 3.1) | 420.0 x 297.0 mm -> A3 |
| 2 | PASS | Single page (one sheet per PDF unless multi-sheet intended) | 1 page(s) |
| 3 | PASS | Frame: continuous 0.7 mm line (ISO 5457 4.2) | width 0.70 mm |
| 4 | PASS | Borders: 20 mm left (filing margin) incl. frame, 10 mm other sides (ISO 5457 4.2) | left 20.0, top 10.0, right 10.0, bottom 10.0 mm |
| 5 | PASS | Four centring marks at the sheet axes (ISO 5457 4.3) | {'top': True, 'bottom': True, 'left': True, 'right': True} |
| 6 | PASS | Grid reference (letters/numerals in border, no I/O) (ISO 5457 4.4) | 8 column labels, 6 row labels |
| 7 | PASS | All line widths from ISO 128-2 series 0.13/0.18/0.25/0.35/0.5/0.7/1/1.4/2 | used {0.25: 192, 0.35: 24, 0.5: 5808, 0.7: 8}; off-series [] |
| 8 | PASS | Narrow lines >= 0.25 mm (reproduction/reduction safe, ISO 128-2 note) | min width ok |
| 9 | PASS | Dashed / chain line proportions per ISO 128-2 (dash 12d gap 3d; chain 24d,3d,~0.5d,3d) | ok |
| 10 | PASS | Lettering height >= 2.5 mm (labels in title block >= 1.8) (ISO 3098-0/-2, ISO 128-2) | all 290 text spans >= 2.5 mm cap height (title-block labels >= 1.8) |
| 11 | PASS | ISO 7200 mandatory/core fields present in title block (id no., date, sheet, creator, approval, doc type, scale, revision) | all labels found |
| 12 | PASS | Legal owner named in title block (ISO 7200, mandatory) | owner text found |
| 13 | PASS | Date of issue in ISO 8601 form YYYY-MM-DD (ISO 7200 5.1 / ISO 8601) | 2026-10-19 |
| 14 | PASS | Revision table / change description present | revision table found |
| 15 | PASS | Every scale ratio on the sheet is an ISO 5455 recommended scale | ratios found ['1:20', '2:1'] |
| 16 | PASS | Units statement (dimensions in mm) | regex: 'maten in mm' / 'dimensions in mm' |
| 17 | PASS | 'Do not scale' statement |  |
| 18 | PASS | General tolerances stated (ISO 2768-1 class) for all non-toleranced dimensions | ISO 2768 found |
| 19 | PASS | Extruded aluminium: profile tolerance standard cited (EN 755-9) |  |
| 20 | PASS | Material specified |  |
| 21 | PASS | Surface-treatment zone marked with chain thick line (ISO 128-2 type 04.2) + coating note | 6 thick chain/dashed segments |
| 22 | PASS | Coating spec: thickness (µm), colour/RAL, gloss, standard |  |
| 23 | PASS | Section hatching: narrow continuous 45 deg, spacing >= 0.7 mm (ISO 128-3 7.2) | angle 135 deg, typical spacing 1.50 mm, 57 lines |
| 24 | PASS | No overlapping text | none |
| 25 | PASS | No text crossing the frame line | none |
| 26 | PASS | Vector content only (no embedded raster) | 0 images |
| 27 | PASS | Fonts embedded (supplier viewer cannot substitute) | fonts ['AAAAAA+BitstreamVeraSans-Roman', 'AAAAAA+BitstreamVeraSans-Bold', 'AAAAAA+BitstreamVeraSans-Oblique'] |
| 28 | PASS | PDF title metadata set | CE-LC-PC-001 rev B - Gebogen aluminium U-profiel 30 × 30 × 30 × 3 |
