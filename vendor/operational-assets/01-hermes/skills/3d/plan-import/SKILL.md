---
name: plan-import
description: "Kira 3D: import a DXF floor plan (ezdxf) into plan.json/layout.json, inspect unknown DXFs (layers + PNG preview), export layered DXF R2018, round-trip compare."
version: 1.0.0
author: platform-engineer (Hermes) for Kira Group
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [3d, dxf, cad, floor-plan, import, ezdxf]
    category: 3d
    related_skills: [kira3d, room-model, model-verify]
---

# plan-import — DXF ⇄ Kira3D spec

## When to use
- A client/architect sends a DXF floor plan → turn it into `plan.json` (+ `layout.json`) to model it.
- A contractor needs a CAD plan → export the spec as DXF R2018 (also produced by every build as `plan.dxf`).
- Prove a file survives the trip: spec → DXF → spec with zero differences.
DWG: convert to DXF outside this toolchain first (ask the user; DWG support is a pending decision).

## Commands (`/home/otavio/opt/bin/kira3d …`; all: last stdout line JSON, exit 0 ok / 2 check failed / 1 error)
| command | does |
|---|---|
| `kira3d dxf-inspect --dxf in.dxf --out insp/` | layers × entity counts, `$INSUNITS`, extents, texts, closed polylines → `insp/dxf_inspect.json` + `insp/dxf_preview.png` (look at it) |
| `kira3d dxf-import --dxf in.dxf --out imp/` | → `imp/plan.json`, `imp/layout.json`, `imp/import_report.json` |
| `kira3d dxf-import … --units mm --layer-rooms ROOMS --layer-doors PORTAS --wall-height 2.8` | map foreign layer names / units / heights |
| `kira3d dxf-import … --reference plan.json --reference-layout layout.json` | round-trip compare (FAIL → exit 2 with `differences`) |
| `kira3d dxf-export --spec plan.json --layout layout.json --out plan.dxf [--unit mm]` | layered DXF R2018 (audited, 0 errors) |

## Layer convention read by the importer (defaults; override with `--layer-*`)
| layer | entities | meaning |
|---|---|---|
| `A-AREA` | closed LWPOLYLINE/POLYLINE | **room wall-centreline polygons** (required) |
| `A-AREA-IDEN` | TEXT/MTEXT inside room | `id|Room name` (else room1..n) |
| `A-DOOR` | ARC | centre = hinge, radius = width; one end on the wall line (closed), other end in the room it opens into |
| `A-DOOR-IDEN` | TEXT near door | `id|h=2100` |
| `A-GLAZ` | LINE (or polyline: longest segment) | window along the wall, length = width |
| `A-GLAZ-IDEN` | TEXT near window | `id|sill=900|h=1400` |
| `A-FURN` | closed polylines | furniture footprints |
| `A-FURN-IDEN` | TEXT inside footprint | `id:type@facing_deg|w=|d=|h=|z0=` |
| `A-ANNO-META` | TEXT | `KIRA3D|wall_height=2700|exterior_wall_thickness=200|interior_wall_thickness=120` |
Units from `$INSUNITS` (mm/cm/m); unitless drawings are guessed (extents > 300 → mm) and reported.

## Procedure for a foreign DXF (architect's drawing with only wall lines)
1. `kira3d dxf-inspect` → read `layers`, `insunits`, `texts`; open `dxf_preview.png`.
2. If it already has closed room polylines + door arcs: map layers with `--layer-*` flags and import.
3. If it has only wall lines (common): **you** trace it. Read coordinates from `dxf_inspect.json`
   (`closed_polylines`, texts) and the preview, then write plan.json by hand with centreline polygons
   (wall line pairs → centreline = midpoint), doors at arc positions, windows at glazing lines.
   Then `room-model --no-blender` and compare `plan_2d.png` with `dxf_preview.png` side by side.
4. Always set `provenance` (source file, confidence) and `target` sizes from the drawing's dimensions.
5. Run `model-verify` after building.

## Failure modes
- `no closed polylines on room layer 'A-AREA'` → wrong layer or walls-only drawing (see step 3).
- Doors not found → door blocks (INSERT) instead of ARCs: explode them in CAD, or add doors by hand.
- Furniture `unknown type` → becomes `box`, listed in `warnings`.
- Room ids are slugified lower-case (`Living Room` → `living-room`).
- Round-trip `differences` list exact fields (id, field, values) — fix the exporter input or the layers.

## Measured-sketch supplements

When a source sketch includes both a plan and a wall/ceiling profile, include both drawn 2D views in the review set. Listing the heights in a register does not deliver an elevation (nano correction, 2026-12-12). Keep undimensioned profile stations explicitly schematic; isolated metric height gauges are supporting records, not invented additional wall elevations. Preserve released files when adding the omitted sheet.

## Limits
Reads LINE/LWPOLYLINE/POLYLINE/ARC/TEXT/MTEXT in modelspace; ignores blocks/hatches/xrefs/paperspace.
No automatic room detection from raw wall lines (by design: the LLM traces, the scripts verify).
Colours/materials/targets are not stored in DXF (they live in plan.json).
