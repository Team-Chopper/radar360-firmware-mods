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
    ('solar', (180, 108), (180, 165), C_SOLAR, 0xfff1c4, 2),
    ('batt',  (78, 176),  (169, 176), C_BATT,  0xe2ffe9, 3),
    ('grid',  (300, 176), (191, 176), C_GRID,  0xdfe9ff, 3),
    ('home',  (180, 187), (180, 218), C_HOME,  0xe0fff8, 1),   # hub -> home (consumption)
]
GLOW_W, GLOW_OPA, CORE_W, CORE_OPA, IDLE_OPA = 11, 55, 3, 235, 70
HALO, CORE = 12, 6                  # dot halo / core diameter
HALO_OPA = 95

def _panel(x):
    return [(x, 96), (x + 24, 78)]

# static lines: (points, width, colour, opa, rounded)
LINES = []
# solar panels on the flat roof: glow, panel, strut
for x in (117, 151, 185, 219):
    LINES.append(([(x + 17, 84), (x + 17, 102)], 2, C_HOUSE, 255, 0))
for x in (117, 151, 185, 219):
    LINES.append((_panel(x), 15, C_SOLAR, 45, 0))
for x in (117, 151, 185, 219):
    LINES.append((_panel(x), 8, C_SOLAR, 255, 0))
LINES += [
    ([(106, 104), (106, 262)], 3, C_HOUSE, 255, 1),                 # walls
    ([(254, 104), (254, 262)], 3, C_HOUSE, 255, 1),
    ([(40, 262), (320, 262)], 2, C_HOUSE, 170, 1),                  # ground
    ([(90, 104), (270, 104)], 5, C_ROOF, 255, 1),                   # flat roof
    # grid pylon
    ([(294, 206), (301, 140), (307, 140), (314, 206)], 2, C_GRID, 255, 1),
    ([(286, 152), (322, 152)], 2, C_GRID, 255, 1),
    ([(289, 168), (319, 168)], 2, C_GRID, 255, 1),
    ([(295, 200), (311, 183)], 2, C_GRID, 200, 1),
    ([(313, 200), (297, 183)], 2, C_GRID, 200, 1),
    ([(139, 122), (139, 148)], 2, C_HOUSE, 255, 0),                  # window mullions
    ([(221, 122), (221, 148)], 2, C_HOUSE, 255, 0),
    ([(288, 152), (288, 158)], 2, C_GRID, 255, 1),
    ([(320, 152), (320, 158)], 2, C_GRID, 255, 1),
]

# rects: (x, y, w, h, colour, opa, radius, border_w, border_colour)
HUB_GLOW = (HUB[0] - 15, HUB[1] - 15, 30, 30, C_HOME, 40, 9, 0, 0)
HUB_BOX = (HUB[0] - 10, HUB[1] - 10, 20, 20, 0x0d2a26, 255, 5, 2, 0xbff7ec)
WINDOWS = [(122, 122, 34, 26, C_SOLAR, 30, 2, 2, C_HOUSE), (204, 122, 34, 26, C_SOLAR, 30, 2, 2, C_HOUSE),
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
