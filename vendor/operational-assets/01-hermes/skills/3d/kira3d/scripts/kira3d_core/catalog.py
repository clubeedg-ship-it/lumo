"""Furniture / fixture catalogue: default sizes (metres), elevation, layer, material.

All geometry is parametric and authored in-house (no third-party assets).
Default dimensions follow common European/Brazilian residential practice.

layer semantics (used by the clash checker):
  floor    - floor coverings (rugs, mats): only checked against walls/room boundary
  ceiling  - ceiling-mounted fixtures: only checked against walls/room boundary
  on_top   - items standing on other furniture (table lamps): skip furniture clash
  normal   - everything else: full 3D clash check
"""

# type: (width, depth, height, z0, layer, material, light)
# light: None or dict(kind, power_w, temp_k)
CATALOG = {
    "sofa":            (2.20, 0.95, 0.82, 0.0, "normal", "fabric", None),
    "armchair":        (0.85, 0.85, 0.80, 0.0, "normal", "fabric", None),
    "coffee_table":    (1.10, 0.60, 0.42, 0.0, "normal", "wood_light", None),
    "side_table":      (0.45, 0.45, 0.55, 0.0, "normal", "wood_light", None),
    "rug":             (2.40, 1.70, 0.012, 0.0, "floor", "rug", None),
    "bed":             (1.60, 2.05, 1.05, 0.0, "normal", "fabric_light", None),
    "bed_single":      (0.95, 2.05, 0.95, 0.0, "normal", "fabric_light", None),
    "nightstand":      (0.50, 0.40, 0.55, 0.0, "normal", "wood_light", None),
    "wardrobe":        (1.80, 0.62, 2.20, 0.0, "normal", "wood_white", None),
    "dresser":         (1.20, 0.50, 0.80, 0.0, "normal", "wood_light", None),
    "tv_unit":         (1.80, 0.42, 0.50, 0.0, "normal", "wood_dark", None),
    "bookshelf":       (0.90, 0.35, 1.90, 0.0, "normal", "wood_light", None),
    "desk":            (1.30, 0.65, 0.75, 0.0, "normal", "wood_light", None),
    "chair":           (0.45, 0.52, 0.88, 0.0, "normal", "wood_dark", None),
    "dining_table":    (1.60, 0.90, 0.75, 0.0, "normal", "wood_light", None),
    "kitchen_counter": (2.40, 0.62, 0.90, 0.0, "normal", "wood_white", None),
    "fridge":          (0.70, 0.70, 1.85, 0.0, "normal", "metal_steel", None),
    "toilet":          (0.38, 0.68, 0.78, 0.0, "normal", "ceramic", None),
    "vanity":          (0.80, 0.48, 0.85, 0.0, "normal", "wood_white", None),
    "shower_tray":     (0.90, 0.90, 0.05, 0.0, "normal", "ceramic", None),
    "bathtub":         (1.70, 0.75, 0.58, 0.0, "normal", "ceramic", None),
    "plant":           (0.45, 0.45, 1.20, 0.0, "normal", "plant", None),
    "floor_lamp":      (0.40, 0.40, 1.60, 0.0, "normal", "metal_black",
                        {"kind": "POINT", "power_w": 60, "temp_k": 2900}),
    "table_lamp":      (0.25, 0.25, 0.45, 0.55, "on_top", "metal_black",
                        {"kind": "POINT", "power_w": 25, "temp_k": 2800}),
    # z0 for ceiling items is computed from wall height (see resolve)
    "pendant_light":   (0.45, 0.45, 0.30, None, "ceiling", "metal_black",
                        {"kind": "POINT", "power_w": 80, "temp_k": 3000}),
    "ceiling_light":   (0.50, 0.50, 0.08, None, "ceiling", "metal_white",
                        {"kind": "AREA", "power_w": 120, "temp_k": 3500}),
    "box":             (0.60, 0.60, 0.60, 0.0, "normal", "wood_light", None),
}

PENDANT_DROP = 0.80  # distance from ceiling to bottom of pendant shade

# Materials palette: name -> (flat RGBA used for glTF / plan drawing, roughness, metallic)
MATERIALS = {
    "fabric":        ((0.42, 0.45, 0.47, 1), 0.85, 0.0),
    "fabric_light":  ((0.86, 0.84, 0.80, 1), 0.85, 0.0),
    "wood_light":    ((0.62, 0.45, 0.30, 1), 0.45, 0.0),
    "wood_dark":     ((0.25, 0.16, 0.10, 1), 0.45, 0.0),
    "wood_white":    ((0.90, 0.89, 0.86, 1), 0.35, 0.0),
    "metal_black":   ((0.04, 0.04, 0.04, 1), 0.35, 1.0),
    "metal_white":   ((0.92, 0.92, 0.92, 1), 0.30, 0.0),
    "metal_steel":   ((0.70, 0.71, 0.72, 1), 0.25, 1.0),
    "ceramic":       ((0.95, 0.95, 0.95, 1), 0.08, 0.0),
    "rug":           ((0.62, 0.52, 0.42, 1), 0.95, 0.0),
    "plant":         ((0.18, 0.38, 0.14, 1), 0.60, 0.0),
    "floor_oak":     ((0.66, 0.48, 0.31, 1), 0.45, 0.0),
    "floor_tile":    ((0.80, 0.80, 0.78, 1), 0.25, 0.0),
    "floor_concrete": ((0.55, 0.55, 0.53, 1), 0.70, 0.0),
    "floor_carpet":  ((0.55, 0.52, 0.48, 1), 0.95, 0.0),
    "wall_paint":    ((0.93, 0.92, 0.89, 1), 0.90, 0.0),
    "glass":         ((0.85, 0.92, 0.95, 0.25), 0.0, 0.0),
    "frame":         ((0.20, 0.20, 0.21, 1), 0.40, 0.3),
    "door_leaf":     ((0.94, 0.93, 0.90, 1), 0.40, 0.0),
    "plinth":        ((0.30, 0.30, 0.31, 1), 0.80, 0.0),
}

FLOORS = {"oak": "floor_oak", "tile": "floor_tile", "concrete": "floor_concrete", "carpet": "floor_carpet"}
