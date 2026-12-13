# Actual Couture modelling and research tools

All paths below are relative to the project root. Scripts run locally, without delegation, prices or service changes.

## `build-indicative-shell.py` — build / verify a schematic shell

Runtime: `~/opt/bin/kira-blender` (existing Blender installation).
Input: approved `design/shell-v01/shell-spec.json` plus its linked public-map polygon.
Output: editable Blender, GLB, two raw previews and build checks in the requested output directory.

```sh
~/opt/bin/kira-blender -b -t 4 --python-exit-code 1 \
  --python tools/build-indicative-shell.py -- \
  --spec design/shell-v01/shell-spec.json --out design/shell-v01/output
```

Reopen the saved `.blend` and pass the same arguments plus `--verify`. The adapter uses zero-thickness boundary sheets because real wall construction is unknown; it avoids the wall-centreline/thickness assumptions required by the normal room-model CLI.

## `finalize-indicative-shell.py` — verify export / annotate / package

Runtime: `~/opt/kira3d-venv/bin/python`.
Requires a completed build and native reopen check. Independently loads the GLB, checks dimensions, annotates the actual renders and verifies the ZIP.

```sh
~/opt/kira3d-venv/bin/python tools/finalize-indicative-shell.py \
  --spec design/shell-v01/shell-spec.json --out design/shell-v01/output
```

## `build-building-reference.py` — convert / verify public 3DBAG exterior

Runtime: existing Blender wrapper. Reuses material, camera and mesh helpers from the indicative-shell builder.
Input: a retrieved exact-ID 3DBAG CityJSON response for Langestraat 14.
Output: exterior-only `.blend`, `.glb`, raw illustration and source-matching checks.
No interior floor levels, openings, stairs, ceiling heights or furniture are inferred.

```sh
~/opt/bin/kira-blender -b -t 4 --python-exit-code 1 \
  --python tools/build-building-reference.py -- \
  --source inputs/amersfoort-research/3DBAG-Langestraat-14-building.json \
  --out design/amersfoort-building-reference-v01
```

Reopen the saved `.blend` with the same script/arguments plus `--verify`.

## `finalize-building-reference.py` — verify / draw evidence sheets / package

Runtime: `~/opt/kira3d-venv/bin/python`.
Requires the native reopen check, BAG source records and orthophoto input/request bounds.
Output: independently checked GLB, annotated exterior/footprint/aerial sheets, PDF, README, checks and ZIP.

```sh
~/opt/kira3d-venv/bin/python tools/finalize-building-reference.py --root "$PWD"
```

## Public mall-map extraction

`research/extract-public-map.py` extracts the named unit polygon, renders mall/context/outline sheets and optionally compares a verified BAG address-area record. See `research/PUBLIC-PLAN-RESEARCH.md` for the exact source chain and command.

## `prepare-building-viewer.py` — stage public model and evidence

Runtime: the default Python interpreter. Stages only the public building model, reference illustrations and exact source records in `viewer/`, using content-hashed asset names. The entire project folder is never published.

```sh
python tools/prepare-building-viewer.py
oopuo add actual-couture --dir "$PWD/viewer" --noindex
```

Live viewer: https://actual-couture.oopuo.nl/

Browser verification (requires the project-local `tools/web-check/node_modules/playwright`):

```sh
node tools/web-check/verify-viewer.mjs https://actual-couture.oopuo.nl/
```

This exercises a real GLB load, source-model dimensions, desktop mouse orbit, top/reset/rotation controls and desktop/mobile viewport layouts. Screenshots and reports go into `verification/viewer/`, not the public site. The browser executable is the already-installed Chromium under `~/.cache/ms-playwright/`.

## `build-measured-interior-2d.py` — transcribe / check / draw a 2D review

Runtime: `~/opt/kira3d-venv/bin/python` (ReportLab, ezdxf, PyMuPDF, Pillow).
Input: `design/interior-2d-v01/transcription.json`, with one sequential record per source mark, original-pixel boxes and explicit ambiguous/excluded values. Originals are retained unchanged in `inputs/measured-interior/originals/`.

```sh
~/opt/kira3d-venv/bin/python tools/build-measured-interior-2d.py \
  --spec design/interior-2d-v01/transcription.json
```

Output: a 2D review PDF/DXF, a numbered source/register PDF, CSV/JSON, annotated photographs, calculation checks and ZIP. The main plan is NTS source topology; only labelled local details have metric geometry. NTS, conditional and measured-local CAD layers are segregated. There is no closed room/area polygon and no floor area calculation.

Checks: exact sequential register coverage, source boxes within original images, PDF literal/ID coverage, DXF audit and reopened native dimension values. `artifact_status=PASS` is distinct from `geometry_status=UNDERDETERMINED`; unresolved R1–R4 block a final measured interior plan and interior 3D. No public site or existing 3D file is changed.

## `add-interior-elevations.py` — supplement the 2D set with the supplied profile

```sh
~/opt/kira3d-venv/bin/python tools/add-interior-elevations.py --root "$PWD"
```

Reads the existing v01 transcription and released plan, then writes to `design/interior-2d-v02/output/`: a left-wall elevation/profile sheet, combined plan+elevation PDF, combined DXF, preview and checked ZIP. v01 is preserved and hash-checked. Unknown profile stations remain NTS; the five separate local clear-height gauges are metric, not additional wall elevations. Reopened DXF dimension values and original-plan-page raster identity are checked. No interior 3D is produced.

## Gate

A successful check proves that the delivered geometry matches its stated input. It does not turn public visitor-map geometry, reconstructed roof data or provisional values into measured interior data. Neither modelling route is authorised as a construction or quantity-take-off basis.
