---
name: furnish-render
description: "Kira 3D: place furniture/lights (parametric, licence-free), PBR materials, sun+sky lighting, headless Cycles CPU renders (plan, axo cutaway, eye-level) with draft/final presets and measured times."
version: 1.0.0
author: platform-engineer (Hermes) for Kira Group
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [3d, rendering, blender, cycles, interior-design, furniture, visualization]
    category: 3d
    related_skills: [kira3d, room-model, model-verify]
---

# furnish-render — furnish + render (Cycles CPU, headless)

Architect's names for this step: `place-furniture` + `render-preview`. Core reference: `3d/kira3d`.

## When to use
After `room-model` is right (sizes/openings verified): the client needs a furnished proposal,
images (Telegram-ready PNG), a web-viewable GLB, or furniture in the contractor IFC.

## Inputs → outputs
IN: `plan.json` + `layout.json` (furniture list; schema in `kira3d/references/spec-format.md`).
OUT (`--out DIR`): everything `room-model` makes, furnished (IFC gains IfcFurniture/IfcLightFixture), plus
`renders/<view>_<preset>.png` and `build_report.json → timings.renders` (seconds per view).

Views: `plan` (orthographic top-down, ceilings hidden) · `axo` (bird's-eye cutaway, 3/4 view) ·
`eye:<room_id>` (eye-level 1.45 m, 17 mm lens, ceiling ON; camera auto-chosen among corners, wall
midpoints and doorways by visible furniture/clutter/windows; override with `render.eye_cameras`).
Default views = `render.views` in plan.json, else `plan,axo`.

## Presets and measured times (Intel i5-750, 4 cores, no AVX; shared host, load avg ~8)
| preset | size | samples | extras |
|---|---|---|---|
| `preview` | 640 px | 16 | OIDN fast, 4 bounces |
| `draft` (default) | 800 px | 24 | OIDN fast, adaptive |
| `final` | 1280 px | 48 | OIDN accurate (albedo+normal), CPU path guiding, adaptive, 8 bounces |
Measured seconds per view for the demo (plan / axo / eye-level, with host load) are in
`~/.hermes/skills/3d/kira3d/references/install-receipt.md`. Eye-level views (ceiling on, window light)
cost ~2× plan/axo. Rule: iterate with `preview`/`draft`, render `final` once, only the views you will send.

## Procedure
1. Write `layout.json`. Prefer `anchor` for wall-backed items (sofa, bed head, wardrobe, TV unit), `center`
   for free items (coffee table, rug, armchair). Typical clearances: 0.45 m sofa→coffee table, ≥0.6 m in
   front of wardrobes, ≥0.5 m beside beds, keep door swing quarter-circles empty.
2. Check without rendering (~15 s): 
   `/home/otavio/opt/bin/kira3d furnish-render --spec plan.json --layout layout.json --out out/ --preset none`
   then `/home/otavio/opt/bin/kira3d verify --spec plan.json --layout layout.json --model-dir out/ --out out/verify --render none`
   Fix every FAIL (clash/door/outside room) in layout.json; consider each WARN.
3. Draft images: `... furnish-render ... --preset draft --views plan,axo` → look at the PNGs yourself.
4. Final: `... furnish-render ... --preset final --views plan,axo,eye:living`
   Re-render without rebuilding: `kira3d furnish-render --render-only out/model.blend --out out/ --preset final --views axo`
5. Send PNGs (+ GLB for web, IFC/DXF for contractors). Report render times from `build_report.json`.

Run long final renders in the background (they can exceed the 10-min foreground limit) and poll.

## Materials and lighting (all procedural, no external textures → no licence obligations)
Floors: oak planks (brick-pattern + grain + bevel bump), tile (grid + grout), concrete, carpet. Walls: matte
paint per room (`wall_color`), exterior plaster. Fabric with sheen, wood with grain, metals, ceramic with coat,
glass with shadow-ray transparency (daylight enters). Lights: Nishita sky + sun (azimuth from the window
side, or `render.sun_azimuth_deg`), window light portals for eye views, every fixture is a real light
(W, K). Colour: AgX, Medium High Contrast, +0.8 EV for eye views.

## Failure modes
- `unknown type 'x'` → use a catalog type (list in spec-format.md) or `box` with `size`.
- Black/very dark eye view → room has no window and few lights: add `ceiling_light`/`floor_lamp`.
- Eye camera sees a wall up close or the room looks cramped → set `render.eye_cameras.<room> = {from:[x,y], to:[x,y]}`
  in plan.json (same units as the plan), or rely on `axo`.
- Render killed by timeout → use `--render-only` per view in the background.
- A furniture surface renders solid black or blotchy → two same-facing faces coincide (Cycles shadow
  rays hit the twin face). Fixed for all 26 catalog types as of 2026-10-16. If you edit
  `~/.hermes/skills/3d/kira3d/scripts/blender/build_scene.py` primitives, stagger parts by ≥5 mm and re-check with
  `kira-blender -b out/model.blend --python ~/.hermes/skills/3d/furnish-render/scripts/coplanar_check.py`
  (it must print `"with_overlaps": {}`; `scripts/catalog_sweep.py` writes a spec with every type).
- glTF has flat colours only (procedural textures can't be embedded) — by design.

## Limits
Primitive-based furniture (clean, modern, generic — not brand products); no textures from photos; no
soft furnishings simulation (no cloth), no people, no exterior context beyond a ground plane. Final
renders take minutes on this CPU; 4K is impractical.
