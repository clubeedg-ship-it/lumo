"""Kira3D scan-verify: phone/LiDAR scan -> plan check, corrected DXF and wall elevations.

Modules
  planmodel   plan.json (kira3d spec) or foreign DXF -> PlanModel (faces, rooms, dims, openings), metres
  scanio      OBJ/PLY/GLB/GLTF/USDZ/RoomPlan JSON/Kira scan bundle -> triangle mesh + metadata
  analyze     level, slice, register (2D rigid), fit faces, dims, ceilings, openings
  correct     apply approved face shifts to DXF / plan.json
  elevations  one elevation per wall: DXF (paperspace 1:50 A3) + vector PDF
  report      report.json / report.md / overlay PNG
  synth       synthetic scans and Kira scan bundles for tests
"""
__version__ = "1.0.0"
