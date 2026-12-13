# Kira3D spec format (`kira3d/spec@1`, layout `kira3d/layout@1`)

JSON or YAML. `"units": "mm"` (recommended, D1) or `"m"` (default). Z-up; +X = east, +Y = north.
JSON Schema: `scripts/kira3d_core/schema.py` (`SPEC_SCHEMA`). Unknown keys are rejected (typos fail fast).

## plan.json

```json
{
  "schema": "kira3d/spec@1",
  "name": "Flat 12B",
  "units": "mm",
  "defaults": {                       // all optional; values shown are the built-in defaults
    "wall_height": 2700, "exterior_wall_thickness": 200, "interior_wall_thickness": 120,
    "slab_thickness": 200, "door_height": 2100, "window_height": 1200, "window_sill": 900,
    "floor": "oak",                    // oak | tile | concrete | carpet
    "wall_color": "#EDEAE3"
  },
  "rooms": [
    {"id": "living", "name": "Living room",
     "rect": [0, 0, 5200, 4200],        // x, y, width, depth of the WALL-CENTRELINE rectangle
     "floor": "oak", "wall_color": "#EDEAE3",
     "target": {"net_width": 5000, "net_depth": 4000, "tol": 20, "net_area_m2": 20.0}},
    {"id": "studio", "name": "L studio",
     "polygon": [[0,0],[6000,0],[6000,3000],[3000,3000],[3000,5000],[0,5000]]}   // any simple polygon
  ],
  "extra_walls": [{"a": [x,y], "b": [x,y], "thickness": 100}],   // optional free-standing partitions
  "doors": [
    {"id": "D1", "at": [1000, 0], "width": 900, "height": 2100,
     "opens_into": "living",           // room id or "exterior"; default = first room side
     "hinge": "min",                   // min|max = end with smaller/larger coordinate along the wall
     "hinge_at": [550, 0],             // alternative to hinge: point near the hinge jamb
     "kind": "entry"}
  ],
  "windows": [{"id": "W1", "at": [2600, 4200], "width": 2000, "height": 1400, "sill": 900}],
  "render": {"views": ["plan", "axo", "eye:living"], "sun_azimuth_deg": 160, "sun_elevation_deg": 38,
             "axo_azimuth_deg": 235,
             "eye_cameras": {"bedroom": {"from": [5500, 1600], "to": [8800, 1600]}}}   // optional manual eye camera (x,y; height 1.45 m)
}
```
Eye cameras are auto-chosen (corners, wall midpoints and doorways are scored for visible furniture, clutter
and windows). Small rooms can look cramped, so override with `render.eye_cameras.<room>`.

Geometry rules
- Room polygons are **wall centrelines**. Rooms must not overlap; neighbours share edges (partially is fine:
  edges are split at every vertex). Each straight collinear run becomes one `IfcWall`.
- Net room = centreline polygon minus wall solids. `resolve` prints net width/depth/area for every room.
- `at` must be within 0.3 m of a wall centreline; the opening must fit within the wall run.
- Wall junctions: L-corners are covered by the earlier wall, T-junctions butt to the face (no overlaps).

## layout.json (furniture + light fixtures)

```json
{"schema": "kira3d/layout@1", "units": "mm", "furniture": [
  {"id": "sofa", "type": "sofa", "room": "living", "anchor": {"wall": "N", "along": 0.5, "gap": 50},
   "color": "#5B6770"},
  {"id": "table", "type": "coffee_table", "room": "living", "center": [2600, 2350], "facing": "S"},
  {"id": "chair", "type": "armchair", "room": "living", "offset": [1200, 0], "facing": 180,
   "size": [850, 850, 800]},
  {"id": "lamp", "type": "table_lamp", "room": "bedroom", "center": [8570, 500], "z0": 550,
   "power_w": 25, "temp_k": 2800}
]}
```

Placement (exactly one of): `center` [x,y] · `anchor` {wall N/E/S/W of the room's NET bbox, `along` 0..1
from the west/south end, `gap` from the wall} · `offset` [dx,dy] from the room's net-bbox centre.

**`anchor.along` is a fraction of the item's CENTRE TRAVEL RANGE, not of the wall length.**
`along: 0` = item flush with the west/south corner, `1` = flush with the east/north corner, so
`centre = net_min + w/2 + along × (L − w)` (L = net wall length, w = item width). To hit a wanted centre c
(measured from net_min): `along = (c − w/2) / (L − w)`.
Example: bedroom net width L = 3600 mm, bed (w 1600) on N wall at `along 0.5` → spans 1000..2600 from the
west face. A 500 mm nightstand just left of it needs centre c = 750 → `along = (750 − 250) / (3600 − 500) = 0.161`.
Reading `along` as a wall fraction (750 / 3600 = 0.21) gives centre 250 + 0.21 × 3100 = 901 → spans 651..1151 and
overlaps the bed (verify FAILs with a furniture clash). When items sit next to each other, prefer `center`.
`facing`: direction the item's FRONT faces (N/E/S/W or degrees, 0 = +X/east, 90 = north). Anchors set facing
away from the wall automatically. Item frame: width along local X, depth along local Y, front = local −Y.
`size` [w, d, h] overrides catalog defaults. `z0` = bottom elevation (table lamps on nightstands: 550).
Ceiling items (`pendant_light`, `ceiling_light`) get z0 from wall height automatically.

Catalog types (default w×d×h m): sofa 2.20×0.95×0.82 · armchair 0.85×0.85×0.80 · coffee_table 1.10×0.60×0.42 ·
side_table · rug 2.40×1.70 · bed 1.60×2.05 (front = foot) · bed_single · nightstand · wardrobe 1.80×0.62×2.20 ·
dresser · tv_unit (with TV) · bookshelf · desk · chair · dining_table · kitchen_counter · fridge · toilet · vanity ·
shower_tray · bathtub · plant · floor_lamp · table_lamp · pendant_light · ceiling_light · box (generic).
Lights carry real Cycles lights (power W, colour temperature K).

Materials: `material` key from the palette (fabric, fabric_light, wood_light, wood_dark, wood_white,
metal_black, metal_white, metal_steel, ceramic, rug, plant …) + optional `color` "#RRGGBB".
