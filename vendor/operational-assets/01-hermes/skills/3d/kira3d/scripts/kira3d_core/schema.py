"""JSON Schema for the Kira3D plan/layout spec (schema id kira3d/spec@1).

Lengths are in the unit given by "units" ("m" default, or "mm"); load_spec converts
everything to metres before validation-dependent logic runs.
"""

_XY = {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}
_POS = {"type": "number", "exclusiveMinimum": 0}

SPEC_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "kira3d spec",
    "type": "object",
    "required": ["rooms"],
    "properties": {
        "schema": {"type": "string"},
        "name": {"type": "string"},
        "units": {"enum": ["m", "mm"]},
        "defaults": {
            "type": "object",
            "properties": {
                "wall_height": _POS, "exterior_wall_thickness": _POS, "interior_wall_thickness": _POS,
                "slab_thickness": _POS, "door_height": _POS, "window_height": _POS,
                "window_sill": {"type": "number", "minimum": 0},
                "floor": {"enum": ["oak", "tile", "concrete", "carpet"]},
                "wall_color": {"type": "string", "pattern": "^#[0-9A-Fa-f]{6}$"},
            },
            "additionalProperties": False,
        },
        "rooms": {
            "type": "array", "minItems": 1,
            "items": {
                "type": "object", "required": ["id"],
                "properties": {
                    "id": {"type": "string", "pattern": "^[A-Za-z0-9_-]+$"},
                    "name": {"type": "string"},
                    "polygon": {"type": "array", "items": _XY, "minItems": 3},
                    "rect": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
                    "floor": {"enum": ["oak", "tile", "concrete", "carpet"]},
                    "wall_color": {"type": "string", "pattern": "^#[0-9A-Fa-f]{6}$"},
                    "target": {
                        "type": "object",
                        "properties": {"net_width": _POS, "net_depth": _POS, "net_area_m2": _POS,
                                       "tol": _POS, "tol_area_m2": _POS},
                        "additionalProperties": False,
                    },
                },
                "oneOf": [{"required": ["polygon"]}, {"required": ["rect"]}],
                "additionalProperties": False,
            },
        },
        "extra_walls": {
            "type": "array",
            "items": {"type": "object", "required": ["a", "b"],
                      "properties": {"a": _XY, "b": _XY, "thickness": _POS}, "additionalProperties": False},
        },
        "doors": {
            "type": "array",
            "items": {
                "type": "object", "required": ["id", "at", "width"],
                "properties": {"id": {"type": "string"}, "at": _XY, "width": _POS, "height": _POS,
                               "opens_into": {"type": "string"}, "hinge": {"enum": ["min", "max"]},
                               "hinge_at": _XY, "kind": {"type": "string"}},
                "additionalProperties": False,
            },
        },
        "windows": {
            "type": "array",
            "items": {
                "type": "object", "required": ["id", "at", "width"],
                "properties": {"id": {"type": "string"}, "at": _XY, "width": _POS, "height": _POS,
                               "sill": {"type": "number", "minimum": 0}},
                "additionalProperties": False,
            },
        },
        "furniture": {
            "type": "array",
            "items": {
                "type": "object", "required": ["id", "type", "room"],
                "properties": {
                    "id": {"type": "string"}, "type": {"type": "string"}, "room": {"type": "string"},
                    "center": _XY,
                    "offset": _XY,
                    "anchor": {"type": "object", "required": ["wall"],
                               "properties": {"wall": {"type": "string"}, "along": {"type": "number", "minimum": 0, "maximum": 1},
                                              "gap": {"type": "number", "minimum": 0}},
                               "additionalProperties": False},
                    "facing": {"oneOf": [{"enum": ["N", "E", "S", "W", "n", "e", "s", "w"]}, {"type": "number"}]},
                    "size": {"type": "array", "items": _POS, "minItems": 3, "maxItems": 3},
                    "z0": {"type": "number"},
                    "drop_adjust": {"type": "number"},
                    "material": {"type": "string"},
                    "color": {"type": "string", "pattern": "^#[0-9A-Fa-f]{6}$"},
                    "power_w": _POS, "temp_k": _POS,
                    "note": {"type": "string"},
                },
                "additionalProperties": False,
            },
        },
        "render": {
            "type": "object",
            "properties": {
                "views": {"type": "array", "items": {"type": "string"}},
                "sun_azimuth_deg": {"type": "number"}, "sun_elevation_deg": {"type": "number"},
                "axo_azimuth_deg": {"type": "number"},
                "eye_cameras": {"type": "object", "additionalProperties": {
                    "type": "object", "required": ["from", "to"],
                    "properties": {"from": _XY, "to": _XY}, "additionalProperties": False}},
            },
            "additionalProperties": False,
        },
        "provenance": {"type": "object"},
        "notes": {"type": "string"},
    },
    "additionalProperties": False,
}

# fields scaled when units == "mm"
LAYOUT_SCHEMA_ID = "kira3d/layout@1"
