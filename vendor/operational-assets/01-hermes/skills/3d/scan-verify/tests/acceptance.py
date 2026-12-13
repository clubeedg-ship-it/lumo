#!/usr/bin/env python3
"""Acceptance tests for the Kira3D scan-verify skill (card t_24c34389). Writes tests/results/acceptance.{json,md}.

Runs the real CLI (`kira3d ...`) and checks the CLI contract on every call (last stdout line = JSON, exit 0/2/1).
  T1 demo apartment e2e: synthetic mesh (rigid offset, ±1 cm noise, missing wall patch, clutter, bedroom.E moved
     +50 mm) -> scan-check -> scan-correct -> corrected plan.json -> kira3d room-model --no-blender
  T2 winkel plan e2e: same on the traced winkel DXF (winkel.F08 moved +50 mm) -> corrected DXF vs truth DXF
  T3 --scale-ref: demo scan scaled 0.97, one laser wall-to-wall control -> applied scale within 0.3 %
  T4 elevations: DXF audit 0 errors + PDF scale measured from the PDF within ±0.5 % (T1 + T2)
  T5 kira3d doctor + demo build (room-model --no-blender on the shipped example)
  T6 CLI contract negative cases (missing scan -> exit 2 JSON)
  T7 tailnet upload job (Kira bundle POSTed earlier): read its status/report if --job given
"""
import argparse
import json
import math
import subprocess
import sys
import time
from pathlib import Path

K = str(Path.home() / "opt" / "bin" / "kira3d")
PY = str(Path.home() / "opt" / "kira3d-venv" / "bin" / "python")
SK = Path.home() / ".hermes" / "skills" / "3d"
DEMO = SK / "kira3d" / "examples" / "demo_apartment" / "plan.json"
WINKEL = Path.home() / "kira3d-jobs" / "winkel-kelder-2026-10-18" / "plan.dxf"
sys.path.insert(0, str(SK / "scan-verify" / "scripts"))

R = {"started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "tests": {}, "calls": []}


def run(args, expect=(0, 2), timeout=1800):
    t = time.time()
    p = subprocess.run([K] + [str(a) for a in args], capture_output=True, text=True, timeout=timeout)
    lines = [ln for ln in p.stdout.strip().splitlines() if ln.strip()]
    try:
        js = json.loads(lines[-1])
        contract = True
    except (IndexError, json.JSONDecodeError):
        js, contract = {}, False
    rec = {"cmd": "kira3d " + " ".join(map(str, args)), "exit": p.returncode, "last_line_json": contract,
           "seconds": round(time.time() - t, 1), "exit_expected": list(expect)}
    R["calls"].append(rec)
    if p.returncode not in expect or not contract:
        rec["stderr_tail"] = p.stderr[-1500:]
    return p.returncode, js


def check(name, cond, evidence):
    R["tests"].setdefault(name, {"pass": True, "checks": []})
    R["tests"][name]["checks"].append({"ok": bool(cond), "evidence": evidence})
    if not cond:
        R["tests"][name]["pass"] = False
    print(("PASS " if cond else "FAIL ") + name + ": " + json.dumps(evidence, default=str)[:300], flush=True)


def e2e(name, plan, level, moved_face, out, hole, rot, offset, tol_dev=10.0):
    out.mkdir(parents=True, exist_ok=True)
    scan = out / "scan.glb" if name == "T1" else out / "scan.ply"
    c, js = run(["scan-synth", "--plan", plan, "--level", level, "--out", scan, "--move", f"{moved_face}=50",
                 "--hole", hole, "--rot", rot, f"--offset={offset}", "--noise", "0.01", "--clutter"], expect=(0,))
    check(name, c == 0, {"synth": js.get("scan"), "triangles": js.get("triangles")})
    c, js = run(["scan-check", "--plan", plan, "--scan", scan, "--level", level, "--out", out / "check"], expect=(2,))
    rep = json.loads((out / "check" / "report.json").read_text())
    faces = {f["id"]: f for f in rep["faces"]}
    mv = faces[moved_face]
    others = [f for f in rep["faces"] if f["id"] != moved_face and f["status"] in ("PASS", "FAIL")]
    worst_other = max(others, key=lambda f: abs(f["offset_mm"]))
    check(name, c == 2 and rep["status"] == "FAIL", {"exit": c, "status": rep["status"]})
    check(name, abs(mv["offset_mm"] - 50) <= tol_dev and mv["status"] == "FAIL",
          {"moved_face": moved_face, "offset_mm": mv["offset_mm"], "expected": "50 ± 10 mm", "status": mv["status"]})
    check(name, rep["summary"]["faces_fail"] == [moved_face],
          {"faces_fail": rep["summary"]["faces_fail"], "faces_checked": rep["summary"]["faces_checked"],
           "worst_other": [worst_other["id"], worst_other["offset_mm"]]})
    hole_face = hole.split(":")[0]
    hf = faces[hole_face]
    gap = [it for it in rep["openings"].get(hole_face, []) if it["kind"] == "gap"]
    check(name, hf["status"] == "PASS" and gap,
          {"missing_patch_face": hole_face, "status": hf["status"], "coverage": hf["coverage"],
           "reported_gap": gap[0]["scan"] if gap else None})
    dims_fail = rep["summary"]["dims_fail"]
    check(name, all(d["status"] != "FAIL" or moved_face in d["faces"] for d in rep["dims"]),
          {"dims_fail": dims_fail, "dims": [(d["id"], d["status"], d.get("dev_mm")) for d in rep["dims"]]})
    check(name, rep["registration"]["stats"]["inlier_frac_3cm"] > 0.6,
          {"registration": rep["registration"]["stats"], "theta_deg": rep["registration"]["theta_deg"]})
    # correction: LLM-approved (here: approve exactly the failing face)
    cj = json.loads((out / "check" / "corrections.json").read_text())
    for cc in cj["corrections"]:
        cc["approved"] = cc["face"] == moved_face
    (out / "check" / "corrections_approved.json").write_text(json.dumps(cj, indent=1))
    c, js = run(["scan-correct", "--report", out / "check" / "report.json", "--approve", out / "check" / "corrections_approved.json",
                 "--out", out / "corrected"], expect=(0,))
    check(name, c == 0 and js.get("audit_errors") == 0,
          {"exit": c, "verify": js.get("verify"), "audit_errors": js.get("audit_errors"), "files": js.get("files")})
    return rep, js


def compare_faces(plan_a, plan_b, level):
    from scanverify.planmodel import load_plan
    A = {f["id"]: f for f in load_plan(str(plan_a))["levels"][level]["faces"]}
    B = {f["id"]: f for f in load_plan(str(plan_b))["levels"][level]["faces"]}
    worst = 0.0
    for fid, f in A.items():
        g = B.get(fid)
        if g is None:
            continue
        for k in ("a", "b"):
            worst = max(worst, math.hypot(f[k][0] - g[k][0], f[k][1] - g[k][1]))
    return round(worst * 1000, 3), len(A), len(B)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent / "results"))
    ap.add_argument("--job", help="scan-serve job id of the POSTed synthetic winkel bundle")
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    only = set(a.only.split(",")) if a.only else None

    if not only or "T1" in only:
        rep, js = e2e("T1", DEMO, "main", "bedroom.E", out / "T1_demo", "living.N:0.2,1.2,0.5,1.6", 37, "2.3,-1.4,0.7")
        # corrected plan.json: bedroom net width 3500 -> 3550; living unchanged; feeds room-model
        d = json.loads((out / "T1_demo" / "corrected" / "diff.json").read_text())
        check("T1", d["net_sizes_after"]["bedroom"]["net_width_mm"] == 3550.0 and
              d["net_sizes_after"]["living"] == d["net_sizes_before"]["living"],
              {"net_before": d["net_sizes_before"], "net_after": d["net_sizes_after"]})
        truth = out / "T1_demo" / "truth_plan.json"
        w, na, nb = compare_faces(truth, out / "T1_demo" / "corrected" / "plan_corrected.json", "main")
        check("T1", w <= 10.0, {"corrected_vs_truth_max_vertex_diff_mm": w, "faces": [na, nb]})
        c, js2 = run(["room-model", "--spec", out / "T1_demo" / "corrected" / "plan_corrected.json", "--out",
                      out / "T1_demo" / "room_model_corrected", "--no-blender"], expect=(0,))
        check("T1", c == 0, {"room_model_on_corrected_plan": {k: js2.get(k) for k in ("ok", "outputs", "files") if k in js2} or js2})
    if not only or "T2" in only:
        rep, js = e2e("T2", WINKEL, "winkel", "winkel.F08", out / "T2_winkel", "winkel.F01:3.0,4.5,0.4,1.6", 112, "5.1,-3.3,0.2")
        d = json.loads((out / "T2_winkel" / "corrected" / "diff.json").read_text())
        ch = d["dimension_changes"]
        check("T2", len(ch) == 1 and abs(ch[0]["delta_mm"] - rep["faces"][[f["id"] for f in rep["faces"]].index("winkel.F08")]["offset_mm"]) < 0.5,
              {"dimension_changes": ch, "note": "only the dimension ending on the moved wall (10.03 m) changes"})
        import ezdxf
        a0 = {e.dxf.handle: round(e.get_measurement(), 2) for e in ezdxf.readfile(WINKEL).modelspace().query("DIMENSION")}
        a1 = {e.dxf.handle: round(e.get_measurement(), 2) for e in
              ezdxf.readfile(out / "T2_winkel" / "corrected" / "plan_corrected.dxf").modelspace().query("DIMENSION")}
        unchanged = sum(1 for h in a0 if abs(a0[h] - a1.get(h, -1)) < 0.05)
        check("T2", unchanged == len(a0) - 1, {"dimensions_total": len(a0), "unchanged": unchanged})
        w, na, nb = compare_faces(out / "T2_winkel" / "truth_plan.dxf", out / "T2_winkel" / "corrected" / "plan_corrected.dxf", "winkel")
        check("T2", w <= 2.0, {"corrected_vs_truth_max_vertex_diff_mm": w, "faces": [na, nb]})
    if not only or "T3" in only:
        o = out / "T3_scale"
        o.mkdir(parents=True, exist_ok=True)
        c, js = run(["scan-synth", "--plan", DEMO, "--out", o / "scan_097.ply", "--move", "bedroom.E=50", "--rot", "-71",
                     "--offset=0.4,3.2,-0.3", "--scale", "0.97", "--noise", "0.01"], expect=(0,))
        c, js = run(["scan-check", "--plan", DEMO, "--scan", o / "scan_097.ply", "--out", o / "noref", "--no-elevations"], expect=(2,))
        rep0 = json.loads((o / "noref" / "report.json").read_text())
        check("T3", not rep0["scale"]["true_scale"],
              {"without_ref": {"plan_fit_scale": rep0["scale"]["plan_fit_scale"], "true_scale": rep0["scale"]["true_scale"],
                               "warning": [w for w in rep0["warnings"] if "scale" in w][:1]}})
        c, js = run(["scan-check", "--plan", DEMO, "--scan", o / "scan_097.ply", "--out", o / "ref", "--no-elevations",
                     "--scale-ref", "living.W|living.E=5000"], expect=(2,))
        rep = json.loads((o / "ref" / "report.json").read_text())
        s = rep["scale"]["applied_scale"]
        err = (s * 0.97 - 1) * 100
        check("T3", abs(err) <= 0.3, {"applied_scale": s, "true_factor": round(1 / 0.97, 6), "residual_pct": round(err, 4),
                                      "refs": rep["scale"].get("refs_used")})
        mv = next(f for f in rep["faces"] if f["id"] == "bedroom.E")
        check("T3", rep["summary"]["faces_fail"] == ["bedroom.E"] and abs(mv["offset_mm"] - 50) < 10,
              {"faces_fail": rep["summary"]["faces_fail"], "bedroom.E_offset_mm": mv["offset_mm"]})
    if not only or "T4" in only:
        for t, d in (("T1", out / "T1_demo"), ("T2", out / "T2_winkel")):
            ej = d / "check" / "elevations" / "elevations.json"
            if not ej.exists():
                continue
            c, js = run(["scan-pdf-scale", "--elevations", ej], expect=(0,))
            check("T4", c == 0 and js.get("ok"), {"set": t, "count": js.get("count"), "worst_dev_pct": js.get("worst_dev_pct"),
                                                   "all_vector": all(r.get("vector") for r in js.get("rows", [])),
                                                   "dxf_audit_errors": sum(r["dxf_audit_errors"] for r in js.get("rows", []))})
            el = json.loads(ej.read_text())
            has = all(e["length_mm"] > 0 and e["height_mm"] > 0 for e in el)
            ops = [o_ for e in el for o_ in e["openings"] if o_["source"] in ("scan", "roomplan")]
            check("T4", has and ops and all(o_["head_mm"] is not None for o_ in ops),
                  {"set": t, "elevations": len(el), "openings_measured": len(ops),
                   "example": ops[0] if ops else None})
    if not only or "T5" in only:
        c, js = run(["doctor"], expect=(0,))
        check("T5", c == 0 and js.get("ok"), {"doctor": js})
        c, js = run(["room-model", "--spec", DEMO, "--out", out / "T5_demo_build", "--no-blender"], expect=(0,))
        check("T5", c == 0, {"demo_build_no_blender": {k: js.get(k) for k in list(js)[:6]}})
    if not only or "T6" in only:
        c, js = run(["scan-check", "--plan", DEMO, "--scan", out / "does_not_exist.ply", "--out", out / "T6"], expect=(2,))
        check("T6", c == 2 and js.get("ok") is False and js.get("kind") == "input_error", {"missing_scan": js})
        bad_calls = [x for x in R["calls"] if not x["last_line_json"] or x["exit"] not in x["exit_expected"]]
        check("T6", not bad_calls, {"calls": len(R["calls"]), "contract_violations": bad_calls})
    if a.job:
        jd = Path.home() / "kira3d-jobs" / "scan-jobs" / a.job
        st = json.loads((jd / "status.json").read_text())
        rep = json.loads((jd / "out" / "report.json").read_text())
        f8 = next(f for f in rep["faces"] if f["id"] == "winkel.F08")
        check("T7", st["state"] == "done" and rep["summary"]["faces_fail"] == ["winkel.F08"] and abs(f8["offset_mm"] - 50) <= 10,
              {"job": a.job, "state": st["state"], "source": st.get("source"), "runtime_s": st.get("runtime_s"),
               "faces_fail": rep["summary"]["faces_fail"], "F08_offset_mm": f8["offset_mm"],
               "roomplan_items": rep["scan"]["roomplan_items"], "controls": rep["controls"],
               "notify": (jd / "notify.txt").read_text() if (jd / "notify.txt").exists() else None})
    R["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    R["all_pass"] = all(t["pass"] for t in R["tests"].values())
    name = "acceptance" + ("_" + "_".join(sorted(only)) if only else "")
    (out / f"{name}.json").write_text(json.dumps(R, indent=1, default=str))
    md = [f"# scan-verify acceptance ({R['finished']}): {'ALL PASS' if R['all_pass'] else 'FAILURES'}", ""]
    for tn, t in R["tests"].items():
        md.append(f"## {tn}: {'PASS' if t['pass'] else 'FAIL'}")
        for ck in t["checks"]:
            md.append(f"- {'ok' if ck['ok'] else 'FAIL'}: `{json.dumps(ck['evidence'], default=str)[:600]}`")
        md.append("")
    md.append("## CLI calls")
    for cl in R["calls"]:
        md.append(f"- exit {cl['exit']} (expected {cl['exit_expected']}), last line JSON {cl['last_line_json']}, {cl['seconds']} s: `{cl['cmd'][:200]}`")
    (out / f"{name}.md").write_text("\n".join(md) + "\n")
    print(json.dumps({"ok": R["all_pass"], "tests": {k: v["pass"] for k, v in R["tests"].items()}, "report": str(out / f"{name}.md")}))
    sys.exit(0 if R["all_pass"] else 2)


if __name__ == "__main__":
    main()
