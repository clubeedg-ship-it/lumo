---
name: kira3d
description: "Kira 3D toolchain core: spec format (plan.json/layout.json), install, doctor, CLI contract for room-model / furnish-render / plan-import / model-verify."
version: 1.0.0
author: platform-engineer (Hermes) for Kira Group
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [3d, bim, ifc, blender, cycles, interior-design, architecture, dxf, glb]
    category: 3d
---

# kira3d — headless 3D modeling toolchain (core)

Kira Group (interior design + building) 3D capability for agents. **You (the LLM) reason and edit
small JSON files; deterministic scripts produce every artefact.** No MCP, no SaaS, no GPU, no display.

Skills in this family (load the one you need):

| Skill | Use it to | Main command |
|---|---|---|
| `3d/room-model` | brief → rooms/walls/doors/windows → IFC4 + GLB + .blend + DXF | `kira3d room-model` |
| `3d/furnish-render` | place furniture/lights, PBR materials, Cycles CPU stills | `kira3d furnish-render` |
| `3d/plan-import` | DXF floor plan → plan.json (+ DXF export / round-trip) | `kira3d dxf-import` |
| `3d/model-verify` | numeric PASS/FAIL gates + images for your visual check | `kira3d verify` |

CLI: `/home/otavio/opt/bin/kira3d <command> --help` (symlink to `scripts/kira3d.sh`).

## When to use
Any request to model, furnish, visualise, check or exchange (IFC/DXF/GLB) an interior or small
building: apartments, rooms, studios, kitchens, bathrooms, single-storey layouts.

## Source of truth (decision D1)
Only two files are hand/LLM-edited, everything else is derived and can be deleted/regenerated:
- `plan.json` — rooms, doors, windows, defaults, render prefs (units `"mm"` or `"m"`, Z-up)
- `layout.json` — furniture/lighting list (optional; can also live inside plan.json as `furniture`)

Full format: `references/spec-format.md`. Worked example: `examples/demo_apartment/{plan,layout}.json`.
Key rules (read before writing a spec):
1. **Room polygons are WALL CENTRELINES**, not inner faces. Adjacent rooms share edges exactly.
   Walls are derived automatically: shared edge → interior wall, unshared → exterior wall; a straight
   run mixing both takes the thicker value. Net (inner-face) size = centreline minus half-walls; put the
   client's clear dimensions in `target` and check the printed `net` sizes.
   Example: 5.0 m clear living, 200 mm exterior walls → centreline 5.0 + 0.1 + 0.1 = 5.2 m.
2. Doors/windows are placed by `at: [x, y]` = a point on the wall centreline (centre of the opening).
3. Doors: `opens_into` (room id or `exterior`) + `hinge: min|max` (end with the smaller/larger
   coordinate along the wall) or `hinge_at: [x,y]`.
4. Furniture: `center` + `facing` (N/E/S/W or degrees; direction the FRONT faces, N = +Y) **or**
   `anchor: {wall: N|E|S|W, along: 0..1, gap}` (back against that wall of the room's net bbox).
   `along` is a fraction of the item's centre TRAVEL range (0 = flush west/south corner, 1 = flush
   east/north corner), NOT of the wall length: `along = (wanted_centre − w/2) / (L − w)`. Worked
   example in `references/spec-format.md`. For items placed side by side, use `center`.

## CLI contract (decision D7)
Every command: last stdout line is one JSON object `{"ok": ...}`.
Exit **0** ok · **2** spec invalid or check failed → read `errors`/`failures`, fix the JSON, rerun ·
**1** tool/runtime error → read the log path in the message; do not loop more than twice.

## Install / environment (receipt: `references/install-receipt.md`)
- Blender 4.5.14 LTS official tarball `~/opt/blender` (sha256-verified), Python 3.11 inside Blender.
- Wrapper `~/opt/bin/kira-blender`: adds user-space X/GL libs, `--factory-startup`, no display.
- Venv `~/opt/kira3d-venv` (Python 3.12 via uv): ifcopenshell 0.9.0.post1, trimesh 5.1.1, ezdxf 1.4.5,
  shapely 2.2.0, numpy 2.5.4 … pinned in `scripts/requirements.lock`. All verified on a no-AVX CPU.
- Reinstall from scratch (no sudo): `bash ~/.hermes/skills/3d/kira3d/scripts/install.sh`.
- Health check: `kira3d doctor` (≈3 s) or `kira3d doctor --render-test` (tiny Cycles+OIDN render).

## Engines and limits
- Rendering: **Cycles CPU only** (+ OpenImageDenoise, CPU path guiding for `final`). EEVEE/Workbench
  only run through Mesa llvmpipe here — not used, not supported.
- Single storey, straight walls (any angle; tested orthogonal), flat ceilings. No stairs/roofs/slopes.
- Furniture = parametric in-house primitives (catalog in `scripts/kira3d_core/catalog.py`); no
  third-party assets, so no licence obligations. CC0 assets (Poly Haven) are a possible v2.
- IFC furniture is a footprint prism (`IfcFurniture` / `IfcLightFixture`); detailed meshes are in GLB/.blend.
- DWG: not produced (LibreDWG ≤ R2000, ODA converter proprietary). Deliver DXF R2018 + IFC4.
- SketchUp / Revit / Rhino.Compute: out of scope.

## Licences of what this skill family uses
Blender (GPL-3.0+, used as an external program), IfcOpenShell (LGPL-3.0), trimesh (MIT),
ezdxf (MIT), shapely (BSD-3), numpy (BSD-3), Pillow (MIT-CMU), jsonschema (MIT), PyYAML (MIT).
All Kira3D code here is original. Patterns borrowed (ideas only, no code copied):
MartinRapcan/blender-claude-skill (MIT: data-API/bmesh not bpy.ops, render before declaring success),
Autodesk OAS floor-plan JSON (Apache-2.0: LLM-edited mm plan JSON), Holodeck (Apache-2.0: LLM emits
constraints, a deterministic solver places), CADCodeVerify (no licence → idea re-implemented only:
render, ask yes/no questions, feed back corrections).
