# quantities.json (`kira3d/quantities@1`)

Written by `kira3d takeoff`. Units: m, m2, un. Values are rounded to 4 decimals, and that is the only
rounding before pricing. `null` means unknown, and the estimate refuses to price it.

```json
{"schema": "kira3d/quantities@1", "generated": "...",
 "source": {"path": ".../plan.dxf", "sha256": "...", "kind": "plan|ifc|dxf-measured|dxf-kira3d", "overrides": null},
 "rooms": [{"id": "winkel-3", "name": "winkel h=4.05m", "level": "winkel", "height": 4.05,
            "height_source": "label DXF:1D0 'h=4.05m'", "net_polygon": [[x, y], ...],
            "quantities": {"net_floor_area": {"value": 86.68, "unit": "m2",
                           "formula": "vvo 87.3802 - free-standing element footprints 0.69",
                           "sources": ["DXF:167", "DXF:163", ...]}, ...}}],
 "openings": [...], "columns": [...],
 "levels": [{"id": "winkel", "bvo_area": 241.7748, "vvo_area": 218.6009, "vvo_area_incl_thresholds": ..., ...}],
 "totals": {...}, "ambiguities": ["..."], "assumptions": ["..."]}
```
`sources` holds element ids:
- `room:<id>`, `wall:WALLnn`, `door:<id>`, `window:<id>` (plan);
- `IfcSpace:<GlobalId>` (IFC);
- `DXF:<handle>` (DXF; open the DXF and select by handle to see the element).

## Quantity names
| name | unit | plan / IFC | measured DXF |
|---|---|---|---|
| net_floor_area | m2 | area of net polygon (inner faces) | VVO zone − free-standing columns/partitions |
| vvo_area | m2 | = net floor (room VVO) | NEN 2580 VVO of the zone (outer VVO − VVO holes) |
| gross_floor_area | m2 | centreline polygon (plan only) | – |
| ceiling_area | m2 | = net floor (flat ceilings) | = net floor |
| perimeter | m | inner-face perimeter (+ IFC column faces) | wall faces + exposed column faces |
| wall_face_length | m | = perimeter | VVO boundary on walls/stub walls + free partition faces |
| skirting_length | m | perimeter − door widths | perimeter − door leaves/passages on the boundary |
| gross_wall_area | m2 | perimeter × height | wall_face_length × zone height |
| door_count / door_width_total / door_area | un / m / m2 | doors on the room's faces (w × h) | ARC leaves on the boundary; area only with overrides.door_height |
| window_count / window_width_total / window_area | un / m / m2 | windows (w × h) | glazing symbol groups; area only with overrides.window_height |
| opening_area | m2 | door_area + window_area | deducted areas only (listed when not deducted) |
| net_wall_area | m2 | gross − opening_area | gross − deducted openings |
| column_count / column_face_length / column_face_area | un / m / m2 | 0 (plan); IfcColumn (IFC) | VVO holes matching columns + free-standing columns; faces × height |
| stair_opening_edge_length | m | – | VVO hole edges matching a stair polygon |

Totals are summed over rooms, except `door_count` and `window_count`, which count unique elements.

## Measured-DXF rules
1. **Levels.** Each `outline_BVO` polygon is one level. The level name is the topmost name label inside it.
2. **Spaces and holes.** A VVO polygon that lies inside another VVO polygon is a *hole* (an element the VVO
   excludes). It is classified by its overlap with polygons on `columns`, `stairs` or `walls`; one with no
   match is listed as ambiguous and its edges count as wall faces. Every other VVO polygon is a space.
3. **Zones.** `notes` LINEs (and `overrides.splitters`) cut a space into regions.
   - A region with one height label takes that height.
   - A region with several labels is split by a Voronoi diagram of the label points (listed as ambiguous).
   - A region with no label takes the nearest label in the same space (listed).
   - A space with no height label has unknown wall areas (listed).
   - A stacked label such as `h=3.02m/` + `h=2.75m` uses the first height. The alternative is shown in
     `gross_wall_area.note`.
4. **Thresholds.** Passages on the doors layer that lie outside the VVO (for example, a doorway through a
   partition between two spaces) are reported as `vvo_area_incl_thresholds`.

Verified on `winkel-kelder-2026-10-18/plan.dxf`:
- winkel VVO 218.6009 m2 (stated 219.4; the earlier trace gave 218.60);
- kelder 84.7326 m2, or 85.0557 m2 with the doorway (earlier 84.73–85.06).
