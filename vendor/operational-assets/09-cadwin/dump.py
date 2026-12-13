import ezdxf, sys
d = ezdxf.readfile(sys.argv[1])
msp = d.modelspace()
for lay in sys.argv[2].split(','):
    for e in msp.query(f'*[layer=="{lay}"]'):
        t = e.dxftype()
        if t == 'LWPOLYLINE':
            pts = [(round(p[0]), round(p[1])) for p in e.get_points('xy')]
            print(lay, t, 'closed' if e.closed else 'open', len(pts), pts)
        elif t == 'LINE':
            print(lay, t, (round(e.dxf.start.x), round(e.dxf.start.y)), (round(e.dxf.end.x), round(e.dxf.end.y)))
        elif t == 'ARC':
            print(lay, t, 'c', (round(e.dxf.center.x), round(e.dxf.center.y)), 'r', round(e.dxf.radius), round(e.dxf.start_angle), round(e.dxf.end_angle))
