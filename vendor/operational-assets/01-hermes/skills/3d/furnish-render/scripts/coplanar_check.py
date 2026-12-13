"""Blender: find overlapping coincident same-facing faces (z-fight / black-shading risk) in furniture meshes.
Run: kira-blender -b model.blend --python coplanar_check.py
Axis-aligned faces only; overlap = 2D bbox intersection area in the face plane > 1 mm^2."""
import bpy, json, collections

res = {}
for o in bpy.data.objects:
    if o.type != "MESH" or not o.name.startswith("F_"):
        continue
    mw = o.matrix_world
    groups = collections.defaultdict(list)
    for p in o.data.polygons:
        n = (mw.to_3x3() @ p.normal).normalized()
        ax = max(range(3), key=lambda i: abs(n[i]))
        if abs(n[ax]) < 0.999:
            continue
        vs = [mw @ o.data.vertices[i].co for i in p.vertices]
        plane = round(vs[0][ax], 4)
        o1, o2 = [i for i in range(3) if i != ax]
        bb = (min(v[o1] for v in vs), min(v[o2] for v in vs), max(v[o1] for v in vs), max(v[o2] for v in vs))
        mname = o.material_slots[p.material_index].name if o.material_slots else None
        groups[(ax, 1 if n[ax] > 0 else -1, plane)].append((bb, mname))
    hits = []
    for key, faces in groups.items():
        for i in range(len(faces)):
            for j in range(i + 1, len(faces)):
                a, b = faces[i][0], faces[j][0]
                ox = min(a[2], b[2]) - max(a[0], b[0])
                oy = min(a[3], b[3]) - max(a[1], b[1])
                if ox > 1e-3 and oy > 1e-3:
                    hits.append({"axis": "xyz"[key[0]], "sign": key[1], "plane": key[2], "area_m2": round(ox * oy, 5),
                                 "mats": [faces[i][1], faces[j][1]]})
    res[o.name] = {"type": o.get("kira_type"), "coplanar_overlaps": len(hits), "examples": hits}
bad = {k: v for k, v in res.items() if v["coplanar_overlaps"]}
print("COPLANAR_JSON", json.dumps({"objects": len(res), "with_overlaps": bad}))
