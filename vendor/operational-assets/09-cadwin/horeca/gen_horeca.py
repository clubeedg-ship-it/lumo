"""Generate AutoLISP that draws a horeca (brasserie) concept on jan-van-94 ground floor.
Coordinates in mm, matching the traced DXF."""
import sys

out = []
def L(s): out.append(s)

def q(s): return '"' + s.replace('"', '\\"') + '"'

def rect(lay, x1, y1, x2, y2):
    L(f'(hz-rect {q(lay)} {x1} {y1} {x2} {y2})')

def pline(lay, pts, closed=False):
    p = ' '.join(f'(list {x} {y})' for x, y in pts)
    L(f'(hz-pline {q(lay)} (list {p}) {"T" if closed else "nil"})')

def circ(lay, x, y, r):
    L(f'(hz-circ {q(lay)} {x} {y} {r})')

def txt(lay, x, y, h, s, center=True):
    L(f'(hz-text {q(lay)} {x} {y} {h} {q(s)} {"T" if center else "nil"})')

CH, OFF = 450, 100  # chair size, gap to table

def chair(x, y):
    rect('H-FURN', x - CH/2, y - CH/2, x + CH/2, y + CH/2)

def t2(cx, cy):  # 700x700, chairs N/S
    rect('H-FURN', cx-350, cy-350, cx+350, cy+350)
    d = 350 + OFF + CH/2
    chair(cx, cy + d); chair(cx, cy - d)
    return 2

def t4(cx, cy):  # 800 wide x 1200 deep, 2 chairs W + 2 chairs E
    rect('H-FURN', cx-400, cy-600, cx+400, cy+600)
    d = 400 + OFF + CH/2
    for dy in (300, -300):
        chair(cx - d, cy + dy); chair(cx + d, cy + dy)
    return 4

# ---- helpers in LISP
L('''(defun hz-layer (n c lw)
  (if (not (tblsearch "LAYER" n))
    (entmake (list '(0 . "LAYER") '(100 . "AcDbSymbolTableRecord") '(100 . "AcDbLayerTableRecord")
                   (cons 2 n) '(70 . 0) (cons 62 c) '(6 . "Continuous") (cons 370 lw)))))
(defun hz-pline (lay pts cl)
  (entmake (append (list '(0 . "LWPOLYLINE") '(100 . "AcDbEntity") (cons 8 lay) '(100 . "AcDbPolyline")
                         (cons 90 (length pts)) (cons 70 (if cl 1 0)))
                   (mapcar '(lambda (p) (cons 10 p)) pts))))
(defun hz-rect (lay x1 y1 x2 y2)
  (hz-pline lay (list (list x1 y1) (list x2 y1) (list x2 y2) (list x1 y2)) T))
(defun hz-circ (lay x y r)
  (entmake (list '(0 . "CIRCLE") (cons 8 lay) (list 10 x y 0.0) (cons 40 r))))
(defun hz-text (lay x y h s c)
  (if c
    (entmake (list '(0 . "TEXT") (cons 8 lay) (list 10 x y 0.0) (cons 40 h) (cons 1 s)
                   '(72 . 1) '(73 . 2) (list 11 x y 0.0)))
    (entmake (list '(0 . "TEXT") (cons 8 lay) (list 10 x y 0.0) (cons 40 h) (cons 1 s)))))
(defun hz-off (n / l)
  (if (setq l (tblobjname "LAYER" n))
    (progn (setq l (entget l))
      (entmod (subst (cons 62 (- (abs (cdr (assoc 62 l))))) (assoc 62 l) l)))))
(setvar "OSMODE" 0)
(hz-layer "H-FURN" 5 18)
(hz-layer "H-BAR" 6 25)
(hz-layer "H-KITCHEN" 30 25)
(hz-layer "H-TOILET" 1 25)
(hz-layer "H-WALL-NEW" 3 50)
(hz-layer "H-ROUTE" 140 25)
(hz-layer "H-TEXT" 7 25)
(hz-off "room_labels")''')

seats = 0
# ---- RESTAURANT (south hall, h=4.05)
seats += t2(26050, -15500)
for cy in (-12450, -14650):
    seats += t4(27750, cy)
    seats += t4(30400, cy)
for cy in (-10150, -12350, -14550):
    seats += t2(32600, cy)
# north band
seats += t4(25900, -8200)
seats += t4(28400, -8300)
table_seats = seats

# ---- BAR
rect('H-BAR', 29900, -6500, 33600, -5960)
txt('H-TEXT', 31750, -6230, 180, 'BACKBAR')
rect('H-BAR', 30100, -8100, 33100, -7500)
txt('H-TEXT', 31600, -7800, 220, 'BAR')
for x in (30500, 31100, 31700, 32300, 32900):
    circ('H-BAR', x, -8500, 200)
bar_seats = 5
rect('H-BAR', 24650, -5450, 25850, -4950)
txt('H-TEXT', 25250, -5200, 150, 'SERVICE')

# ---- ENTREE (h=2.46)
rect('H-FURN', 28900, -17750, 29600, -17350)
txt('H-TEXT', 29250, -17550, 120, 'HOST')
rect('H-FURN', 26480, -18900, 26830, -17500)
txt('H-TEXT', 27500, -18750, 160, 'GARDEROBE')
txt('H-TEXT', 28100, -18200, 260, 'ENTREE')

# ---- TOILETS (west of hall corridor)
pline('H-WALL-NEW', [(16786, -4725), (20519, -4725)])
rect('H-TOILET', 19950, -6950, 21250, -6050)   # WC 1
rect('H-TOILET', 20150, -7950, 21250, -7050)   # WC 2
rect('H-TOILET', 21700, -9850, 23500, -7700)   # MIVA
rect('H-TOILET', 21300, -7600, 22634, -4869)   # sas
rect('H-TOILET', 21350, -5400, 21800, -5000)   # basin
rect('H-TOILET', 21350, -5950, 21800, -5550)   # basin
circ('H-TOILET', 20350, -6500, 200)
circ('H-TOILET', 20550, -7500, 200)
circ('H-TOILET', 23050, -9350, 200)
txt('H-TEXT', 20800, -6500, 150, 'WC')
txt('H-TEXT', 20900, -7500, 150, 'WC')
txt('H-TEXT', 22500, -8550, 200, 'MIVA WC')
txt('H-TEXT', 21970, -6900, 130, 'SAS')
txt('H-TEXT', 18800, -5300, 150, 'SCHOONMAAK')
txt('H-TEXT', 23200, -5150, 130, 'HAL')

# ---- KITCHEN (north wing east, h=3.02/2.75)
pline('H-WALL-NEW', [(24000, 1300), (24000, -1500)])
pline('H-WALL-NEW', [(24000, -2400), (24000, -3560)])
rect('H-KITCHEN', 25000, 550, 29400, 1250)
txt('H-TEXT', 27200, 900, 180, 'KOOKLIJN + AFZUIGKAP')
rect('H-KITCHEN', 25000, -1300, 28500, -500)
txt('H-TEXT', 26750, -900, 180, 'PASS / WARMHOUD')
rect('H-KITCHEN', 26200, -3500, 29400, -2800)
txt('H-TEXT', 27800, -3150, 160, 'KOELWERKBANK')
rect('H-KITCHEN', 24100, -3500, 26000, -2800)
txt('H-TEXT', 25050, -3150, 160, 'SPOELEN')
rect('H-KITCHEN', 24100, -500, 24800, 1250)
txt('H-TEXT', 24450, 375, 120, 'KOEL')
txt('H-TEXT', 27200, -2050, 300, 'KEUKEN ~31 m2')
txt('H-TEXT', 29950, -3900, 120, 'levering?')

# ---- BACK OF HOUSE (north wing middle / west)
pline('H-WALL-NEW', [(18031, -1000), (19500, -1000)])
pline('H-WALL-NEW', [(20400, -1000), (22900, -1000)])
pline('H-WALL-NEW', [(23800, -1000), (24000, -1000)])
pline('H-WALL-NEW', [(21000, -1000), (21000, 1300)])
txt('H-TEXT', 19500, 150, 200, 'PERSONEEL')
txt('H-TEXT', 22500, 150, 200, 'KANTOOR')
txt('H-TEXT', 21300, -2400, 200, 'DROGE OPSLAG / GANG')
txt('H-TEXT', 16000, -300, 200, 'OPSLAG (h=1.90)')

# ---- zone labels
txt('H-TEXT', 28300, -15850, 250, 'RESTAURANT')
# ---- routes
pline('H-ROUTE', [(24000, -1950), (23350, -1950), (23350, -5300), (26500, -6500), (29900, -6900)])
txt('H-TEXT', 27300, -6750, 120, 'service')
pline('H-ROUTE', [(28600, -11300), (27000, -9600), (24750, -9300), (24750, -5600), (23200, -5600), (23200, -6400), (22700, -6400)])
txt('H-TEXT', 24400, -8400, 120, 'naar WC')

# ---- basement
txt('H-TEXT', 4800, -3300, 250, 'DRANKEN / FUSTEN')
txt('H-TEXT', 6950, -9800, 220, 'KOELCEL + DROGE VOORRAAD')

# ---- legend
lines = [
    ('HORECA CONCEPT - BRASSERIE', 350),
    ('PoC - concept, niet ter uitvoering', 220),
    (f'Gasten: ~{table_seats + bar_seats} plaatsen ({table_seats} tafel + {bar_seats} bar)', 220),
    ('WC: 2x + MIVA (via hal)', 220),
    ('Keuken ~31 m2 + personeel/kantoor/opslag', 220),
    ('Kelder (h<2.0 m): alleen opslag', 220),
    ('Hermes via AutoCAD LT 2024, 28-10-2026', 220),
]
y = -15000
for s, h in lines:
    txt('H-TEXT', 13800, y, h, s, center=False)
    y -= 480
L('(princ (strcat "\\nHORECA-OK seats=' + str(table_seats + bar_seats) + '"))')
L('(princ)')

open(sys.argv[1], 'w', newline='\r\n').write('\n'.join(out) + '\n')
print('seats', table_seats, bar_seats)
