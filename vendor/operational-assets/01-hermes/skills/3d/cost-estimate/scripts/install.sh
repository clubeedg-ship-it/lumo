#!/usr/bin/env bash
# cost-estimate: user-space install into the shared Kira3D venv (no sudo, idempotent).
#   bash ~/.hermes/skills/3d/cost-estimate/scripts/install.sh
set -euo pipefail
SK="$(cd "$(dirname "$0")" && pwd)"
UV="${UV:-$(command -v uv || ls -1 "$HOME"/.hermes/tools/uv-*/uv 2>/dev/null | head -1)}"
VENV="$HOME/opt/kira3d-venv"
[ -x "$VENV/bin/python" ] || bash "$HOME/.hermes/skills/3d/kira3d/scripts/install.sh"
VIRTUAL_ENV="$VENV" "$UV" pip install -r "$SK/requirements.lock"
"$VENV/bin/python" -c "import openpyxl, reportlab; from reportlab.platypus import SimpleDocTemplate; print('cost-estimate deps OK', openpyxl.__version__, reportlab.Version)"
"$HOME/opt/bin/kira3d" doctor | tail -1
