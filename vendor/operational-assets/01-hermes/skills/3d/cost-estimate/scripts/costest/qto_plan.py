"""Quantity takeoff from a Kira3D plan.json / resolved.json (room-model spec).

Uses kira3d_core.spec.resolve() so walls, net (inner-face) room polygons and openings are exactly the
ones room-model builds into the IFC/GLB. All lengths in metres.

Per room:
  net_floor_area   = area(net_polygon)                        (inner wall faces; = VVO of the room)
  gross_floor_area = area(centreline polygon)
  ceiling_area     = net_floor_area                           (flat ceilings, Kira3D v1)
  perimeter        = perimeter(net_polygon)
  door_width_total = sum(width of doors touching the room)    (interior doors count in both rooms)
  skirting_length  = perimeter - door_width_total
  gross_wall_area  = perimeter x wall_height
  door_area        = sum(w x h) doors on this room's faces;  window_area likewise
  opening_area     = door_area + window_area
  net_wall_area    = gross_wall_area - opening_area
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from shapely.geometry import Polygon

from .common import InputError, fmt, q

KIRA3D_SCRIPTS = Path.home() / ".hermes" / "skills" / "3d" / "kira3d" / "scripts"
if str(KIRA3D_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(KIRA3D_SCRIPTS))


def load_resolved(path: Path) -> dict:
    from kira3d_core.spec import SpecError, load_spec, resolve
    try:
        if path.suffix.lower() == ".json":
            data = json.loads(path.read_text())
            if data.get("schema") == "kira3d/resolved@1":
                return data
        return resolve(load_spec(path))
    except SpecError as e:
        raise InputError(f"plan spec invalid: {e}", [str(e)], kind="spec_error") from e


def takeoff_resolved(res: dict, source_ref: str) -> dict:
    H = float(res["defaults"]["wall_height"])
    rooms_out = []
    walls_by_room = {}
    for w in res["walls"]:
        for rid in w["rooms"]:
            walls_by_room.setdefault(rid, []).append(w["id"])
    openings = []
    for o in res["openings"]:
        rooms = sorted({v for v in o["sides"].values() if v != "exterior"})
        openings.append({"id": o["id"], "kind": o["kind"], "width": o["width"], "height": o["height"],
                         "sill": o["z0"], "wall": o["wall"], "rooms": rooms,
                         "area_per_face": round(o["width"] * o["height"], 6),
                         "source": f"{source_ref}#{o['kind']}s/{o['id']}"})
    for r in res["rooms"]:
        rid = r["id"]
        net = Polygon(r["net_polygon"])
        gross = Polygon(r["polygon"])
        A, P = net.area, net.length
        doors = [o for o in openings if o["kind"] == "door" and rid in o["rooms"]]
        wins = [o for o in openings if o["kind"] == "window" and rid in o["rooms"]]
        walls = walls_by_room.get(rid, [])
        src_room = [f"room:{rid}"] + [f"wall:{w}" for w in walls]
        dw = sum(o["width"] for o in doors)
        da = sum(o["width"] * o["height"] for o in doors)
        ww = sum(o["width"] for o in wins)
        wa = sum(o["width"] * o["height"] for o in wins)
        gwa = P * H
        dsrc = [f"door:{o['id']}" for o in doors]
        wsrc = [f"window:{o['id']}" for o in wins]

        def terms(lst, f):
            return " + ".join(f(o) for o in lst) or "0"
        qs = {
            "net_floor_area": q(A, "m2", f"area(net_polygon[{rid}]) (inner wall faces)", src_room),
            "vvo_area": q(A, "m2", f"= net_floor_area (NEN 2580 VVO of the room: inner faces)", src_room),
            "gross_floor_area": q(gross.area, "m2", f"area(centreline polygon[{rid}])", [f"room:{rid}"]),
            "ceiling_area": q(A, "m2", "= net_floor_area (flat ceiling)", src_room),
            "perimeter": q(P, "m", f"perimeter(net_polygon[{rid}])", src_room),
            "wall_face_length": q(P, "m", "= perimeter (no columns in plan specs)", src_room),
            "door_count": q(len(doors), "un", "count(doors on this room's faces)", dsrc),
            "door_width_total": q(dw, "m", terms(doors, lambda o: f"{fmt(o['width'])} [{o['id']}]"), dsrc),
            "door_area": q(da, "m2", terms(doors, lambda o: f"{fmt(o['width'])}x{fmt(o['height'])} [{o['id']}]"), dsrc),
            "window_count": q(len(wins), "un", "count(windows on this room's faces)", wsrc),
            "window_width_total": q(ww, "m", terms(wins, lambda o: f"{fmt(o['width'])} [{o['id']}]"), wsrc),
            "window_area": q(wa, "m2", terms(wins, lambda o: f"{fmt(o['width'])}x{fmt(o['height'])} [{o['id']}]"), wsrc),
            "skirting_length": q(P - dw, "m", f"perimeter {fmt(P)} - door widths {fmt(dw)}", src_room + dsrc),
            "gross_wall_area": q(gwa, "m2", f"perimeter {fmt(P)} x height {fmt(H)}", src_room),
            "opening_area": q(da + wa, "m2", f"door_area {fmt(da)} + window_area {fmt(wa)}", dsrc + wsrc),
            "net_wall_area": q(gwa - da - wa, "m2", f"gross {fmt(gwa)} - openings {fmt(da + wa)}", src_room + dsrc + wsrc),
            "column_count": q(0, "un", "no columns in a Kira3D plan spec", []),
            "column_face_area": q(0, "m2", "no columns in a Kira3D plan spec", []),
        }
        rooms_out.append({"id": rid, "name": r.get("name", rid), "level": "L0", "height": H,
                          "height_source": "plan defaults.wall_height", "net_polygon": r["net_polygon"],
                          "quantities": qs})
    return {"rooms": rooms_out, "openings": openings, "columns": [],
            "levels": [{"id": "L0", "name": res.get("name", "plan"),
                        "bvo_area": None, "bvo_note": "BVO needs the outer wall faces of the whole storey; "
                        "envelope area given as gross_envelope_area",
                        "gross_envelope_area": round(Polygon(res["envelope_polygon"]).area, 4)}],
            "ambiguities": [],
            "assumptions": [f"wall height {H} m for every room (plan defaults; Kira3D v1 has flat ceilings)",
                            "door/window areas are deducted from each room face they open into "
                            "(an interior door is deducted in both rooms)",
                            "skirting is interrupted only by doors (not by windows)"]}
