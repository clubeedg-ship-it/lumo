import sys, ezdxf, matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from ezdxf.addons.drawing import RenderContext, Frontend
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy, ColorPolicy

src, out = sys.argv[1], sys.argv[2]
d = ezdxf.readfile(src)
fig = plt.figure(figsize=(24, 16), dpi=100)
ax = fig.add_axes([0, 0, 1, 1])
import os
cfg = Configuration(background_policy=BackgroundPolicy.WHITE,
                    color_policy=ColorPolicy.COLOR if os.environ.get('COLOR') else ColorPolicy.BLACK)
Frontend(RenderContext(d), MatplotlibBackend(ax), config=cfg).draw_layout(d.modelspace())
if len(sys.argv) > 3:
    x0, y0, x1, y1 = map(float, sys.argv[3].split(','))
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1)
    ax.grid(True, which='both', lw=0.3, color='#cc8888')
    import numpy as np
    ax.set_xticks(np.arange(x0, x1, 1000)); ax.set_yticks(np.arange(y0, y1, 1000))
    ax.tick_params(labelsize=7)
    ax.set_axis_on()
fig.savefig(out, dpi=100)
