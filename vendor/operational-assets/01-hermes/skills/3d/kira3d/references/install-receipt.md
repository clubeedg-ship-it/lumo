# Kira3D install receipt (host `hermeslocal`, 2026-10-16)

Produced by `kira3d doctor` (re-run any time). Installed by the platform-engineer profile for card t_0549642a.
**No sudo / apt install used.** Everything is user-space under `~/opt` and `~/.hermes/skills/3d`.

## Host
- CPU Intel Core i5-750 @ 2.67 GHz, 4 cores/4 threads, SSE4.2, **no AVX/AVX2**; 23 GB RAM; no GPU; headless.
- Ubuntu 24.04 (glibc 2.39), x86_64. Shared with other Hermes agents (load average 4–11 during measurements).

## Components
| component | version | path | how installed |
|---|---|---|---|
| Blender (LTS) | 4.5.14 LTS (build 2026-09-15, hash 62c1db4208e8) | `~/opt/blender-4.5.14-linux-x64` (symlink `~/opt/blender`), 1.2 GB | official tarball download.blender.org, sha256 `9ba871ff2ecd…6da3` verified |
| Blender's Python | 3.11.15 | bundled | — |
| X11/GL runtime libs | Ubuntu 24.04 packages (libXrender, libXi, libXfixes, libSM, libICE, libGL/GLX/glvnd, libxkbcommon, …) | `~/opt/blender-syslibs/usr/lib/x86_64-linux-gnu`, 280 MB incl. optional Mesa EGL | `apt-get download` + `dpkg-deb -x` (no root) |
| Wrapper | — | `~/opt/bin/kira-blender` | sets LD_LIBRARY_PATH, unsets DISPLAY, `--factory-startup -noaudio` |
| Python venv | CPython 3.12.3 (system interpreter, venv via uv 0.12.3) | `~/opt/kira3d-venv`, 349 MB | `uv venv` + `uv pip install -r scripts/requirements.lock` |
| ifcopenshell | 0.9.0.post1 (incl. C++ geometry kernel) | venv | pip wheel — runs on the no-AVX CPU |
| numpy | 2.5.4 | venv | pip wheel — OK without AVX |
| trimesh | 5.1.1 | venv | pip |
| ezdxf | 1.4.5 | venv | pip |
| shapely | 2.2.0 | venv | pip |
| jsonschema / PyYAML / Pillow / pygltflib | 4.26.0 / 6.0.3 / 12.3.0 / 1.16.5 | venv | pip |
| CLI | kira3d 1.0.0 | `~/opt/bin/kira3d` → `~/.hermes/skills/3d/kira3d/scripts/kira3d.sh` | symlink |

Reproduce from scratch: `bash ~/.hermes/skills/3d/kira3d/scripts/install.sh` (idempotent).

## Render engine findings (measured on this host)
- **Cycles CPU: works headless.** OIDN denoising and CPU path guiding work without AVX.
- Workbench/EEVEE need EGL: they fail with no GL, and only run through user-space Mesa llvmpipe
  (EEVEE: 64 spp at 320×240 took 2 min 46 s). **Not used** (decision D4: Cycles CPU only).
- The tiny `doctor --render-test` scene (320×240, 16 spp, OIDN, guiding) renders in seconds.

## Measured render times — demo apartment (2 rooms, 16 furniture items)
Seconds per view, wall clock, Cycles CPU, all 4 cores. Other agents were loading the CPU at the same time
(load average 4–10; for example an unrelated `redaction_check.py` used 0.5–0.65 core), so standalone runs will be faster.
| preset | px / spp | plan | axo | eye-level | load avg |
|---|---|---|---|---|---|
| preview | 640 / 16 | 39.8 | 35.7 | 53.6 (living) / 85.4 – 95.5 (bedroom) | 7–9 |
| **draft** (default) | 800 / 24 | **86.2** | **79.6** | 182.9 (bedroom) | 8–10 |
| draft v0 (superseded) | 960 / 32 | 109.7 – 163.6 | 103.2 – 185.9 | 334.4 (living) / 408.7 (bedroom) | 4–11 |
| **final** | 1280 / 48, OIDN accurate, path guiding | **726.2 (12.1 min)** | **646.4 (10.8 min)** | **1162.0 (19.4 min, living)** | 4–9 |

Against the targets: draft plan/axo meet the ≤2 min goal; draft eye-level is ~3 min. Final plan/axo meet the
≤15 min goal; **final eye-level does NOT (19.4 min under load)**. Options: render it overnight or in the
background, use `draft` for eye views, or lower `final` samples for eye views (not yet measured).
A 1600 px / 64 spp final was estimated from these numbers at ≈15–30 min/view and was not adopted.
Scene build (geometry + materials + .blend + .glb): ≈0.1–1 s in Blender. IFC: 0.4–0.8 s. DXF: 0.05 s.
The verify numeric gates (IFC re-open, validate, geometry, GLB, clashes) take ≈5–20 s.
