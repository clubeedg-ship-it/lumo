#!/usr/bin/env python3
"""Import reusable CuttingEdge operational tools into Lumo without project data.

The source export is authoritative for provenance. This importer preserves source
paths under vendor/operational-assets/ and excludes models, media, dependencies,
secrets and project-specific runtime data.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SOURCE = Path('/home/otavio/executive/exports/cutting-edge-operational-assets-20261212/cutting-edge-operational-assets')
DEST = REPO / 'vendor' / 'operational-assets'

DIRECTORIES = [
    '01-hermes/skills/3d',
    '01-hermes/skills/devops/oopuo-publish',
    '01-hermes/skills/productivity/cutting-edge-quote',
    '04-command-family/work-oo',
    '06-viewers/cart-3d',
    '08-ce-operations/operations/scripts',
    '08-ce-operations/operations/tests',
    '09-cadwin',
]
FILES = [
    '08-ce-operations/operations/CORE-RESULT.md',
    '08-ce-operations/operations/TOMDIX-SPEC.md',
    '09-cadwin/README.md',
]
# The building viewer is retained as runtime reference only, without its client model/data.
REFERENCE_DIRECTORIES = [
    '06-viewers/actual-couture/viewer',
    '06-viewers/actual-couture/tools',
]
EXCLUDED_NAMES = {'.git', 'node_modules', '__pycache__', '.venv', 'venv'}
EXCLUDED_SUFFIXES = {'.glb', '.gltf', '.blend', '.dwg', '.dxf', '.png', '.jpg', '.jpeg', '.webp', '.mp4', '.mov'}
EXCLUDED_PARTS = {'assets', 'downloads', 'evidence', 'model', 'data'}


def selected(path: Path, reference=False) -> bool:
    rel = path.relative_to(SOURCE)
    if any(part in EXCLUDED_NAMES for part in rel.parts):
        return False
    if path.suffix.lower() in EXCLUDED_SUFFIXES:
        return False
    # Client-specific actual-couture source packages are reference-only. Keep source code/docs,
    # but never copy the actual project model, evidence, downloads or raw assets.
    if reference and any(part in EXCLUDED_PARTS for part in rel.parts):
        return False
    return path.is_file()


def main() -> None:
    if not SOURCE.is_dir():
        raise SystemExit(f'missing source export: {SOURCE}')
    if DEST.exists():
        shutil.rmtree(DEST)
    DEST.mkdir(parents=True)
    files: list[dict] = []
    selected_paths: list[tuple[Path, bool]] = []
    for directory in DIRECTORIES:
        base = SOURCE / directory
        selected_paths.extend((p, False) for p in base.rglob('*') if selected(p))
    for file in FILES:
        p = SOURCE / file
        if selected(p):
            selected_paths.append((p, False))
    for directory in REFERENCE_DIRECTORIES:
        base = SOURCE / directory
        selected_paths.extend((p, True) for p in base.rglob('*') if selected(p, reference=True))
    seen: set[str] = set()
    for source, reference in sorted(selected_paths, key=lambda item: str(item[0])):
        rel = str(source.relative_to(SOURCE))
        if rel in seen:
            continue
        seen.add(rel)
        target = DEST / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        data = target.read_bytes()
        files.append({
            'path': str(target.relative_to(REPO)),
            'source_archive_path': rel,
            'source_path': str(source),
            'sha256': hashlib.sha256(data).hexdigest(),
            'bytes': len(data),
            'status': 'reference-runtime' if reference else 'reusable-operational-tool',
        })
    manifest = {
        'name': 'lumo-operational-assets',
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'source_export': str(SOURCE),
        'included_groups': DIRECTORIES + FILES + REFERENCE_DIRECTORIES,
        'excluded': ['client/project models and evidence', 'raw media', 'dependencies', 'secrets', 'git objects'],
        'files': files,
    }
    (DEST / 'IMPORT-MANIFEST.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps({'status': 'PASS', 'files': len(files), 'bytes': sum(f['bytes'] for f in files), 'destination': str(DEST)}, indent=2))


if __name__ == '__main__':
    main()
