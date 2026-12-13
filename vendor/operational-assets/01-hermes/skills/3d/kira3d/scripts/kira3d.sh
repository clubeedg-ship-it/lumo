#!/usr/bin/env bash
# kira3d — single entry point for the Kira 3D toolchain (headless, CPU-only).
# Usage: kira3d <command> [args]   (each command: --help)
#   room-model      plan.json -> IFC4 + GLB + .blend + DXF + 2D plan           (skill: 3d/room-model)
#   furnish-render  plan + layout -> furnished model + Cycles CPU renders      (skill: 3d/furnish-render)
#   dxf-inspect     summarise/preview an unknown DXF                           (skill: 3d/plan-import)
#   dxf-import      DXF -> plan.json + layout.json (+ round-trip compare)      (skill: 3d/plan-import)
#   dxf-export      plan(+layout) -> layered DXF R2018                         (skill: 3d/plan-import)
#   verify          model vs spec: PASS/FAIL report + images                   (skill: 3d/model-verify)
#   doctor          install receipt / environment self-test                    (skill: 3d/kira3d)
#   scan-check      phone scan vs plan: per-wall report, overlay, elevations   (skill: 3d/scan-verify)
#   scan-correct    apply approved scan corrections -> corrected DXF/plan.json (skill: 3d/scan-verify)
#   scan-synth      synthetic scan / Kira scan bundle for tests                (skill: 3d/scan-verify)
#   scan-pdf-scale  measure elevation PDF scale from the PDF itself            (skill: 3d/scan-verify)
#   scan-serve      tailnet upload endpoint + automatic job runner             (skill: 3d/scan-verify)
#   takeoff         plan.json|model.ifc|plan.dxf -> quantities.json/.csv       (skill: 3d/cost-estimate)
#   estimate        quantities x price book x specs -> estimate json/xlsx/pdf  (skill: 3d/cost-estimate)
# Contract: last stdout line is JSON; exit 0 ok, 2 spec/check failed (fix JSON), 1 error.
set -euo pipefail
SK="$HOME/.hermes/skills/3d"
PY="$HOME/opt/kira3d-venv/bin/python"
cmd="${1:-help}"; shift || true
case "$cmd" in
  room-model)     exec "$PY" "$SK/room-model/scripts/room_model.py" "$@";;
  furnish-render) exec "$PY" "$SK/furnish-render/scripts/furnish_render.py" "$@";;
  dxf-inspect)    exec "$PY" "$SK/plan-import/scripts/dxf_inspect.py" "$@";;
  dxf-import)     exec "$PY" "$SK/plan-import/scripts/dxf_to_spec.py" "$@";;
  dxf-export)     exec "$PY" "$SK/plan-import/scripts/spec_to_dxf.py" "$@";;
  verify)         exec "$PY" "$SK/model-verify/scripts/verify.py" "$@";;
  doctor)         exec "$PY" "$SK/kira3d/scripts/doctor.py" "$@";;
  scan-check)     exec "$PY" "$SK/scan-verify/scripts/scan_check.py" "$@";;
  scan-correct)   exec "$PY" "$SK/scan-verify/scripts/scan_correct.py" "$@";;
  scan-synth)     exec "$PY" "$SK/scan-verify/scripts/scan_synth.py" "$@";;
  scan-pdf-scale) exec "$PY" "$SK/scan-verify/scripts/pdf_scale.py" "$@";;
  scan-serve)     exec "$PY" "$SK/scan-verify/scripts/scan_server.py" "$@";;
  takeoff)        exec "$PY" "$SK/cost-estimate/scripts/takeoff.py" "$@";;
  estimate)       exec "$PY" "$SK/cost-estimate/scripts/estimate.py" "$@";;
  blender)        exec "$HOME/opt/bin/kira-blender" "$@";;
  help|-h|--help) sed -n '2,/^# Contract/p' "$0";;
  *) echo "unknown command: $cmd" >&2; sed -n '2,/^# Contract/p' "$0" >&2; exit 1;;
esac
