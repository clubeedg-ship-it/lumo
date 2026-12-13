#!/usr/bin/env python3
"""kira3d scan-synth: synthetic phone scan of a plan, for tests (and for checking the checker).

  kira3d scan-synth --plan plan.json|plan.dxf --out scan.glb|scan.ply|scan.obj [--level NAME]
                    [--move FACE=MM ...] [--rot 37] [--tilt 0.4] [--offset 2.3,-1.4,0.7] [--noise 0.01]
                    [--hole FACE:t0,t1,z0,z1 ...] [--scale 0.97] [--seed 0] [--clutter]
  kira3d scan-synth --plan ... --bundle DIR --project P [--room R] [--controls LABEL=MM ...]
                                            -> DIR/<project>_<level>_<room>_<UTC>.zip (Kira scan bundle v1)
The "truth" plan (plan with the --move faces shifted outward by MM) is written next to the output with
truth.json (pose, scale, moved faces, openings). Exit 0 ok, 2 bad input, 1 error. Last stdout line = JSON.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from scanverify.cli import run_cli  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out")
    ap.add_argument("--bundle")
    ap.add_argument("--project", default="synthetic")
    ap.add_argument("--room", default="all")
    ap.add_argument("--level")
    ap.add_argument("--move", action="append", default=[])
    ap.add_argument("--rot", type=float, default=37.0)
    ap.add_argument("--tilt", type=float, default=0.4)
    ap.add_argument("--offset", default="2.3,-1.4,0.7")
    ap.add_argument("--noise", type=float, default=0.01)
    ap.add_argument("--hole", action="append", default=[])
    ap.add_argument("--scale", type=float, default=1.0)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--clutter", action="store_true")
    ap.add_argument("--controls", action="append", default=[])
    ap.add_argument("--default-height", type=float, default=2.6)
    a = ap.parse_args()

    def go():
        import numpy as np
        from scanverify import correct, synth
        from scanverify.planmodel import load_plan
        if not a.out and not a.bundle:
            raise ValueError("--out or --bundle required")
        model = load_plan(a.plan)
        lvn = a.level or list(model["levels"])[0]
        if lvn not in model["levels"]:
            raise ValueError(f"level {lvn} not in plan {list(model['levels'])}")
        lv = model["levels"][lvn]
        fmap = {f["id"]: f for f in lv["faces"]}
        outdir = Path(a.bundle or Path(a.out).parent)
        outdir.mkdir(parents=True, exist_ok=True)
        moves = []
        for m in a.move:
            fid, mm = m.split("=")
            if fid not in fmap:
                raise ValueError(f"--move face {fid} not in level {lvn}")
            moves.append({"face": fmap[fid], "shift_m": float(mm) / 1000})
        truth_plan = a.plan
        if moves:
            if model["source"]["type"] == "spec":
                truth_plan = str(outdir / "truth_plan.json")
                correct.apply_spec(a.plan, truth_plan, moves, model)
            else:
                truth_plan = str(outdir / "truth_plan.dxf")
                correct.apply_dxf(a.plan, truth_plan, moves, model["unit_factor"])
        tmodel = load_plan(truth_plan)
        tlv = tmodel["levels"][lvn]
        holes = []
        for h in a.hole:
            fid, rng = h.split(":")
            t0, t1, z0, z1 = map(float, rng.split(","))
            holes.append({"face": fid, "t0": t0, "t1": t1, "z0": z0, "z1": z1})
        clutter = []
        if a.clutter:  # one wardrobe-like box 0.3 m off the longest room face
            f = max((f for f in tlv["faces"] if f["kind"] == "room"), key=lambda f: f["length"])
            A_, B_ = np.array(f["a"]), np.array(f["b"])
            u = (B_ - A_) / f["length"]
            n = np.array(f["n"])
            p0 = A_ + u * (f["length"] * 0.6) + n * 0.3
            p1 = p0 + u * min(1.5, f["length"] * 0.3) + n * 0.6
            clutter.append({"min": [float(min(p0[0], p1[0])), float(min(p0[1], p1[1])), 0.0],
                            "max": [float(max(p0[0], p1[0])), float(max(p0[1], p1[1])), 2.0]})
        V, F, truth = synth.build_mesh(tlv, holes=holes, clutter=clutter, default_h=a.default_height, seed=a.seed)
        T = synth.pose_matrix(a.rot, a.tilt, [float(v) for v in a.offset.split(",")])
        Vs = synth.apply_pose(V, T, noise=a.noise, scale=a.scale, seed=a.seed)
        info = {"plan": a.plan, "truth_plan": truth_plan, "level": lvn,
                "moved": [{"face": m["face"]["id"], "shift_mm": m["shift_m"] * 1000} for m in moves],
                "pose": {"rot_deg": a.rot, "tilt_deg": a.tilt, "offset_m": a.offset}, "noise_m": a.noise, "scale": a.scale,
                "holes": holes, "clutter": clutter, "triangles": int(len(F)), "truth_openings": truth["openings"],
                "heights": truth["heights"]}
        if a.bundle:
            rp = synth.roomplan_json(tlv, truth["openings"], T, default_h=a.default_height, scale=a.scale, seed=a.seed)
            ctr = []
            for c in a.controls:
                lab, v = c.rsplit("=", 1)
                ctr.append({"label": lab, "value_mm": float(v), "note": "synthetic laser"})
            zp, man = synth.make_bundle(outdir, a.project, lvn, a.room, Vs, F, rp, synth.usd_boxes_from_roomplan(rp), controls=ctr)
            info.update({"bundle": str(zp), "manifest": man, "roomplan_walls": len(rp["walls"]),
                         "roomplan_openings": len(rp["doors"]) + len(rp["windows"]) + len(rp["openings"])})
            out_file = zp
        else:
            out_file = synth.export_mesh(Vs, F, Path(a.out))
        tj = Path(str(out_file) + ".truth.json")
        tj.write_text(json.dumps(info, indent=1, default=float))
        return {"ok": True, "scan": str(out_file), "truth": str(tj), "level": lvn, "triangles": int(len(F)),
                "moved": info["moved"], "scale": a.scale}
    run_cli(go)


if __name__ == "__main__":
    main()
