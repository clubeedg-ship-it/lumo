import ezdxf, collections, sys
from ezdxf import bbox
d = ezdxf.readfile(sys.argv[1])
msp = d.modelspace()
print('layers:', [l.dxf.name for l in d.layers])
c = collections.Counter((e.dxftype(), e.dxf.layer) for e in msp)
for k, v in sorted(c.items(), key=lambda x: -x[1])[:40]:
    print(k, v)
b = bbox.extents(msp)
print('extents', b.extmin, b.extmax, b.size)
print('blocks', [b.name for b in d.blocks if not b.name.startswith('*')][:30])
for e in msp.query('TEXT MTEXT'):
    t = e.dxf.text if e.dxftype() == 'TEXT' else e.text
    print('T', e.dxf.layer, round(e.dxf.insert.x), round(e.dxf.insert.y), t[:60])
