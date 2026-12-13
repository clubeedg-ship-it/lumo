---
name: technical-drawing
description: "Supplier-ready 2D technical drawings (quotation / shop drawings: profile sections, laid-flat bent parts, parts list, notes, coating zones, ISO title block) from a JSON spec -> vector PDF + PNG, plus an automated pre-send checklist (ISO 5457/7200/128/5455/3098/2768). No CAD seat. Use for benders, coaters, extruders, joiners."
version: 1.0.0
author: researcher (Hermes) for Kira Group / CuttingEdge, card t_694c8afb
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [3d, technical-drawing, iso-128, iso-5457, iso-7200, quotation, shop-drawing, powder-coating, aluminium, reportlab, pdf]
    category: 3d
---

# technical-drawing: spec in -> standards-conformant PDF + PNG out

Mission: CuttingEdge (interior design + build, NL) must send benders, coaters and extruders a drawing they can
quote and build from, without CAD seats. **Scripts do geometry, arithmetic, layout and conformance checks. You do
the reasoning: choose views, pick dimensions, write the notes, decide what is still open.**

Everything is Python + reportlab + pymupdf (already on the host). No MCP, no SaaS, no network at run time.
Run it with the Hermes interpreter (`~/.hermes/tools/python-3.14*/bin/python3`, the default `python3` in agent shells); system `/usr/bin/python3` has no reportlab.

## Rule zero: never invent drawing data
- Dimensions, quantities, radii, tolerances, materials, RAL colours, coating thickness and approvers come from
  nano, the design drawing or the supplier. If missing, write `n.t.b.` (NL, "nader te bepalen") / `TBD` on the
  drawing, list it in the transmittal, and ask. Do not fill defaults to make the checklist pass.
- The title-block *approver* must be a real person/role named by nano. The example spec uses the company name as a placeholder.
- Do not state a tolerance, coating class or standard edition you have not read in a source (see Sources). When
  unsure, ask the supplier which class they can hold.

## When to use
- A supplier needs a **quotation (RFQ) drawing**: what, how many, what material, what finish, what zones, which
  tolerances. Use status "Voor offerte" / "For quotation".
- Promoting it to a **manufacturing (shop) drawing** after the supplier answers: same tool, add the supplier's
  confirmed tolerances/bend data, bump the revision, change status to "Voor productie" / "For manufacture".
- Not for: architectural plans (use plan-import / room-model skills), 3D renders, anything needing true CAD
  constraints. This tool draws; it does not model.

## Quick start (clean shell)
    cd /home/otavio/.hermes/skills/3d/technical-drawing
    python3 scripts/tdraw.py --example > /tmp/my-spec.json          # minimal spec to copy
    python3 scripts/tdraw.py /tmp/my-spec.json -o /tmp/out --check   # PDF + PNG + checklist
    python3 scripts/check_drawing.py some.pdf --owner "CuttingEdge"  # check any PDF (also not made by tdraw)
    python3 scripts/tdraw.py --types                                  # element types
Worked example (the coater drawing): `examples/CE-LC-PC-001_coater.json` -> `examples/output/*.pdf|png`.
Full spec reference: `references/spec-reference.md`. Verification report: `references/verification-report.md`.

## Procedure
1. **Intake.** Ask/collect: purpose (quotation or manufacture), supplier type, material + standard, quantities and
   lengths, bend radii/angles, finish (process, RAL, gloss, thickness, which faces), tolerance expectation,
   deadline. Missing items -> `n.t.b.` + question list. Read the source drawing; record its id/date as the source.
2. **Choose sheet and views.** Smallest ISO A sheet that stays legible (ISO 5457 3.1): A3 is the default here.
   One section view for a profile (scale 2:1 or 5:1 so a 3 mm wall is >= 6 mm), flat-laid/developed views of bent parts
   (1:20 or 1:10), parts list. Scales only from ISO 5455: 50:1 20:1 10:1 5:1 2:1 1:1 1:2 1:5 1:10 1:20 1:50 1:100 ...
   Name the scale on every view ("schaal 1:20") and list all of them in the title block.
3. **Write the spec JSON** (see references/spec-reference.md): `meta` (title-block fields), `parts`, `views`,
   `elements` (polygon/profile with hatch, dim_h/dim_v, legend, notes, bent_parts, schedule, box, text).
   Put numbers in `parts`/`vars` and let the tool compute envelopes, totals, areas, weights (`{m_tot:nl1}` in text).
4. **Mark treatment zones.** Surfaces needing a special finish get the **thick long-dash-dot line (ISO 128-2 type 04.2)**
   drawn just outside the face, plus a legend entry and a coating note (process, colour, gloss, µm, pretreatment,
   standard). Faces with no requirement are said to have none. Reference-only parts: thin double-dot (phantom 05.1).
5. **Generate and look.** Run `tdraw.py spec.json -o out --check`. Open the PNG (vision) and inspect: nothing
   overlaps, text readable, dimensions sensible. Fix spec positions (coordinates are sheet mm, origin top-left,
   the tool prints WARN for table/text overflow and block overlap).
6. **Pre-send checklist** (below). `check_drawing.py` covers the automatable half; do the MANUAL half by eye.
7. **Transmit.** Send PDF (vector, fonts embedded) + optionally PNG. Name `<DOC-NO>_<REV>_<slug>.pdf`. Cover text
   lists open items (`n.t.b.`), assumptions and what the supplier should confirm. Never overwrite a released
   revision: new letter, new row in the revision table, new file.
   (Emailing is the executive's call, not this skill's.)

## Sheet style: clean by default
Supplier RFQ sheets use `"sheet": {"style": "quote"}` (the default): frame + a 3-row title block only. No centring marks, no zone grid, no size label, no revision table. The full ISO 5457/7200 border (`"style": "iso"`) is opt-in for formal sheets; the checker marks centring marks and grid as N/A on quote sheets. Never add border furniture to make a checklist item pass on a quote drawing.

## Pre-send checklist (automated items marked [A], by eye [M])
Sheet and frame
- [A] ISO A sheet, landscape; title block bottom right (ISO 5457 3.1)
- [A] Frame 0.7 mm continuous; borders 20 mm left (filing margin, incl. frame), 10 mm other sides (ISO 5457 4.2)
- [A] `iso` style only: four centring marks at the axes; grid reference with letters (no I, O) and numerals, 3.5 mm (ISO 5457 4.3/4.4). N/A on `quote` sheets
Lines and lettering
- [A] Widths only from 0.13 0.18 0.25 0.35 0.5 0.7 1 1.4 2 mm; wide:narrow = 2:1 (ISO 128-2); [A] narrow lines >= 0.25 mm
- [A] Dashed/chain proportions per ISO 128-2 (dash 12d gap 3d; chain 24d, 3d, ~0.5d, 3d)
- [A] Capital height >= 2.5 mm (title-block field labels >= 1.8); upright sans lettering (ISO 3098)
Title block and revision (ISO 7200)
- [A] Legal owner, identification number, date (ISO 8601 YYYY-MM-DD), sheet n of N, title, creator, approver,
  document type; [A] scale, size, status, revision; [A] revision table with change description
- [M] Revision index letters A, B, C... (avoid I and O); approver is a named person/role; status is honest
Content
- [A] Scales are ISO 5455 values; [M] each view labelled with its own scale
- [A] "Maten in mm" + "Niet meten op tekening" statements; [A] general tolerances `ISO 2768-1 <class>`;
  [A] EN 755-9 cited for extruded aluminium profiles; [A] material specified
- [A] Coating: thick chain line zone + note with thickness/RAL/standard; [M] zones unambiguous incl. hidden faces
- [A] Section hatching 45 deg, narrow continuous, spacing >= 0.7 mm; [M] hatch direction identical for one part
- [M] Each feature dimensioned once; no closed dimension chains with all links plus total; reference dims in ( );
  dim rows >= 10 mm from outline, >= 7 mm apart; text reads from bottom/right
- [M] Parts-list quantities x lengths re-added by hand = summary; part marks match views
- [A] No overlapping text, none crossing the frame; [A] vector only, fonts embedded, PDF title set
- [M] Language matches the supplier (NL for NL suppliers)

## Quotation vs manufacturing drawing (practice synthesis, not a standard)
| | Quotation (RFQ) drawing | Manufacturing (shop) drawing |
|---|---|---|
| Purpose | Let the supplier price and confirm feasibility | Let the supplier make it and QA check it |
| Status field | Voor offerte / For quotation | Voor productie / For manufacture |
| Must have | Envelope/size, quantities, material + standard, finish zones + spec, general tolerance class, longest/largest piece, total m / m^2 / kg for pricing, open points | Everything in RFQ with open points closed, individual tolerances on critical dims, bend radii + angles (inner/centre-line stated), flat-pattern/cut lengths, deburr/edge rules, weld/joint details, marking, packaging, inspection |
| Allowed | `n.t.b.` items, rounded envelope dims (say so) | No open items; supplier-confirmed capabilities |
| Revision | A at first issue | New letter for every change after release |
Ask the supplier early which tolerance class and which data (flat length, K-factor, bend allowance) they want; benders usually have their own.

## Standards cheat-sheet (what a small design-build firm needs)
Confidence: **P** = text read from the standard (preview/sample), **S** = secondary source quoting it, **R** = recalled
from standard text, not re-read (verify before relying). Full list with URLs under Sources.
| Topic | Rule | Std | Conf |
|---|---|---|---|
| Sheet | Smallest A size that is legible; A0-A3 landscape, title block bottom right; A3 trimmed 420 x 297, drawing space 390 x 277 | ISO 5457 3.1 | P |
| Frame/borders | Continuous 0.7 mm; 20 mm left incl. frame (filing), 10 mm elsewhere | ISO 5457 4.2 | P |
| Centring marks | 4 marks at axes of symmetry, tol 1 mm, recommended 0.7 mm lines starting at the grid border, 10 mm past the frame | ISO 5457 4.3 | P |
| Grid reference | 50 mm fields from the centring marks; letters top-down (no I, O), numerals left-right; 3.5 mm characters; 0.35 mm lines | ISO 5457 4.4 | P |
| Line widths | 0.13 0.18 0.25 0.35 0.5 0.7 1 1.4 2 (ratio 1:sqrt2); extra-wide:wide:narrow = 4:2:1; a drawing normally uses wide 0.5 + narrow 0.25 (or 0.7/0.35) | ISO 128-2:2022 5.1 | S |
| Min. spacing | >= 0.7 mm between parallel lines; angled lines at 15 deg multiples | EN ISO 128 | S |
| Line types | 01.1 continuous narrow (dims, extension, hatching), 01.2 continuous wide (visible outline), 02.1 dashed narrow (hidden / envelope), 04.1 chain narrow (centre), **04.2 chain wide (surface with special requirement, e.g. coating zone)**, 05.1 double-dot narrow (adjacent/reference parts). Dash geometry: dashed 12d/3d, chain 24d/3d/0.5d dot/3d | ISO 128-2 | R |
| Hatching | Narrow continuous line, preferably 45 deg to outline/symmetry axes; same part = same hatch; adjacent parts opposite direction or different spacing; spacing proportional to area, never below the line-spacing minimum (0.7 mm) | ISO 128-50:2001 5 = ISO 128-3 7.2 | P |
| Dimensions | mm without unit, a note says so; dimension/extension lines narrow continuous; filled arrowheads ~15 deg, length ~10 x line width (3 mm); extension line gap ~1 mm, overshoot ~2 mm; first row >= 10 mm, next rows >= 7 mm; dimension once; smaller spans inside, text readable from bottom/right; reference dim in ( ); non-true-scale dim underlined | ISO 129-1:2018 | S |
| Scales | Enlargement 50:1 20:1 10:1 5:1 2:1; full 1:1; reduction 1:2 1:5 1:10 1:20 1:50 1:100 1:200 1:500 1:1000 ...; write "SCALE 1:x" (or NL "schaal") | ISO 5455 | P |
| Lettering | Capital height 1.8 2.5 3.5 5 7 10 ...; stroke d = h/10 (type B) or h/14 (A); upright or 75 deg; practical minimum 2.5 mm on A3 | ISO 3098-0 | S |
| Title block | Fields (M = mandatory): legal owner M, identification number M, revision index O, date of issue M, sheet number M, title M, supplementary title O, creator M, approval person M, document type M, status O, paper size O, language O. Rev index A..Z then AA.., avoid I and O. Unique id within owner | ISO 7200:2004 | P |
| Projection | Show symbol only when several orthographic views are used; europe usually first angle | ISO 5456-2 | P (symbol exists), practice R |
| General tolerance | Linear, class f/m/c/v. Class m: 0.5-3: +-0.1; 3-6: +-0.1; 6-30: +-0.2; 30-120: +-0.3; 120-400: +-0.5; 400-1000: +-0.8; 1000-2000: +-1.2; 2000-4000: +-2.0. Angles m: <=10 mm leg +-1 deg ... >400 mm +-0 deg 5'. Indicate "ISO 2768-m" in/near the title block. Applies to metal-removal and sheet-formed parts, **not** to extruded profile cross-sections | ISO 2768-1:1989 | S (tables), P (scope) |
| Aluminium profiles | Tolerances on dimensions and form of extruded profiles up to 800 mm circumscribing circle; wall thickness classes A/B/C, open-end leg additions. Example (alloy group I, circle <=100 mm): wall >1.5-3 mm +-0.15; H 25-50 mm +-0.50 plus +-0.15 for open-end leg 20-30 mm. Check that EN AW-6060/6063 are group I in the standard | EN 755-9:2016 | P (tables), alloy group R |
| Powder coating | Architectural aluminium: Qualicoat class 1/2 min average 60 µm on significant surface, no single reading under 80% (48 µm); class 3 min 50 µm; chromium-free pretreatment is the norm. State process, RAL, gloss, thickness, standard and significant surfaces | Qualicoat spec | S |
| Revision control | New letter per released change; revision table row (rev, date, what changed, who); file name carries rev; old issues kept. Mark change areas on the sheet if the change is not obvious | ISO 7200 5.1 | P |

## NL / EN term list (working glossary; confirm with the supplier's own wording)
| NL | EN | | NL | EN |
|---|---|---|---|---|
| tekening / werktekening / productietekening | drawing / shop / manufacturing drawing | | poedercoaten | powder coating |
| offerte(aanvraag) | quotation (RFQ) | | voorbehandeling (chroomvrij) | pretreatment (chromium-free) |
| titelblok | title block | | laagdikte | film thickness |
| revisie / wijzigingsindex | revision | | zichtvlak | visible / significant surface |
| schaal | scale | | dekkend / mat / glans | opaque / matt / gloss |
| doorsnede | section | | blank (onbehandeld) | mill finish (untreated) |
| aanzicht | view | | spuiten, natlakken | wet paint |
| arcering | hatching | | anodiseren | anodising |
| maatvoering / maat | dimensioning / dimension | | verzinken | galvanising |
| niet op schaal | not to scale | | ophangpunt, contactpunt | hanging point, contact point |
| algemene toleranties | general tolerances | | maskeren / afdekken | masking |
| wanddikte | wall thickness | | bad- en ovenmaat | dip-tank / oven size |
| (strang)profiel, extrusieprofiel | extruded profile | | stuklijst | parts list / BOM |
| buigen, profielwalsen/ronden | bending, section rolling | | aantal / stuks | quantity / pcs |
| hartlijn | centre-line | | omhullende | envelope (bounding box) |
| binnenstraal / buitenstraal | inner / outer radius | | plat uitgelegd, uitslag | flat layout, developed (flat) pattern |
| gebogen / recht | bent / straight | | n.t.b. (nader te bepalen) | TBD |
| getekend door / goedgekeurd door | drawn by / approved by | | blad 1 van 1 | sheet 1 of 1 |
Set `"lang": "en"` in the spec for English labels.

## Tool facts and limits
- Output coordinates: sheet mm, origin top-left; views map model mm (y up) to the sheet with `origin` + `scale`.
- Embeds Bitstream Vera Sans (ships with reportlab) as the ISO 3098 stand-in: upright sans, capital height 2.5/3.5/5 mm
  honoured, but stroke weight is the font's, not exactly d = h/10 (deviation, acceptable for supplier PDFs).
- Implemented: frame, centring marks + grid (`iso` style only), title block (slim in `quote`, full + revision table in `iso`), projection symbol, line types, hatching,
  linear dimensions (auto text, outside arrows for small spans), leaders, notes, legend, tables, computed parts list,
  flat-laid arc bands with envelope, framed boxes. Not implemented: radius/angle dimensions, GD&T frames, surface-texture
  symbols, multi-sheet sets (one PDF per sheet; set `sheet_no`/`sheets_total`), DXF output, A4 portrait.
- Centring marks run 10 mm into the drawing space (ISO 5457 4.3 reading); `check_overlaps` treats them as keep-out zones.
- The checker is a screen, not a certificate: PASS means the machine-checkable items hold, not that the drawing is right.
- The projection symbol (`meta.projection`) is a simple frustum + two circles, not compared with the ISO 5456-2 figure; leave it out unless you draw several orthographic views.

## Sources (accessed 2026-10-19; P/S/R as in the cheat-sheet)
Primary text (standard previews/samples):
- ISO 5457:1999+A1:2010, sizes and layout of drawing sheets: https://cdn.standards.iteh.ai/samples/29017/e46c0ec5d98f470aab82dae76889f229/ISO-5457-1999.pdf (4.1-4.5, Table 1)
- ISO 7200:2004 data fields in title blocks: https://cdn.standards.iteh.ai/samples/35446/d3b0887cb4fa47f49f8718807d3b8903/ISO-7200-2004.pdf ; field table quoted at https://ecad-wiki.prostep.org/specifications/vec/guidelines/pdm-information
- ISO 5455:1979 / EN ISO 5455:1994 scales: https://pdfcoffee.com/iso-5455-1979-02-pdf-free.html ; https://standards.iteh.ai/catalog/standards/cen/c8481713-48f5-4746-9c99-03ab93cf6d71/en-iso-5455-1994
- ISO 128-50:2001 areas on cuts/sections (hatching, withdrawn, now ISO 128-3): https://cdn.standards.iteh.ai/samples/24240/aa3e220f4e2644c4a192c655dc10add8/ISO-128-50-2001.pdf ; ISO 128-3 status https://www.iso.org/standard/69130.html and ISO/TC 10 catalogue https://committee.iso.org/committee/45986/x/catalogue/ (128-2:2022 and 128-3:2022 current; 129-1:2018 + Amd 1:2020)
- EN 755-9:2016 profiles, tolerances on dimensions and form: https://cdn.standards.iteh.ai/samples/58646/eca258f4c97b420ba45f09d7c11a461d/SIST-EN-755-9-2016.pdf ; NEN edition https://www.nen.nl/en/nen-en-755-9-2016-en-220921
- ISO 2768-1:1989 scope/status: https://www.iso.org/standard/7748.html (reviewed 2022, "expected to be replaced by ISO 2768")
- ISO 5456-2:1996 projection methods: https://www.iso.org/standard/11502.html
Secondary (quote the standards; paywalled originals not read):
- ISO 128-2 line widths/ratios: https://blog.draftsperson.net/standard-colors-and-line-weights-in-cad ; https://cadsetterout.com/drawing-standards/line-weights ; https://architecturaldrawings.uk/guides/technical-drawings.html ; line-type summary https://kpt-bj.com/din-en-iso-128-2-e-2022-08-general-principles-of-technical-product-documentation-tpd-representation-part-2-lines-basic-rules-draft-1332747873.html (dash lengths NOT confirmed there; kept as R)
- ISO 3098 lettering: https://blog.draftsperson.net/text-heights-in-drawings ; https://en.wikipedia.org/wiki/Technical_lettering
- EN ISO 128 min line spacing 0.7 mm, 15 deg angles, text >= 2.5/3.5: https://sites.google.com/tktk.ee/virstem/fundamentals-of-modelling-and-engineering-graphics/5-standards/5-1-overview-of-standards
- ISO 129-1 dimensioning practice: https://mentorcnc.com/en/technical-drawing-training-lesson-6-dimensioning-rules-systems ; https://blog.draftsperson.net/metric-dimensioning-guide
- ISO 2768-1 tables: https://qualityforum.zeiss.com/migration/images/137_8bb2b6eeb6a9e6554d254c216a890c89.pdf
- Qualicoat film thickness: https://mertcanmetal.com/en/guide-to-qualicoat-and-powder-coating-standards-for-aluminum ; https://sundialpowdercoating.com/articles/what-is-qualicoat-certification
- Title-block / revision practice: https://blog.draftsperson.net/drawing-sheet-layout-metric ; https://roymech.co.uk/Useful_Tables/Drawing/Title_blocks.html
Not covered by any fetched source (labelled practice/judgement above): quotation-vs-manufacturing split, NL supplier wording, bend-tolerance expectations of NL benders.
