# Kira scan bundle v1 (shared interface; iPhone app card + scan-verify)

Do not change without commenting on both cards. This file records what the server accepts.

File name: `<project>_<level>_<room>_<UTC timestamp>.zip`, e.g. `winkel-kelder_winkel_shop_20261018T111456Z.zip`
(project/level/room: `[A-Za-z0-9.-]`, timestamp `YYYYMMDDTHHMMSSZ`; ISO `YYYY-MM-DDTHH-MM-SSZ` is also accepted).

| member | required | content |
|---|---|---|
| `manifest.json` | yes | `{"schema":"kira-scan/1","project","level","room","device","app_version","captured_at" (ISO UTC),"units":"m","up_axis":"Y","files":{...}}` |
| `room.json` | recommended | Apple RoomPlan `CapturedRoom` via Swift `JSONEncoder`: `walls`, `doors`, `windows`, `openings`, `objects` (+ `floors`). Each item: `dimensions` [w,h,d] m, `transform` 4x4 column-major (flat 16 floats, or 4 column arrays), ARKit world, Y-up, metres; `category` like `{"door":{"isOpen":false}}`; `identifier`, `parentIdentifier` |
| `room.usdz` | optional | RoomPlan parametric export. Only an ASCII `.usda` layer is read (binary USDC is not); it is a fallback only |
| `mesh.ply` | recommended | ARKit scene reconstruction mesh, world coords, metres, binary little-endian, vertices + faces. PRIMARY geometry for the wall check |
| `controls.csv` | optional | `label,value_mm,note` laser measurements; labels: plan dimension id (`D07`), `dim:9.73`, wall pair `FACE_A\|FACE_B`, `height:<room>` |
| `photos/` + `photos.json` | optional | JPEGs + camera transforms (kept, not analysed in v1) |

`manifest.files` is accepted as `{filename: {"sha256": "...", "bytes": N}}` (sha256 verified when present),
`{role: filename}` or a list of filenames. Missing manifest / no geometry / sha mismatch -> rejected (HTTP 400 or
`scan-inbox/_rejected/<name>.why.txt`).

`mesh.ply` and `room.json` must be in the same ARKit world frame: RoomPlan doors/windows are mapped onto plan walls
with the transform found from the mesh.

Upload: `POST http://100.68.94.38:8790/scan`, header `Authorization: Bearer <token>`, multipart field `file`
(or raw `application/zip` body + `X-Filename`). Response `{"ok":true,"job_id":"...","status_url":...}`.
Status: `GET /scan/<job_id>` -> `state` queued|running|done|failed|error, `result`, `files` (links).
