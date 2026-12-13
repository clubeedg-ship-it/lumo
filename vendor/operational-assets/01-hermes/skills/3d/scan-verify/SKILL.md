---
name: scan-verify
description: "Kira 3D: check a plan on site with a phone scan. Kira scan bundle (iPhone 17 Pro LiDAR, RoomPlan) or OBJ/PLY/GLB -> per-wall deviation report (cm), overlay, corrected DXF/plan.json, wall elevations (DXF + vector PDF 1:50). Runs automatically from a tailnet upload endpoint."
version: 1.0.0
author: platform-engineer (Hermes) for Kira Group
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [3d, scan, lidar, roomplan, dxf, survey, as-built, elevations, kira3d]
    category: 3d
    related_skills: [kira3d, plan-import, room-model, model-verify]
---

# scan-verify: a drawing checked on site

Turns "a drawing traced from an image" into "a drawing checked on site". A phone scan of the real space is
levelled, registered to the plan, and every wall face is measured. Deviations are reported in cm with PASS/FAIL,
the LLM approves corrections, a script applies them to the DXF / plan.json, and every wall gets an elevation
(length, height, openings with sill/head, ceiling). The corrected plan.json goes straight back into
`kira3d room-model` / `furnish-render`. Scripts do the geometry; **you (the LLM) judge and approve.**

## When to use
- A Kira scan bundle arrived (automatic: the server already ran the check; you read the result and approve).
- Someone sends an OBJ/PLY/GLB/USDZ(usda)/RoomPlan JSON scan with a plan (DXF or kira3d plan.json).
- Before construction/ordering on a plan that was traced from an image or sketch.

## Automatic path (nobody runs a command)
`iPhone app -> POST http://100.68.94.38:8790/scan (tailnet only, bearer token) -> ~/kira3d-jobs/scan-inbox/`
-> job `~/kira3d-jobs/scan-jobs/<job_id>/`: `out/report.md`, `out/overlay.png`, `out/elevations/elevations.pdf`,
`corrected_proposal/plan_corrected.dxf` (only if walls fail; a PROPOSAL, the source plan is never touched)
-> a short result text is queued in `~/kira3d-jobs/scan-jobs/_notify/pending/<job_id>.txt` (also `<job>/notify.txt`)
-> a Hermes no-agent cron runs `kira3d_scan_notify.py` every 2 min and delivers that text to the Kira Group
Telegram chat (`telegram:-1004471651439`).
**Delivery needs the cron in the profile that owns the Telegram gateway (default profile).** The copy created in
the platform-engineer profile (`kira3d-scan-notify`, id 83d5f993b26b) is PAUSED because that profile has no Telegram
platform (`delivery_failed: platform 'telegram' not configured/enabled`). To enable, as the default profile:
```
cp ~/.hermes/skills/3d/scan-verify/scripts/scan_notify.py ~/.hermes/scripts/kira3d_scan_notify.py
hermes cron create "every 2m" --name kira3d-scan-notify --script kira3d_scan_notify.py --no-agent \
  --deliver telegram:-1004471651439 --failure-deliver local        # add :<topic_id> to post in a topic
```
then remove the paused platform-engineer copy. Until then results wait in `_notify/pending/` (nothing is lost).
- Service: `systemctl --user status kira3d-scan` (unit `~/.config/systemd/user/kira3d-scan.service`).
- Config `~/.config/kira3d/scan-server.json`; token `~/.config/kira3d/scan-token` (mode 600, never paste it in chat).
- Project -> plan map: `~/kira3d-jobs/projects.json` (`manifest.project` -> plan path). Add new projects there.
- API: `POST /scan` (multipart field `file`), `GET /scan/<job_id>` (status + file links),
  `GET /scan/<job_id>/files/<path>`, `GET /health`. Zips copied into the inbox by other means are picked up too.
- Bundle format: `references/kira-scan-bundle-v1.md` (shared with the iPhone app card; don't change it alone).

## Commands (`/home/otavio/opt/bin/kira3d ...`; last stdout line JSON; exit 0 ok / 2 check failed or bad input / 1 error)
| command | does |
|---|---|
| `kira3d scan-check --plan P --scan S --out D [--level L] [--room R]` | full check: report.json/.md, overlay.png, corrections.json, elevations/ |
| `kira3d scan-check --scan bundle.zip --out D` | bundle: plan from projects.json, level/room from manifest |
| `... --tol-mm 20 --slice-height 1.0 --slice-band 0.2 --search 0.30` | tolerance, horizontal slice, face search window |
| `... --scale-ref "living.W\|living.E=5000"` / `pair:x,y,z;x,y,z=3125` / `height=2600` / `controls.csv` | scale for unscaled (video/photogrammetry) scans |
| `... --controls controls.csv` | laser-meter measurements; override the scan |
| `kira3d scan-correct --report D/report.json --approve corrections.json\|all-fail\|F1,F2 --out C` | apply APPROVED shifts -> corrected DXF / plan.json + diff.md |
| `kira3d scan-synth --plan P --out scan.ply --move FACE=50 [--scale 0.97] [--bundle DIR --project X]` | synthetic scan / bundle for tests |
| `kira3d scan-pdf-scale --elevations D/elevations/elevations.json` | measure the elevation PDF scale from the PDF itself |
| `kira3d scan-serve` | the upload endpoint + job runner (normally via systemd) |
Acceptance suite: `~/opt/kira3d-venv/bin/python ~/.hermes/skills/3d/scan-verify/tests/acceptance.py --out <dir>`.

## Your procedure as the LLM (after a check ran)
1. Read `report.md` and look at `overlay.png` (green PASS, red FAIL, grey not seen; labels = face offset in cm).
2. Sanity gates before trusting any FAIL: registration `inlier_frac_3cm` > 0.6 and `ambiguity` < 0.9; `scale.true_scale`
   true (else the scan is unscaled or the plan scale is off: ask for a laser control); face `coverage` ≥ 0.3;
   `noise_sd_mm` < 10. A wall with `rotation_mm_over_length` large but small offset is out of square, not moved.
3. For each FAIL decide: real deviation (approve), clutter/glass artefact (reject, note), or "needs laser"
   (2-4 cm FAILs are at the LiDAR noise floor: ask for a `controls.csv` row before approving).
4. Edit `corrections.json`: `approved: true` (optionally adjust `shift_mm` to a laser value), then
   `kira3d scan-correct --report ... --approve corrections.json --out ...`. Check `diff.md`: only the approved faces
   moved, only dimensions ending on them changed, DXF audit 0 errors.
5. plan.json plans: run `kira3d room-model --spec <out>/plan_corrected.json --out ...` and continue the normal
   design flow. Foreign DXFs: use the plan-import skill on `plan_corrected.dxf`.
6. Report gaps flagged `SCAN_ONLY gap`: unplanned opening OR unscanned patch. Look at `photos/` if present; never
   invent an opening.

## What the scripts measure (method)
- Import: trimesh (OBJ/PLY/GLB/GLTF), own RoomPlan CapturedRoom JSON parser (walls/doors/windows/openings; 4x4
  column-major ARKit transforms), own minimal USDA/USDZ reader (binary USDC is not read: usd-core is not OSI-licensed;
  bundles carry room.json + mesh.ply anyway). Y-up -> Z-up; area-weighted surface sampling (~700 pts/m²).
  `mesh.ply` is the measuring geometry. RoomPlan JSON / USDZ alone is a COARSE fallback (parametric planes, no
  columns, no floor in USDZ): on the synthetic winkel it found the moved wall (+57.6 / +48.9 mm for 50) but with
  registration inliers 0.42-0.78 and occasional false faces. Treat such reports as indicative only.
- Level: floor = lowest large upward-facing plane, SVD plane fit, rotate to +Z (tilt removed), floor at z = 0.
- Walls: samples with horizontal normals; slice at `--slice-height` ± band.
- Register: dominant wall direction (mod 90°) + FFT cross-correlation of rasters (4 rotations x normal sign) ->
  robust point-to-line ICP (Tukey, annealed 0.6 m -> 3 cm). Moved walls fall out as outliers. Per level: one scan
  per level; levels in the DXF are found as clusters of room outlines and named from their labels.
- Faces: the plan faces a scanner can see (DXF: `outline_VVO` rooms + `columns`/`walls` solids, clipped to free
  space; plan.json: room net polygons). Per face: points within ±`search` with matching signed normal -> nearest
  histogram peak -> line fit -> offset (outward +), rotation over length, plumb, coverage, noise.
- Dimensions: DXF DIMENSION defpoints (or plan.json room net width/depth) are moved with their faces (corners =
  intersection of both scanned faces) -> scan value. Dimensions on unscanned faces = NOT_MEASURED.
- Ceilings: downward-facing samples per room, per height label zone (nearest `h=` label).
- Openings: empty cells in the wall-surface occupancy grid, edges refined from the point density (±1 cm on test
  data), matched to plan openings and RoomPlan doors/windows.
- Scale: LiDAR/RoomPlan assumed metric; a similarity fit reports `plan_fit_scale`. `--scale-ref` solves the scale
  from laser references (median of refs), then re-registers rigidly.
- Correction (DXF, "face" mode): every vertex on the face line moves; corners slide along the adjacent edge;
  DIMENSIONs re-rendered; TEXT untouched. plan.json: the wall centreline moves (thickness kept).
- Elevations: per wall ≥ 1 m, viewed from the room, DXF model space in mm + paperspace "A3 1-50" viewport,
  vector PDF via ezdxf drawing + PyMuPDF at paper scale 1:1. 1:100 if the wall does not fit A3 at 1:50.

## Capture procedure (iPhone 17 Pro LiDAR, Kira app)
1. **LiDAR, not video.** Use the LiDAR capture (RoomPlan + scene mesh). Video/photogrammetry has no true scale and
   needs at least 2 laser references (`--scale-ref`); expect 0.5-1 % residual scale error even then.
2. **One room or zone per scan**, at most about 9 x 9 m and under 5 minutes (Apple's RoomPlan guidance). Split large
   spaces (the winkel shop, 16 m walls) into overlapping zones and give each bundle the room name.
3. **Stay within 3 m of the surface you capture** (sensor range 5 m, density falls steeply with distance). Walk the
   perimeter slowly, phone at chest height, pause 1-2 s at every corner, close the loop where you started.
4. **Overlap**: sweep each wall from floor to ceiling. Cover the 1.0 m slice height everywhere (it is the reference
   line) and the ceiling of every room. Return to the start corner so tracking drift is closed.
5. **Light**: normal room lighting (LiDAR works in the dark, but tracking and RoomPlan classification use the camera).
   Avoid direct sun on walls.
6. **Glass, mirrors, polished metal, black surfaces** give holes or ghost surfaces behind them. Cover mirrors if
   possible, scan windows from an angle, and expect those walls to come back as NO_DATA or gaps: measure them with
   the laser meter instead.
7. **Clutter**: open furniture doors closed, move loose items away from walls where possible; anything within 30 cm
   in front of a wall can disturb that wall's fit (the check ignores surfaces further away).
8. **Laser controls (always, 2-4 per room)**: one long wall-to-wall distance in each direction at about 1.0 m height,
   the floor-to-ceiling height, and any dimension that a FAIL would hinge on. Enter them in the app's
   `controls.csv` as `label,value_mm,note` with labels `D07` (plan dimension id), `living.W|living.E`
   (wall to wall, face ids from the report/overlay) or `height:<room>`. Controls override the scan in the report.
9. Doors: leave them open (so the opening is seen as an opening), note any that must stay closed.

## Realistic accuracy (plan with these numbers)
- iPhone/iPad LiDAR: about ±1 cm absolute on objects larger than 10 cm, about ±10 cm over a 130 m scene,
  repeat scans differ by about 2 cm on average, range up to 5 m (Luetzenburg, Kroon & Bjørk 2021, Scientific
  Reports 11:22221, doi:10.1038/s41598-021-01763-9). Apple names mirrors, glass, dark surfaces and high ceilings as
  the hard cases for RoomPlan and recommends single rooms up to about 9 x 9 m (WWDC22 session 10127).
- So for a room scanned close up: wall position ±1-2 cm, room width ±1-3 cm, ceiling height ±1-2 cm (worse above
  about 4 m), opening edges ±1-2 cm. Long walls / large spaces: 3-5 cm, growing with scan length (drift).
- Tool error on synthetic data with ±1 cm vertex noise (no sensor drift): moved wall measured 50.0-50.4 mm for
  50 mm; all other walls within ±2.3 mm; opening jambs/sill/head within 13 mm; scale-ref residual ≤ 0.02 %.
- Consequences: the default ±2 cm tolerance sits at the sensor's noise floor. Deviations ≥ 5 cm are reliably real;
  2-4 cm FAILs need a laser control before you approve them. Never approve a correction from a scan whose
  registration or scale gate failed. The scan is not a structural survey: it does not show wall thickness,
  hidden structure, levels between storeys, or anything behind finishes.

## Outputs (job / --out directory)
`report.json` (machine), `report.md` (human), `overlay.png`, `corrections.json` (proposals, approved=false),
`elevations/E##_<face>.dxf|.pdf`, `elevations/elevations.pdf` (all walls), `elevations/elevations.json`
(+ measured PDF scale per sheet), `bundle/` (extracted mesh). scan-correct: `plan_corrected.dxf` /
`plan_corrected.json`, `diff.json`, `diff.md`.

## Failure modes
- `only N wall samples in the slice`: wrong up axis or units -> `--up z` / `--units-scale 0.01`.
- registration `inlier_frac_3cm` < 0.6 or ambiguity ≥ 0.9: scan covers too little of the level, or the wrong level;
  pass `--level`/`--room`, or rescan with more walls.
- `scale ... NOT consistent`: unscaled scan or a plan drawn at the wrong scale -> laser `--scale-ref`.
- Many NO_DATA faces: scan does not cover them (fine), or `--search` too small for a badly traced plan (try 0.5).
- Server: `journalctl --user -u kira3d-scan`; rejected uploads land in `scan-inbox/_rejected/` with a `.why.txt`.

## Dependencies and licences (OSI-approved only; server-side)
| dependency | licence | used for |
|---|---|---|
| Python 3.12 stdlib (http.server, zipfile, mmap, json) | PSF-2.0 | upload server, bundle handling, notifier |
| numpy 2.5.4 | BSD-3-Clause | all geometry |
| trimesh 5.1.1 | MIT | OBJ/PLY/GLB/GLTF import, PLY export |
| shapely 2.2.0 | BSD-3-Clause | polygons, clipping |
| ezdxf 1.4.5 | MIT | DXF read/write, DIMENSIONs, audit, drawing add-on |
| PyMuPDF 1.28.2 | AGPL-3.0 (OSI) | vector PDF backend + PDF scale measurement (used server-side, unmodified) |
| Pillow 12.3.0 | MIT-CMU (HPND, OSI) | overlay PNG |
| jsonschema / PyYAML / kira3d_core | MIT | reuse of kira3d spec loader/resolver/exporter |
| systemd (user unit), Tailscale (BSD-3-Clause client) | LGPL-2.1+ / BSD-3 | service supervision, tailnet-only reachability |
Not used: usd-core / OpenUSD (Pixar TOST licence, not OSI-approved), any SaaS, MCP or paid app.
All code in this skill is original (MIT).
