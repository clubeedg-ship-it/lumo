import ezdxf, sys
from ezdxf import bbox
d = ezdxf.readfile(sys.argv[1])
msp = d.modelspace()
for lay in ('columns', 'stairs'):
    ents = [e for e in msp.query(f'LWPOLYLINE[layer=="{lay}"]')]
    for e in ents:
        b = bbox.extents([e])
        print(lay, 'bbox', round(b.extmin.x), round(b.extmin.y), round(b.extmax.x), round(b.extmax.y))
    lines = msp.query(f'LINE[layer=="{lay}"]')
    if len(lines):
        b = bbox.extents(lines)
        print(lay, 'LINES bbox', round(b.extmin.x), round(b.extmin.y), round(b.extmax.x), round(b.extmax.y))
for e in msp.query('LINE[layer=="notes"]'):
    print('note line', e.dxf.start, e.dxf.end)
