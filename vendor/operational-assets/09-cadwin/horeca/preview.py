"""Preview horeca.lsp locally: parse hz-* calls, add to DXF copy with ezdxf, render PNG."""
import re, sys, ezdxf
src, lsp, out_dxf = sys.argv[1:4]
d = ezdxf.readfile(src)
msp = d.modelspace()
colors = {'H-FURN': 5, 'H-BAR': 6, 'H-KITCHEN': 30, 'H-TOILET': 1, 'H-WALL-NEW': 3, 'H-ROUTE': 140, 'H-TEXT': 7}
for n, c in colors.items():
    if n not in d.layers:
        d.layers.add(n, color=c)
d.layers.get('room_labels').off()
num = r'(-?[\d.]+)'
for line in open(lsp):
    line = line.strip()
    if m := re.match(rf'\(hz-rect "([^"]+)" {num} {num} {num} {num}\)', line):
        lay, x1, y1, x2, y2 = m.group(1), *map(float, m.groups()[1:])
        msp.add_lwpolyline([(x1, y1), (x2, y1), (x2, y2), (x1, y2)], close=True, dxfattribs={'layer': lay})
    elif m := re.match(rf'\(hz-circ "([^"]+)" {num} {num} {num}\)', line):
        lay, x, y, r = m.group(1), *map(float, m.groups()[1:])
        msp.add_circle((x, y), r, dxfattribs={'layer': lay})
    elif m := re.match(rf'\(hz-text "([^"]+)" {num} {num} {num} "([^"]*)" (T|nil)\)', line):
        lay, x, y, h, s, c = m.group(1), float(m.group(2)), float(m.group(3)), float(m.group(4)), m.group(5), m.group(6)
        t = msp.add_text(s, dxfattribs={'layer': lay, 'height': h})
        if c == 'T':
            t.set_placement((x, y), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
        else:
            t.dxf.insert = (x, y)
    elif m := re.match(r'\(hz-pline "([^"]+)" \(list (.*)\) (T|nil)\)$', line):
        lay = m.group(1)
        pts = [(float(a), float(b)) for a, b in re.findall(rf'\(list {num} {num}\)', m.group(2))]
        msp.add_lwpolyline(pts, close=(m.group(3) == 'T'), dxfattribs={'layer': lay})
d.saveas(out_dxf)
