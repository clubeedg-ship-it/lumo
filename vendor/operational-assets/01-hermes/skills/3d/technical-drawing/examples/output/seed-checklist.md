# Checklist: /home/otavio/cutting-edge/operations/projects/bar-led-canopy/drawings/CE-LC-PC-001_A_U-profiel-30x30x30x3_poedercoaten.pdf

| # | Status | Item | Detail |
|---|---|---|---|
| 1 | PASS | Sheet is ISO A-series, landscape (ISO 5457 3.1) | 420.0 x 297.0 mm -> A3 |
| 2 | PASS | Single page (one sheet per PDF unless multi-sheet intended) | 1 page(s) |
| 3 | PASS | Frame: continuous 0.7 mm line (ISO 5457 4.2) | width 0.70 mm |
| 4 | FAIL | Borders: 20 mm left (filing margin) incl. frame, 10 mm other sides (ISO 5457 4.2) | left 10.0, top 10.0, right 10.0, bottom 10.0 mm |
| 5 | PASS | Four centring marks at the sheet axes (ISO 5457 4.3) | {'top': True, 'bottom': True, 'left': True, 'right': True} |
| 6 | FAIL | Grid reference (letters/numerals in border, no I/O) (ISO 5457 4.4) | 0 column labels, 0 row labels |
| 7 | PASS | All line widths from ISO 128-2 series 0.13/0.18/0.25/0.35/0.5/0.7/1/1.4/2 | used {0.18: 106, 0.25: 111, 0.35: 2908, 0.5: 16, 0.7: 8}; off-series [] |
| 8 | WARN | Narrow lines >= 0.25 mm (reproduction/reduction safe, ISO 128-2 note) | widths below 0.25 present: [0.18] |
| 9 | WARN | Dashed / chain line proportions per ISO 128-2 (dash 12d gap 3d; chain 24d,3d,~0.5d,3d) | w=0.25 pattern/d=[20.0, 4.0, 2.4, 4.0, 2.4, 4.0] vs ISO [24, 3, 0.5, 3, 0.5, 3]; w=0.25 pattern/d=[6.0, 4.0] vs ISO [12, 3]; w=0.50 pattern/d=[14.0, 2.4, 2.0, 2.4] vs ISO [24, 3, 0.5, 3] |
| 10 | FAIL | Lettering height >= 2.5 mm (labels in title block >= 1.8) (ISO 3098-0/-2, ISO 128-2) | 24 spans < 1.8 mm cap height, e.g. [(1.65, 'binnenzijde: geen eis'), (1.65, '(afgedekt door diffuserka'), (1.65, 'Omhullende = buitenmaten ')] (of 238) |
| 11 | FAIL | ISO 7200 mandatory/core fields present in title block (id no., date, sheet, creator, approval, doc type, scale, revision) | missing labels: ['approval person', 'document type'] |
| 12 | PASS | Legal owner named in title block (ISO 7200, mandatory) | owner text found |
| 13 | WARN | Date of issue in ISO 8601 form YYYY-MM-DD (ISO 7200 5.1 / ISO 8601) | found 19-10-2026 (non-ISO format) |
| 14 | WARN | Revision table / change description present | only a revision letter, no change log |
| 15 | WARN | Every scale ratio on the sheet is an ISO 5455 recommended scale | ratios found ['1:20', '1:25', '2:1']; not recommended: ['1:25'] (OK only if it is a reference to another drawing) |
| 16 | PASS | Units statement (dimensions in mm) | regex: 'maten in mm' / 'dimensions in mm' |
| 17 | PASS | 'Do not scale' statement |  |
| 18 | FAIL | General tolerances stated (ISO 2768-1 class) for all non-toleranced dimensions | no ISO 2768 reference; bent/cut lengths, radii and angles have no tolerance |
| 19 | PASS | Extruded aluminium: profile tolerance standard cited (EN 755-9) |  |
| 20 | PASS | Material specified |  |
| 21 | PASS | Surface-treatment zone marked with chain thick line (ISO 128-2 type 04.2) + coating note | 4 thick chain/dashed segments |
| 22 | PASS | Coating spec: thickness (µm), colour/RAL, gloss, standard |  |
| 23 | PASS | Section hatching: narrow continuous 45 deg, spacing >= 0.7 mm (ISO 128-3 7.2) | angle 135 deg, typical spacing 0.92 mm, 93 lines |
| 24 | PASS | No overlapping text | none |
| 25 | PASS | No text crossing the frame line | none |
| 26 | PASS | Vector content only (no embedded raster) | 0 images |
| 27 | WARN | Fonts embedded (supplier viewer cannot substitute) | fonts ['Helvetica', 'Helvetica-Bold', 'Helvetica-Oblique']; not embedded: ['Helvetica', 'Helvetica-Bold', 'Helvetica-Oblique'] |
| 28 | PASS | PDF title metadata set | CE-LC-PC-001 rev A - Gebogen aluminium U-profiel 30x30x30x3 - poedercoaten |
