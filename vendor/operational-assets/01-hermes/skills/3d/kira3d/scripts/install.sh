#!/usr/bin/env bash
# Kira3D toolchain installer — user-space, no sudo, idempotent. Reproduces the install on a
# CPU-only Ubuntu 24.04 x86_64 host (tested on Intel i5-750: SSE4.2, no AVX).
#   bash ~/.hermes/skills/3d/kira3d/scripts/install.sh
# Installs:
#   ~/opt/blender-4.5.14-linux-x64   official Blender LTS tarball (sha256-verified), symlink ~/opt/blender
#   ~/opt/blender-syslibs            X11/GL/EGL runtime libs extracted from Ubuntu .debs (apt-get download + dpkg-deb -x)
#   ~/opt/kira3d-venv                Python 3.12 venv (uv) with requirements.lock (ifcopenshell, trimesh, ezdxf, shapely, ...)
#   ~/opt/bin/kira-blender, ~/opt/bin/kira3d   wrappers
set -euo pipefail
BV=4.5.14
SK="$(cd "$(dirname "$0")" && pwd)"
OPT="$HOME/opt"
UV="${UV:-$(command -v uv || ls -1 "$HOME"/.hermes/tools/uv-*/uv 2>/dev/null | head -1)}"
mkdir -p "$OPT/bin" "$OPT/blender-syslibs/debs"

if [ ! -x "$OPT/blender-$BV-linux-x64/blender" ]; then
  cd "$OPT"
  curl -sSfLO "https://download.blender.org/release/Blender${BV%.*}/blender-$BV-linux-x64.tar.xz"
  curl -sSfL "https://download.blender.org/release/Blender${BV%.*}/blender-$BV.sha256" -o "blender-$BV.sha256"
  grep "linux-x64.tar.xz" "blender-$BV.sha256" | sha256sum -c -
  tar xf "blender-$BV-linux-x64.tar.xz" && rm "blender-$BV-linux-x64.tar.xz"
fi
ln -sfn "$OPT/blender-$BV-linux-x64" "$OPT/blender"

if [ ! -e "$OPT/blender-syslibs/usr/lib/x86_64-linux-gnu/libXrender.so.1" ]; then
  cd "$OPT/blender-syslibs/debs"
  apt-get download libxrender1 libxfixes3 libxi6 libsm6 libice6 libgl1 libglx0 libopengl0 libglvnd0 libxt6t64 \
    libxkbcommon0 libxxf86vm1 libx11-6 libxext6 libxcb1 libxau6 libxdmcp6 libbsd0 libmd0 libx11-xcb1 libuuid1
  # optional: Mesa llvmpipe EGL (only needed for Workbench/EEVEE, which Kira3D does NOT use)
  if [ "${KIRA3D_WITH_EGL:-0}" = 1 ]; then
    apt-get download $(apt-cache depends --recurse --no-recommends --no-suggests --no-conflicts --no-breaks \
      --no-replaces --no-enhances libegl1 libegl-mesa0 libgl1-mesa-dri libgbm1 | grep -v '^ ' | grep -v '<' | sort -u \
      | grep -vE '^(libc6|libgcc-s1|libstdc\+\+6|debconf|perl-base|dpkg|gcc-14-base|tar|zlib1g)$')
  fi
  for d in *.deb; do dpkg-deb -x "$d" ..; done
fi
install -m 0755 "$SK/kira-blender.sh" "$OPT/bin/kira-blender"

if [ ! -x "$OPT/kira3d-venv/bin/python" ]; then
  "$UV" venv --python /usr/bin/python3.12 "$OPT/kira3d-venv"
fi
VIRTUAL_ENV="$OPT/kira3d-venv" "$UV" pip install -r "$SK/requirements.lock"
ln -sfn "$SK/kira3d.sh" "$OPT/bin/kira3d"
"$OPT/bin/kira3d" doctor --render-test | tail -1
