---
name: room-model
description: "Kira 3D: plan.json (rooms, walls, doors, windows; m or mm) -> parametric model: IFC4 (IfcWall/IfcDoor/IfcWindow/IfcSpace), GLB, .blend, DXF R2018, 2D plan PNG."
version: 1.0.0
author: platform-engineer (Hermes) for Kira Group
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [3d, bim, ifc, blender, floor-plan, interior-design, architecture]
    category: 3d
    related_skills: [kira3d, furnish-render, plan-import, model-verify]
---

# room-model — brief → parametric building shell

Architect's name for this step: `plan-to-rooms`. Core reference: `3d/kira3d` (spec format, install, contract).

## When to use
- A client brief or sketch describes rooms (sizes, ceiling height, doors, windows) and you need a
  measurable 3D model and/or contractor files (IFC4 for BIM, DXF for CAD).
- Before furnishing: get the shell right first (sizes, openings), then hand over to `furnish-render`.
- From a DXF: run `plan-import` first, then this.

## Inputs → outputs
IN: `plan.json` (see `~/.hermes/skills/3d/kira3d/references/spec-format.md`). Furniture in it is ignored here.
OUT (in `--out DIR`):
| file | what |
|---|---|
| `model.ifc` | IFC4: IfcProject/Site/Building/Storey, IfcWall (+Qto, IsExternal), IfcOpeningElement voids, IfcDoor/IfcWindow fillings, IfcSpace (+NetFloorArea), IfcSlab |
| `model.glb` | client web preview (Y-up glTF, flat PBR colours, no ceilings) |
| `model.blend` | Blender scene with cameras `plan`, `axo`, `eye:<room>` ready to render |
| `plan.dxf` | DXF R2018, mm, AIA layers (A-WALL, A-AREA, A-DOOR, A-GLAZ, A-ANNO-DIMS…) |
| `plan_2d.png` | instant annotated plan (net sizes, areas, swings) — look at it |
| `resolved.json` | derived walls/openings/net polygons (read-only; never edit) |
| `build_report.json` | counts, net room sizes, timings |

## Procedure
1. Write `plan.json` (units mm). Room polygons = **wall centrelines**; choose centreline sizes so the
   *net* sizes match the brief (net = centreline − half wall each side). Add `target` with the brief's
   clear dimensions so verification checks them.
2. Fast check without Blender (~2 s): 
   `/home/otavio/opt/bin/kira3d room-model --spec plan.json --out out/ --no-blender`
   Read the printed `net W x D` lines; look at `out/plan_2d.png`. Exit 2 → fix JSON per `errors`.
3. Full build (~10–20 s, adds .blend/.glb):
   `/home/otavio/opt/bin/kira3d room-model --spec plan.json --out out/`
   Optional quick look: `--render preview --views plan,axo` (~1 min/view).
4. Verify (hard numeric gates): `/home/otavio/opt/bin/kira3d verify --spec plan.json --model-dir out/ --out out/verify --render none`
5. Continue with `furnish-render` using the same plan.json + a layout.json.

## Failure modes → fix
- `rooms X and Y overlap` → centreline polygons must only share edges.
- `door D: 'at' ... not on any wall centreline` → `at` must lie on a room edge (≤0.3 m).
- `runs past the end of WALLnn` → opening wider than the wall run, or `at` too close to a corner.
- `opens_into 'x' is not adjacent` → that room is not on either side of the wall at `at`.
- `top exceeds wall height` → sill + height > wall_height.
- Schema errors list the JSON path (`rooms/1/rect: ...`). Unknown keys are rejected on purpose.
- Exit 1 `Blender step failed` → read `out/logs/blender_build.log`; run `kira3d doctor`.

## Limits
Single storey; straight walls (orthogonal tested; angled supported by the math but untested);
flat ceiling at one height; no stairs, roofs, columns, beams, MEP; T/L junctions are clean, `+` crossings
of two continuous walls overlap (cosmetic). IFC door/window geometry uses IfcOpenShell's parametric
lining/panel representation (generic, not manufacturer-specific). DWG output is not provided (DXF instead).
