"""viz — decision-grade drawings for Otto.

Reusable 2D "as-installed" scene primitives for any cuttingedge object: wall-mounted
arms, arches/canopies (LED tube), kiosks, wall layouts. All coordinates in MILLIMETRES.
Equal-aspect, silhouette-first, minimal ink. See the `visualize` skill for the standard.

Typical use (Tom Dix):

    from viz import Scene, render_variants
    def build(sc, start_deg):
        sc.wall(side="right")                       # existing structure, black
        sc.mount(x=0, y=0, w=40, h=200)             # fixed metal base, red
        sc.arm(origin=(0, 200), length=1750, n=5,   # the made part, green
               start_deg=start_deg, end_deg=0, w_base=69, w_tip=30)
        sc.scale_bar(500)
    render_variants(
        slug="palm-arm-sweep",
        caption="Palm arm — sweep options. A gentle · B medium · C full quarter. 175 cm, 5 tapered segments.",
        variants=[("A", lambda sc: build(sc, 60)), ("B", lambda sc: build(sc, 75)), ("C", lambda sc: build(sc, 90))],
    )
"""
from __future__ import annotations

import math
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Sequence

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Polygon, Rectangle  # noqa: E402

OPS = Path(__file__).resolve().parents[2]          # .../operations
CANVAS_ITEMS = OPS / "canvas" / "items"
BUILD_CANVAS = OPS / "scripts" / "build_canvas.py"

# Colour semantics — fixed across every drawing so Otto learns them once.
COL = {
    "structure": "#1a1a1a",   # existing building: wall, floor, ceiling
    "mount":     "#d62828",   # fixed metal parts drilled into structure
    "made":      "#2a9d3f",   # the thing we make (arm, arch, unit)
    "ref":       "#8c8c8c",   # references: scale bar, person, dimension
    "ghost":     "#d9d9d9",   # existing furniture / context, faint
}


@dataclass
class Scene:
    """One panel. Draw with primitives; extents are tracked for shared framing."""
    ax: plt.Axes
    label: str = ""
    xs: list = field(default_factory=list)
    ys: list = field(default_factory=list)
    _deferred: list = field(default_factory=list)   # context drawn once bounds are known

    # ---- bookkeeping -------------------------------------------------
    def _track(self, pts):
        for x, y in pts:
            self.xs.append(x); self.ys.append(y)

    # ---- existing structure (deferred: needs final bounds) ----------
    def wall(self, x: float = 0, side: str = "right", thickness: float = 80):
        """Vertical wall whose FACE is at x. side='right' → wall mass at x>0."""
        self._deferred.append(("wall", x, side, thickness))

    def floor(self, y: float = 0, thickness: float = 60):
        self._deferred.append(("floor", y, thickness))

    def ceiling(self, y: float, thickness: float = 60):
        self._deferred.append(("ceiling", y, thickness))

    # ---- fixed metal parts --------------------------------------------
    def mount(self, x: float, y: float, w: float, h: float, side: str = "right"):
        """Base plate/pin on the wall face. (x,y)=bottom at wall face; grows away from wall."""
        x0 = x - w if side == "right" else x
        self.ax.add_patch(Rectangle((x0, y), w, h, facecolor=COL["mount"], edgecolor="none", zorder=3))
        self._track([(x0, y), (x0 + w, y + h)])

    # ---- the made part ------------------------------------------------
    def arm(self, origin, length: float, n: int, start_deg: float, end_deg: float,
            w_base: float, w_tip: float, weights: Sequence[float] | None = None,
            ease: str = "uniform", outward: int = -1, color: str | None = None):
        """A curved tapered member built from n STRAIGHT segments (facets visible).

        start_deg/end_deg: direction of the first/last segment, degrees from horizontal
        (90 = straight up, 0 = horizontal). outward=-1 draws away from a wall on the right.
        weights: relative segment lengths base→tip (default: gently decreasing).
        ease: 'uniform' | 'early' (bends near base) | 'late' (bends near tip).
        Returns the centreline points.
        """
        if weights is None:
            weights = [1 - 0.38 * i / max(n - 1, 1) for i in range(n)]
        tot = sum(weights)
        seg_len = [length * w / tot for w in weights]
        ts = [i / max(n - 1, 1) for i in range(n)]
        if ease == "early":
            ts = [1 - (1 - t) ** 2 for t in ts]
        elif ease == "late":
            ts = [t ** 2 for t in ts]
        angs = [start_deg + (end_deg - start_deg) * t for t in ts]

        pts = [tuple(origin)]
        s = 0.0
        widths = [w_base]
        for L, a in zip(seg_len, angs):
            r = math.radians(a)
            x, y = pts[-1]
            pts.append((x + outward * L * math.cos(r), y + L * math.sin(r)))
            s += L
            widths.append(w_base + (w_tip - w_base) * s / length)

        fc = color or COL["made"]
        for i in range(n):
            (x0, y0), (x1, y1) = pts[i], pts[i + 1]
            r = math.radians(angs[i])
            nx, ny = -math.sin(r), outward * math.cos(r)          # unit normal
            h0, h1 = widths[i] / 2, widths[i + 1] / 2
            quad = [(x0 + nx * h0, y0 + ny * h0), (x1 + nx * h1, y1 + ny * h1),
                    (x1 - nx * h1, y1 - ny * h1), (x0 - nx * h0, y0 - ny * h0)]
            self.ax.add_patch(Polygon(quad, closed=True, facecolor=fc,
                                      edgecolor="#1f6b2c", linewidth=1.0, zorder=4))
            self._track(quad)
        return pts

    def box(self, x: float, y: float, w: float, h: float, color: str | None = None, zorder=4):
        """A rectangle in elevation/plan (kiosk, unit, panel)."""
        self.ax.add_patch(Rectangle((x, y), w, h, facecolor=color or COL["made"],
                                    edgecolor="#1f6b2c", linewidth=1.0, zorder=zorder))
        self._track([(x, y), (x + w, y + h)])

    def polyline(self, pts, width: float = 20, color: str | None = None):
        """Constant-width path (e.g. an LED tube arch). pts = centreline in mm."""
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
        self.ax.plot(xs, ys, color=color or COL["made"], linewidth=max(width / 10, 1.5),
                     solid_capstyle="round", solid_joinstyle="round", zorder=4)
        self._track(pts)

    # ---- references ---------------------------------------------------
    def person(self, x: float, y: float = 0, height: float = 1750):
        """Faint standing-person silhouette for scale. Feet at y."""
        hw = height * 0.13
        body_h = height * 0.84
        self.ax.add_patch(Rectangle((x - hw / 2, y), hw, body_h, facecolor=COL["ghost"],
                                    edgecolor="none", zorder=1))
        self.ax.add_patch(plt.Circle((x, y + body_h + height * 0.08), height * 0.075,
                                     facecolor=COL["ghost"], edgecolor="none", zorder=1))
        self._track([(x - hw, y), (x + hw, y + height)])

    def scale_bar(self, length: float = 500):
        self._deferred.append(("scale", length))

    def dimension(self, p0, p1, text: str):
        """One dimension line with text — use sparingly (max 1–2 per panel)."""
        self.ax.annotate("", xy=p1, xytext=p0,
                         arrowprops=dict(arrowstyle="<->", color=COL["ref"], lw=0.9))
        mx, my = (p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2
        self.ax.text(mx, my, text, color=COL["ref"], fontsize=9, ha="center", va="bottom")
        self._track([p0, p1])

    # ---- finalize -------------------------------------------------------
    def finalize(self, xlim, ylim):
        ax = self.ax
        floor_y = next((d[1] for d in self._deferred if d[0] == "floor"), None)
        for d in self._deferred:
            if d[0] == "wall":
                _, x, side, t = d
                x0 = x if side == "right" else x - t
                y0 = floor_y if floor_y is not None else ylim[0]
                ax.add_patch(Rectangle((x0, y0), t, ylim[1] - y0,
                                       facecolor=COL["structure"], edgecolor="none", zorder=2))
            elif d[0] == "floor":
                _, y, t = d
                ax.add_patch(Rectangle((xlim[0], y - t), xlim[1] - xlim[0], t,
                                       facecolor=COL["structure"], edgecolor="none", zorder=2))
            elif d[0] == "ceiling":
                _, y, t = d
                ax.add_patch(Rectangle((xlim[0], y), xlim[1] - xlim[0], t,
                                       facecolor=COL["structure"], edgecolor="none", zorder=2))
            elif d[0] == "scale":
                _, L = d
                span = xlim[1] - xlim[0]
                x0 = xlim[0] + span * 0.06
                y0 = ylim[0] + (ylim[1] - ylim[0]) * 0.06
                ax.plot([x0, x0 + L], [y0, y0], color=COL["ref"], lw=2.5, zorder=5)
                ax.text(x0 + L / 2, y0 + (ylim[1] - ylim[0]) * 0.03,
                        f"{int(L/10)} cm", color=COL["ref"], fontsize=9, ha="center", va="bottom")
        ax.set_xlim(*xlim); ax.set_ylim(*ylim)
        ax.set_aspect("equal", adjustable="box")
        ax.axis("off")
        if self.label:
            ax.text(0.03, 0.97, self.label, transform=ax.transAxes, fontsize=22,
                    fontweight="bold", ha="left", va="top", color="#111")


def render_variants(slug: str, caption: str,
                    variants: Sequence[tuple[str, Callable[[Scene], None]]],
                    margin: float = 0.12, panel_in: float = 4.2, dpi: int = 150,
                    out_dir: Path = CANVAS_ITEMS) -> Path:
    """Draw variants side by side at ONE shared scale/framing, save to the canvas.

    variants: [(label, build_fn)] — build_fn(scene) draws with the primitives.
    Returns the PNG path. Also writes the caption sidecar and rebuilds the canvas index.
    """
    n = len(variants)
    fig, axes = plt.subplots(1, n, figsize=(panel_in * n, panel_in * 1.15))
    if n == 1:
        axes = [axes]
    scenes = []
    for ax, (label, build) in zip(axes, variants):
        sc = Scene(ax=ax, label=label)
        build(sc)
        scenes.append(sc)
    xs = [x for s in scenes for x in s.xs]; ys = [y for s in scenes for y in s.ys]
    if not xs:
        raise ValueError("nothing drawn")
    dx, dy = max(xs) - min(xs), max(ys) - min(ys)
    span = max(dx, dy) or 1
    pad = span * margin
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    half = span / 2 + pad
    xlim, ylim = (cx - half, cx + half), (cy - half, cy + half)
    for sc in scenes:
        sc.finalize(xlim, ylim)
    fig.patch.set_facecolor("white")
    fig.tight_layout(pad=0.4)

    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y-%m-%dT%H-%M-%S")
    png = out_dir / f"{ts}__{slug}.png"
    fig.savefig(png, dpi=dpi, facecolor="white")
    plt.close(fig)
    png.with_suffix(".txt").write_text(caption.strip() + "\n")
    if BUILD_CANVAS.exists():
        subprocess.run([sys.executable, str(BUILD_CANVAS)], check=False)
    return png


__all__ = ["Scene", "render_variants", "COL"]
