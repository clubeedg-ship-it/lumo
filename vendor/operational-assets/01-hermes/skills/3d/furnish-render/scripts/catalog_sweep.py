"""Generate a catalog-sweep spec: one of every furniture type in a single big room."""
import json, os
os.makedirs("sweep", exist_ok=True)
types = ["sofa", "armchair", "coffee_table", "side_table", "rug", "bed", "bed_single", "nightstand", "wardrobe",
         "dresser", "tv_unit", "bookshelf", "desk", "chair", "dining_table", "kitchen_counter", "fridge", "toilet",
         "vanity", "shower_tray", "bathtub", "plant", "floor_lamp", "pendant_light", "ceiling_light", "box"]
plan = {"schema": "kira3d/spec@1", "name": "catalog sweep", "units": "mm",
        "defaults": {"wall_height": 2600, "exterior_wall_thickness": 200, "interior_wall_thickness": 120,
                     "door_height": 2100, "window_height": 1400, "window_sill": 900, "floor": "oak"},
        "rooms": [{"id": "hall", "name": "Hall", "rect": [0, 0, 20000, 8000]}], "doors": [], "windows": []}
f = []
for i, t in enumerate(types):
    x = 1800 + (i % 7) * 2700
    y = 1600 + (i // 7) * 1700
    e = {"id": f"i{i}_{t}", "type": t, "room": "hall", "center": [x, y], "facing": "S"}
    if t in ("pendant_light", "ceiling_light", "floor_lamp"):
        e.update(power_w=20, temp_k=3000)
        e.pop("facing")
    f.append(e)
json.dump(plan, open("sweep/plan.json", "w"), indent=1)
json.dump({"schema": "kira3d/layout@1", "units": "mm", "furniture": f}, open("sweep/layout.json", "w"), indent=1)
print(len(f))
