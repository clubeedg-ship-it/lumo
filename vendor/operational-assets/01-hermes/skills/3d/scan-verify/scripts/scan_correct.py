#!/usr/bin/env python3
"""kira3d scan-correct: apply APPROVED corrections from a scan-check report to the plan.

  kira3d scan-correct --report OUT/report.json --approve corrections.json|all-fail|FACE1,FACE2 --out DIR
                      [--shift FACE=MM ...]   (override a shift, e.g. after a laser check)
The LLM/human approves: edit corrections.json (approved: true, shift_mm), or name faces explicitly.
DXF plan  -> DIR/plan_corrected.dxf (vertices on the face move; DIMENSIONs re-rendered) + diff.json/diff.md
plan.json -> DIR/plan_corrected.json + DIR/plan_corrected.dxf (kira3d export) + diff; feed it to kira3d room-model.
Exit 0 ok, 2 nothing approved / bad input, 1 error.  Last stdout line = JSON.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from scanverify.cli import run_cli  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", required=True)
    ap.add_argument("--approve", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--shift", action="append", default=[])
    a = ap.parse_args()

    def go():
        from scanverify import correct
        from scanverify.planmodel import load_plan
        rep = json.loads(Path(a.report).read_text())
        plan_path = rep["plan"]["path"]
        props = {p["face"]: p for p in rep["proposed_corrections"]}
        faces_rep = {f["id"]: f for f in rep["faces"]}
        chosen = {}
        ap_ = a.approve
        if Path(ap_).exists():
            cj = json.loads(Path(ap_).read_text())
            for c in cj.get("corrections", []):
                if c.get("approved"):
                    chosen[c["face"]] = float(c["shift_mm"])
        elif ap_ == "all-fail":
            chosen = {k: float(v["shift_mm"]) for k, v in props.items()}
        else:
            for fid in [x.strip() for x in ap_.split(",") if x.strip()]:
                if fid in props:
                    chosen[fid] = float(props[fid]["shift_mm"])
                elif fid in faces_rep and faces_rep[fid].get("offset_mm") is not None:
                    chosen[fid] = float(faces_rep[fid]["offset_mm"])
                else:
                    raise ValueError(f"face {fid} has no measured offset in the report")
        for s in a.shift:
            fid, v = s.split("=")
            chosen[fid.strip()] = float(v)
        if not chosen:
            return {"ok": False, "kind": "nothing_approved", "errors": ["no correction approved"],
                    "proposed": list(props)}
        model = load_plan(plan_path)
        lv = model["levels"][rep["level"]]
        fmap = {f["id"]: f for f in lv["faces"]}
        corr = [{"face": fmap[fid], "shift_m": mm / 1000} for fid, mm in chosen.items()]
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        if model["source"]["type"] == "spec":
            res = correct.apply_spec(plan_path, str(out / "plan_corrected.json"), corr, model)
            files = {"plan_json": res["corrected_spec"], "plan_dxf": res["corrected_dxf"]}
            nxt = f"kira3d room-model --spec {res['corrected_spec']} --out <dir>  (then furnish-render / verify as usual)"
        elif model["source"]["type"] == "dxf":
            res = correct.apply_dxf(plan_path, str(out / "plan_corrected.dxf"), corr, model["unit_factor"])
            files = {"plan_dxf": str(out / "plan_corrected.dxf")}
            nxt = "kira3d dxf-inspect / dxf-import (plan-import skill) to bring the corrected DXF into room-model"
        else:
            raise ValueError("kira3d-exported DXF: correct the source plan.json instead (scan-check --plan plan.json)")
        # verify: re-read corrected plan, the corrected faces must have moved by the shift
        m2 = load_plan(files.get("plan_dxf") if model["source"]["type"] == "dxf" else files["plan_json"])
        f2 = {f["id"]: f for f in m2["levels"][rep["level"]]["faces"]}
        moved = []
        for fid, mm in chosen.items():
            f0, f1 = fmap[fid], f2.get(fid)
            if f1 is None:
                moved.append({"face": fid, "error": "face id not found after correction"})
                continue
            dv = (f1["a"][0] - f0["a"][0]) * -f0["n"][0] + (f1["a"][1] - f0["a"][1]) * -f0["n"][1]
            moved.append({"face": fid, "requested_mm": mm, "moved_mm": round(dv * 1000, 2)})
        diff = {"plan": plan_path, "report": a.report, "approved": chosen, "verify": moved, **res}
        (out / "diff.json").write_text(json.dumps(diff, indent=1, default=float))
        md = [f"# Plan corrections applied ({len(chosen)})", "", f"Source plan `{plan_path}`; report `{a.report}`.", ""]
        for v in moved:
            md.append(f"- {v['face']}: requested {v.get('requested_mm')} mm, moved {v.get('moved_mm')} mm")
        if res.get("dimension_changes") is not None:
            md += ["", "Dimension changes (all others unchanged):"]
            md += [f"- DIMENSION {d['handle']} ({d['layer']}): {d['before']} -> {d['after']} mm ({d['delta_mm']:+.1f})"
                   for d in res["dimension_changes"]] or ["- none"]
        if res.get("net_sizes_after"):
            md += ["", "Room net sizes before -> after:"]
            for rid, v in res["net_sizes_after"].items():
                b = res["net_sizes_before"][rid]
                md.append(f"- {rid}: {b['net_width_mm']} x {b['net_depth_mm']} -> {v['net_width_mm']} x {v['net_depth_mm']} mm")
        md += ["", f"Entity edits: {len(res['diff'])} (see diff.json). DXF audit: {res['audit_errors']} errors.", "",
               f"Next: {nxt}"]
        (out / "diff.md").write_text("\n".join(md) + "\n")
        ok = res["audit_errors"] == 0 and all(abs(v.get("moved_mm", 1e9) - v["requested_mm"]) < 0.5 for v in moved)
        return {"ok": ok, "files": files, "diff": str(out / "diff.json"), "diff_md": str(out / "diff.md"),
                "verify": moved, "audit_errors": res["audit_errors"],
                "dimension_changes": res.get("dimension_changes"), "next": nxt}
    run_cli(go)


if __name__ == "__main__":
    main()
