"""Resolved model -> IFC4 via ifcopenshell.api (walls, openings, doors, windows, spaces, slab, furniture)."""
from __future__ import annotations

import math

import numpy as np
import ifcopenshell
import ifcopenshell.api.aggregate
import ifcopenshell.api.context
import ifcopenshell.api.feature
import ifcopenshell.api.geometry
import ifcopenshell.api.project
import ifcopenshell.api.pset
import ifcopenshell.api.root
import ifcopenshell.api.spatial
import ifcopenshell.api.style
import ifcopenshell.api.unit
import ifcopenshell.geom
from ifcopenshell.util.shape_builder import ShapeBuilder
from shapely.geometry import Polygon
from shapely.ops import unary_union

from .catalog import MATERIALS
from .spec import wall_footprint


def _matrix(x, y, z, angle):
    m = np.eye(4)
    c, s = math.cos(angle), math.sin(angle)
    m[0, 0], m[0, 1], m[1, 0], m[1, 1] = c, -s, s, c
    m[0, 3], m[1, 3], m[2, 3] = x, y, z
    return m


def _hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


class _Styles:
    def __init__(self, f, body):
        self.f, self.body, self.cache = f, body, {}

    def get(self, name, rgb, transparency=0.0):
        key = (name, rgb, transparency)
        if key not in self.cache:
            st = ifcopenshell.api.style.add_style(self.f, name=name)
            ifcopenshell.api.style.add_surface_style(
                self.f, style=st, ifc_class="IfcSurfaceStyleShading",
                attributes={"SurfaceColour": {"Name": None, "Red": rgb[0], "Green": rgb[1], "Blue": rgb[2]},
                            "Transparency": transparency})
            self.cache[key] = st
        return self.cache[key]

    def assign(self, rep, name, rgb, transparency=0.0):
        ifcopenshell.api.style.assign_representation_styles(
            self.f, shape_representation=rep, styles=[self.get(name, rgb, transparency)])


def export_ifc(res: dict, path: str) -> dict:
    f = ifcopenshell.api.project.create_file(version="IFC4")
    run = ifcopenshell.api
    project = run.root.create_entity(f, ifc_class="IfcProject", name=res["name"])
    run.unit.assign_unit(f, length={"is_metric": True, "raw": "METERS"},
                         area={"is_metric": True, "raw": "SQUARE_METRE"},
                         volume={"is_metric": True, "raw": "CUBIC_METRE"})
    model = run.context.add_context(f, context_type="Model")
    body = run.context.add_context(f, context_type="Model", context_identifier="Body",
                                   target_view="MODEL_VIEW", parent=model)
    site = run.root.create_entity(f, ifc_class="IfcSite", name="Site")
    bldg = run.root.create_entity(f, ifc_class="IfcBuilding", name="Building")
    storey = run.root.create_entity(f, ifc_class="IfcBuildingStorey", name="Ground floor")
    storey.Elevation = 0.0
    run.aggregate.assign_object(f, products=[site], relating_object=project)
    run.aggregate.assign_object(f, products=[bldg], relating_object=site)
    run.aggregate.assign_object(f, products=[storey], relating_object=bldg)
    for p in (site, bldg, storey):
        run.geometry.edit_object_placement(f, product=p, matrix=np.eye(4))
    sb = ShapeBuilder(f)
    styles = _Styles(f, body)
    d = res["defaults"]
    H = d["wall_height"]
    contained = []
    walls_by_id = {}

    # ---------------- walls
    for w in res["walls"]:
        L, t = w["length"], w["thickness"]
        ea, eb = w.get("ext_a", t / 2), w.get("ext_b", t / 2)
        ang = math.atan2(w["dir"][1], w["dir"][0])
        ax, ay = w["a"]
        ux, uy = w["dir"]
        wall = run.root.create_entity(f, ifc_class="IfcWall", name=w["id"])
        wall.PredefinedType = "SOLIDWALL"
        prof = sb.profile(sb.polyline([(-ea, -t / 2), (L + eb, -t / 2), (L + eb, t / 2), (-ea, t / 2)], closed=True))
        rep = sb.get_representation(body, [sb.extrude(prof, H)])
        run.geometry.assign_representation(f, product=wall, representation=rep)
        run.geometry.edit_object_placement(f, product=wall, matrix=_matrix(ax, ay, 0.0, ang))
        styles.assign(rep, "wall_paint", MATERIALS["wall_paint"][0][:3])
        q = run.pset.add_qto(f, product=wall, name="Qto_WallBaseQuantities")
        run.pset.edit_qto(f, qto=q, properties={"Length": L, "Height": H, "Width": t})
        ps = run.pset.add_pset(f, product=wall, name="Pset_WallCommon")
        run.pset.edit_pset(f, pset=ps, properties={"IsExternal": w["kind"] == "exterior"})
        contained.append(wall)
        walls_by_id[w["id"]] = (wall, w)

    # ---------------- openings + doors/windows
    n_open = 0
    for o in res["openings"]:
        wall, w = walls_by_id[o["wall"]]
        t = w["thickness"]
        ang = math.atan2(w["dir"][1], w["dir"][0])
        ax, ay = w["a"]
        ux, uy = w["dir"]
        # opening box in wall-local frame, placed at s0
        op = run.root.create_entity(f, ifc_class="IfcOpeningElement", name=f"OPEN-{o['id']}")
        prof = sb.profile(sb.polyline([(0, -t / 2 - 0.05), (o["width"], -t / 2 - 0.05),
                                       (o["width"], t / 2 + 0.05), (0, t / 2 + 0.05)], closed=True))
        rep = sb.get_representation(body, [sb.extrude(prof, o["height"])])
        run.geometry.assign_representation(f, product=op, representation=rep)
        ox, oy = ax + ux * o["s0"], ay + uy * o["s0"]
        run.geometry.edit_object_placement(f, product=op, matrix=_matrix(ox, oy, o["z0"], ang))
        run.feature.add_feature(f, feature=op, element=wall)
        n_open += 1
        if o["kind"] == "door":
            el = run.root.create_entity(f, ifc_class="IfcDoor", name=o["id"])
            el.PredefinedType = "DOOR"
            el.OperationType = "SINGLE_SWING_LEFT" if o["hinge"] == "min" else "SINGLE_SWING_RIGHT"
            drep = run.geometry.add_door_representation(
                f, context=body, overall_height=o["height"], overall_width=o["width"],
                operation_type=el.OperationType,
                lining_properties={"LiningDepth": t, "LiningThickness": 0.05})
            col = MATERIALS["door_leaf"][0][:3]
        else:
            el = run.root.create_entity(f, ifc_class="IfcWindow", name=o["id"])
            el.PredefinedType = "WINDOW"
            el.PartitioningType = "SINGLE_PANEL"
            drep = run.geometry.add_window_representation(
                f, context=body, overall_height=o["height"], overall_width=o["width"],
                lining_properties={"LiningDepth": 0.08, "LiningThickness": 0.05})
            col = MATERIALS["frame"][0][:3]
        el.OverallWidth = o["width"]
        el.OverallHeight = o["height"]
        run.geometry.assign_representation(f, product=el, representation=drep)
        styles.assign(drep, "opening_fill", col)
        # parametric door/window geometry spans local y in [0, depth]; centre it on the wall
        depth = t if o["kind"] == "door" else 0.08
        px, py = ox - (-uy) * depth / 2, oy - ux * depth / 2
        run.geometry.edit_object_placement(f, product=el, matrix=_matrix(px, py, o["z0"], ang))
        # measure actual geometry and re-centre it on the wall centreline (lining offsets vary by type)
        try:
            gs = ifcopenshell.geom.settings()
            gs.set("use-world-coords", True)
            v = np.array(ifcopenshell.geom.create_shape(gs, el).geometry.verts).reshape(-1, 3)
            nx, ny = -uy, ux
            proj = v[:, 0] * nx + v[:, 1] * ny
            target = ax * nx + ay * ny
            shift = target - (proj.min() + proj.max()) / 2
            run.geometry.edit_object_placement(
                f, product=el, matrix=_matrix(px + nx * shift, py + ny * shift, o["z0"], ang))
        except Exception:  # noqa: BLE001 - geometry kernel optional for placement tweak
            pass
        run.feature.add_filling(f, opening=op, element=el)
        ps = run.pset.add_pset(f, product=el, name="Kira3D_Opening")
        props = {"Wall": o["wall"], "CentreX": o["center"][0], "CentreY": o["center"][1], "Sill": o["z0"]}
        if o["kind"] == "door":
            props.update({"OpensInto": o["opens_into"], "Hinge": o["hinge"]})
        run.pset.edit_pset(f, pset=ps, properties=props)
        contained.append(el)

    # ---------------- slab (whole envelope, top at z=0)
    env = unary_union([Polygon(r["polygon"]) for r in res["rooms"]] +
                      [wall_footprint(w) for w in res["walls"]])
    if env.geom_type == "MultiPolygon":
        env = max(env.geoms, key=lambda g: g.area)
    slab = run.root.create_entity(f, ifc_class="IfcSlab", name="Floor slab")
    slab.PredefinedType = "FLOOR"
    st = d["slab_thickness"]
    prof = sb.profile(sb.polyline(list(env.exterior.coords)[:-1], closed=True))
    rep = sb.get_representation(body, [sb.extrude(prof, st, position=(0.0, 0.0, -st))])
    run.geometry.assign_representation(f, product=slab, representation=rep)
    run.geometry.edit_object_placement(f, product=slab, matrix=np.eye(4))
    styles.assign(rep, "plinth", MATERIALS["plinth"][0][:3])
    contained.append(slab)

    # ---------------- spaces
    spaces = []
    for r in res["rooms"]:
        sp = run.root.create_entity(f, ifc_class="IfcSpace", name=r["id"])
        sp.LongName = r["name"]
        sp.PredefinedType = "INTERNAL"
        prof = sb.profile(sb.polyline(r["net_polygon"], closed=True))
        rep = sb.get_representation(body, [sb.extrude(prof, H)])
        run.geometry.assign_representation(f, product=sp, representation=rep)
        run.geometry.edit_object_placement(f, product=sp, matrix=np.eye(4))
        q = run.pset.add_qto(f, product=sp, name="Qto_SpaceBaseQuantities")
        run.pset.edit_qto(f, qto=q, properties={"NetFloorArea": r["net_area"], "GrossFloorArea": r["gross_area"],
                                                  "Height": H})
        spaces.append(sp)
    if spaces:
        run.aggregate.assign_object(f, products=spaces, relating_object=storey)

    # ---------------- furniture (footprint prisms; detailed meshes live in GLB/.blend)
    for it in res["furniture"]:
        fu = run.root.create_entity(f, ifc_class="IfcFurniture", name=it["id"])
        if it["light"]:
            fu = ifcopenshell.api.root.reassign_class(f, product=fu, ifc_class="IfcLightFixture")
        prof = sb.profile(sb.polyline(it["footprint"], closed=True))
        rep = sb.get_representation(body, [sb.extrude(prof, it["size"][2], position=(0.0, 0.0, it["z0"]))])
        run.geometry.assign_representation(f, product=fu, representation=rep)
        run.geometry.edit_object_placement(f, product=fu, matrix=np.eye(4))
        rgb = _hex_rgb(it["color"]) if it.get("color") else MATERIALS.get(it["material"], MATERIALS["wood_light"])[0][:3]
        styles.assign(rep, it["material"], rgb)
        ps = run.pset.add_pset(f, product=fu, name="Kira3D_Furniture")
        run.pset.edit_pset(f, pset=ps, properties={"Type": it["type"], "Room": it["room"],
                                                   "FacingDeg": float(it["facing_deg"]),
                                                   "Width": it["size"][0], "Depth": it["size"][1],
                                                   "Height": it["size"][2]})
        contained.append(fu)

    run.spatial.assign_container(f, products=contained, relating_structure=storey)
    f.write(path)
    return {"IfcWall": len(f.by_type("IfcWall")), "IfcDoor": len(f.by_type("IfcDoor")),
            "IfcWindow": len(f.by_type("IfcWindow")), "IfcSpace": len(f.by_type("IfcSpace")),
            "IfcOpeningElement": n_open, "IfcSlab": len(f.by_type("IfcSlab")),
            "IfcFurniture": len(f.by_type("IfcFurniture")) + len(f.by_type("IfcLightFixture"))}
