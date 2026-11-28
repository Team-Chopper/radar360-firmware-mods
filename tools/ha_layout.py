"""Home Assistant energy dashboard layout (360x360 round screen, container coordinates).
Shared by the firmware builder (ha_dash.py) and the PNG preview (ha_mock.py)."""

BG = 0x030a09
C_HOUSE, C_ROOF, C_CAP, C_HOMEVAL = 0x2a6d64, 0x3f9e91, 0x75a69c, 0xf0fffb
C_SOLAR, C_BATT, C_GRID, C_HOME = 0xffc940, 0x7dff9b, 0x4f8fff, 0x65ffd6
C_LOW, C_CRIT = 0xffc940, 0xff5a5a          # battery fill colour below 50 % / 20 %
FONT11, FONT15, FONT17, FONT21 = 0x3c16bc44, 0x3c16e0e4, 0x3c1656d0, 0x3c1635d8

HUB = (180, 176)

# cables: name, start (component side), end (hub side), colour, dot colour, dots
# dots run start -> end for a positive value (solar, battery discharge, grid import, consumption), reversed if negative
CABLES = [
    ('solar', (180, 78), (180, 165), C_SOLAR, 0xfff1c4, 2),     # from the ridge down to the inverter
    ('batt',  (78, 176),  (169, 176), C_BATT,  0xe2ffe9, 3),
    ('grid',  (300, 176), (191, 176), C_GRID,  0xdfe9ff, 3),
    ('home',  (180, 187), (180, 218), C_HOME,  0xe0fff8, 1),   # hub -> home (consumption)
]
GLOW_W, GLOW_OPA, CORE_W, CORE_OPA, IDLE_OPA = 11, 55, 3, 235, 70
HALO, CORE = 12, 6                  # dot halo / core diameter
HALO_OPA = 95

# gable roof (Satteldach) with PV on the left slope
APEX, EAVE_L, EAVE_R = (180, 64), (96, 124), (264, 124)
PV_FROM, PV_TO, PV_N, PV_GAP, PV_OFF = 0.17, 0.87, 3, 4.0, 7.0   # slope fraction range, panels, gap px, offset px

def _pv(eave):
    """PV panels along the slope eave -> apex, offset outward; returns list of point pairs (ints)."""
    import math
    ex, ey = eave; ax, ay = APEX
    L = math.hypot(ax - ex, ay - ey); ux, uy = (ax - ex) / L, (ay - ey) / L
    nx, ny = (uy, -ux) if ex < ax else (-uy, ux)          # outward (up/away from the house)
    span = (PV_TO - PV_FROM) * L; plen = (span - PV_GAP * (PV_N - 1)) / PV_N
    out = []
    for k in range(PV_N):
        a = PV_FROM * L + k * (plen + PV_GAP); b = a + plen
        out.append([(round(ex + ux * a + nx * PV_OFF), round(ey + uy * a + ny * PV_OFF)),
                    (round(ex + ux * b + nx * PV_OFF), round(ey + uy * b + ny * PV_OFF))])
    return out

PANELS = _pv(EAVE_L)                                     # PV on the left slope only
# static lines: (points, width, colour, opa, rounded)
LINES = []
for pts in PANELS:
    LINES.append((pts, 15, C_SOLAR, 45, 0))                # glow
for pts in PANELS:
    LINES.append((pts, 8, C_SOLAR, 255, 0))                # panel
LINES += [
    ([(106, 117), (106, 262)], 3, C_HOUSE, 255, 1),                 # walls (up to the roof line)
    ([(254, 117), (254, 262)], 3, C_HOUSE, 255, 1),
    ([(108, 124), (252, 124)], 2, C_HOUSE, 150, 0),                 # attic floor
    ([(40, 262), (320, 262)], 2, C_HOUSE, 170, 1),                  # ground
    ([EAVE_L, APEX, EAVE_R], 5, C_ROOF, 255, 1),                    # gable roof
    # grid pylon
    ([(294, 206), (301, 140), (307, 140), (314, 206)], 2, C_GRID, 255, 1),
    ([(286, 152), (322, 152)], 2, C_GRID, 255, 1),
    ([(289, 168), (319, 168)], 2, C_GRID, 255, 1),
    ([(295, 200), (311, 183)], 2, C_GRID, 200, 1),
    ([(313, 200), (297, 183)], 2, C_GRID, 200, 1),
    ([(139, 132), (139, 158)], 2, C_HOUSE, 255, 0),                  # window mullions
    ([(221, 132), (221, 158)], 2, C_HOUSE, 255, 0),
    ([(288, 152), (288, 158)], 2, C_GRID, 255, 1),
    ([(320, 152), (320, 158)], 2, C_GRID, 255, 1),
]

# rects: (x, y, w, h, colour, opa, radius, border_w, border_colour)
HUB_GLOW = (HUB[0] - 15, HUB[1] - 15, 30, 30, C_HOME, 40, 9, 0, 0)
HUB_BOX = (HUB[0] - 10, HUB[1] - 10, 20, 20, 0x0d2a26, 255, 5, 2, 0xbff7ec)
WINDOWS = [(122, 132, 34, 26, C_SOLAR, 30, 2, 2, C_HOUSE), (204, 132, 34, 26, C_SOLAR, 30, 2, 2, C_HOUSE),
           (228, 228, 20, 34, 0x0d2a26, 255, 3, 2, C_HOUSE)]          # two lit windows + door
BATT_CAP = (51, 144, 14, 6, C_BATT, 255, 2, 0, 0)
BATT_BODY = (42, 150, 32, 50, 0x000000, 0, 6, 3, C_BATT)
BATT_FILL_X, BATT_FILL_W, BATT_FILL_BOTTOM, BATT_FILL_H = 47, 22, 195, 40

# labels: (key, initial text, x, y, w, colour, font)   (centred)
LABELS = [
    ('cap_solar', 'SOLAR', 130, 20, 100, C_CAP, FONT11),
    ('val_solar', '--', 110, 34, 140, C_SOLAR, FONT21),
    ('cap_batt', 'BATTERY', 8, 122, 100, C_CAP, FONT11),
    ('val_soc', '--', 8, 204, 100, C_BATT, FONT21),
    ('val_batt', '', 8, 228, 100, C_BATT, FONT15),
    ('cap_grid', 'GRID', 254, 122, 100, C_CAP, FONT11),
    ('val_grid', '--', 254, 210, 100, C_GRID, FONT21),
    ('cap_home', 'HOME', 130, 221, 100, C_CAP, FONT11),
    ('val_home', '--', 110, 233, 140, C_HOMEVAL, FONT21),
    ('status', 'Connecting to Home Assistant', 60, 276, 240, C_CAP, FONT11),
]
