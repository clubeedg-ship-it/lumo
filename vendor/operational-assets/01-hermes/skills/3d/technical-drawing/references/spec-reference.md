# tdraw spec reference

JSON file. Sheet coordinates are millimetres, origin top-left of the trimmed sheet, y down. Drawing space on A3 is
x 20..410, y 10..287. Keep clear of the centring marks (x=210 at y 10..20 and 277..287; y=148.5 at x 20..30 and 400..410).
Text sizes are capital heights in mm (ISO 3098): 2.5 default, 3.5 headings, 5 title.

## Top level
| key | meaning |
|---|---|
| `lang` | `nl` (default) or `en`: labels in title block, schedule headers |
| `sheet` | `{"size": "A3", "style": "quote"}`; A0..A4, landscape only. `style`: `quote` (default) = frame + slim title block (title, doc no, rev, date, scale, sheet, status, owner/address, tolerance, projection), no centring marks/grid/size label/revision table/creator/approver. `iso` = full ISO 5457/7200 border (centring marks, `grid` true/false, 180x50 title block + revision table). Use `iso` only if the recipient asks for a formal ISO sheet |
| `line_group` | wide line width (default 0.5); narrow = half. Must be in the ISO series (0.5/0.25, 0.7/0.35, 1/0.5) |
| `output` | `{"basename": "...", "dpi": 150}` |
| `meta` | title-block data, see below |
| `profile_width`, `profile_height`, `round_to` | band width of bent parts (mm), profile height for the envelope column, envelope round-up step (10) |
| `parts` | `{"bent": [{"id","qty","R","L","remark"}], "straight": [{"id","qty","L","remark"}]}`; R = centre-line radius, L = centre-line length (mm) |
| `vars` | extra variables. Numbers, or strings starting with `=` evaluated safely (+ - * / ** % ceil floor round sqrt sin cos pi min max abs, other vars) |
| `views` | `{"sec": {"origin": [x, y], "scale": 2.0, "ydir": "up"}}`: maps model mm to sheet mm |
| `elements` | ordered list, each `{"type": ..., ...}` |
| `strict` | true: exit code 1 when tdraw printed any WARN |

Auto variables: `n_bent n_straight n_tot m_bent m_straight m_tot` (pieces, metres), `ang_<id>` (deg), `ew_<id> eh_<id>` (rounded envelope).
Templates in any text: `{m_tot:nl1}` comma decimal with 1 decimal, `{n_tot}`, `{area:nl3}`.

## meta (ISO 7200 fields)
`owner` (legal owner, M), `address`, `title` (M), `subtitle`, `project`, `doc_type` (M), `doc_no` (M, unique), `revision`
(A, B ... avoid I/O), `date` (YYYY-MM-DD), `status`, `scale` (all scales used, e.g. `2:1 · 1:20`), `creator` (M), `approver` (M),
`tolerances` (e.g. `ISO 2768-1 m / EN 755-9`), `sheet_no`, `sheets_total`, `projection` (`first`|`third`, only when you draw orthographic views),
`revisions` list of `{"rev","date","desc","by"}` (last 5 shown). Fields that overflow are shrunk to 1.8 mm, then WARN.

## Element types
- `text`: `x y text h bold italic align(l|c|r) rot gray view`
- `line`: `x1 y1 x2 y2 ltype w view`
- `polygon`: `pts [[x,y]..]` or `profile {"kind": u|l|rect_tube|flat, b,h,t}`; `hatch true`, `hatch_spacing` (mm on sheet, >= 0.7), `ltype`, `close`, `fill`, `view`
- `rect`: `x y w h ltype view`
- `dim_h`: `x1 x2 ref_y off [ref_y2] [text] [no_ext] [decimals] [txt_pos:"out"] [view]` ref_y = edge where extension lines start, `off` = sheet mm of dimension line from it (negative = up)
- `dim_v`: `y1 y2 ref_x off ...` (negative off = left). Text value is computed from the coordinates (model mm) unless `text` is given; `(24)` style reference dims via `text`
- `leader`: `pts [[x,y]..] text` (arrow at the first point)
- `notes`: `x y w items[] title h leading` numbered, wrapped
- `legend`: `x y w items [{ltype, text, sample_w, italic}]`
- `table`: `x y title columns[{title,w,align}] rows total h row_h head_h` (header `\n` for two lines)
- `schedule`: parts list computed from `parts` (type, shape, qty, R, L, angle, envelope, total m) + totals; options `widths row_h head_h total_remark`
- `bent_parts`: `x y w scale order gap_x gap_y` flat-laid arc bands, dashed envelope, two envelope dimensions, flows left to right in a region of width `w`
- `box`: `x y w title lines[] leading`: framed summary

## Line types (`ltype`)
`continuous_narrow` 01.1, `continuous_wide` 01.2, `continuous_xwide` 01.3, `dashed_narrow` 02.1, `dashed_wide` 02.2, `chain_narrow` 04.1,
`chain_wide` 04.2 (coating / special-requirement zone), `phantom_narrow` 05.1, `frame` (0.7 mm).

## Layout workflow
1. Place blocks by coordinates; run; tdraw prints `WARN: blocks overlap` / `overflow` for notes, tables, boxes, title block and centring-mark keep-outs.
2. Open the PNG, check by eye; iterate on coordinates.
3. `--check` runs check_drawing.py; exit code 1 on any FAIL.
