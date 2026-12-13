#!/usr/bin/env bash
# Kira 3D headless Blender wrapper (user-space X/GL libs, no display, CPU only).
# Libs extracted from Ubuntu 24.04 .debs via `apt-get download` + `dpkg-deb -x` (no sudo).
export LD_LIBRARY_PATH="$HOME/opt/blender-syslibs/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
unset DISPLAY WAYLAND_DISPLAY
exec "$HOME/opt/blender/blender" --factory-startup -noaudio "$@"
