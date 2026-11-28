#!/usr/bin/env python3
"""Radar 360 (radar21en) V0.4.41 -> adds a 3rd screen ("Home Assistant" placeholder).

Button long-press / auto-cycle order becomes:  Flight -> Weather -> Home Assistant -> Flight
Implementation (binary patch, no source):
  * IROM segment is extended by a small code cave (stays inside the last mapped 64 KB page).
  * UI init: right after the weather container is created, an extra full-screen LVGL container
    (360x360, opaque) with three labels is created on the same root screen, hidden by default.
    It sits above flight/weather and below the network/update overlays, toasts and mirror canvas.
  * The long-press toggle (0x4201a204) and the auto-cycle block (0x4201a4d9) are redirected to a
    3-state cycle. Showing the HA page just unhides that container on top of the weather view.
  * State (magic, ha_active, ha_obj) lives in 12 bytes at the end of RTC slow memory (0x50001FE0);
    if the magic is missing the code falls back to the stock 2-state toggle.
Option --no-attribution: blanks the on-screen map credit lines ("Stadia | (c) OSM",
  "(c) OpenStreetMap contributors / OpenMapTiles", ...) on the flight and weather views by pointing
  their literal-pool entries at the firmware's own empty string. Map status texts (MAP LOADING etc.) stay.
Radar-page options: --no-live, --card-on-press, --mil-heli-colors, --long-trails, --long-heading-line (see notes).
--ha-dashboard --ha-token-file=PATH [--ha-url=URL]: energy dashboard on the HA page (ha_dash.py / ha_layout.py)
  instead of the placeholder text; the long-lived token is embedded in the image (don't share such builds).
--cycle-short: adds 5 / 10 / 15 s to "Auto-switch screens" (settings sanitizer, 33 ms timer, web form).
--long-press-ms=N: button hold time for the page switch (stock 1800; 900 = half).
--wx-colors: weather radar shows snow (RainViewer snow mask) in lavender/violet and hail-strength cores
  (>= 55 dBZ) in magenta; rain keeps the Universal Blue colours.
Usage: python3 build_ha_page.py [options] in_app.bin out_app.bin
"""
import sys, struct, hashlib
sys.path.insert(0, __import__('os').path.dirname(__file__))
from xasm import assemble, encode, B4CONST

ARGS = [a for a in sys.argv[1:] if not a.startswith('--')]
OPTS = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--') and '=' in a)
FLAGS = {a for a in sys.argv[1:] if a.startswith('--') and '=' not in a}
KNOWN = {'--no-attribution', '--no-live', '--card-on-press', '--mil-heli-colors', '--long-trails', '--long-heading-line',
         '--ha-dashboard', '--cycle-short', '--wx-colors'}
assert FLAGS <= KNOWN, f'unknown option(s): {FLAGS - KNOWN}'
assert set(OPTS) <= {'ha-token-file', 'ha-url', 'long-press-ms'}, f'unknown option(s): {set(OPTS)}'
LONG_PRESS_MS = int(OPTS.get('long-press-ms', 1800))   # stock: long press after the button is held > 1799 ms
HA_DASH = '--ha-dashboard' in FLAGS            # energy dashboard on the HA page (needs --ha-token-file)
CYCLE_SHORT = '--cycle-short' in FLAGS          # auto-switch 5 / 10 / 15 s
WX_COLORS = '--wx-colors' in FLAGS              # weather radar: snow / hail-strength recolouring
HA_URL = OPTS.get('ha-url', 'http://192.168.178.61:8123/api/template')
NO_ATTRIBUTION = '--no-attribution' in FLAGS
NO_LIVE = '--no-live' in FLAGS              # hide the "Live / Cache / Offline" pill on the radar page
CARD_ON_PRESS = '--card-on-press' in FLAGS  # big selected-aircraft card only after first short press
MIL_HELI = '--mil-heli-colors' in FLAGS     # military (dbFlags&1) / helicopter markers in own colours
LONG_TRAILS = '--long-trails' in FLAGS      # flight-path trail behind aircraft: min point spacing 2 -> TRAIL_SPACING px
TRAIL_SPACING = 32                          # 8 stored points; stock 2 px. b4const values (8,10,12,16,32..) patch in place, others detour
LONG_HEADING = '--long-heading-line' in FLAGS   # speed/heading line in FRONT of aircraft x HEADING_SCALE (not used)
HEADING_SCALE = 5.0
SRC, DST = ARGS[0], ARGS[1]

# ---- radar-page features (V0.4.41 addresses) ----
FL_CFG = 0x3fca3a88                    # flight cfg/state: +236 selected slot, +251 light-theme flag
HELI_ARR = 0x3fca2d88 + 0xbb0          # per-slot helicopter flag (stock)
MILARR, CARD_EN = 0x50001F00, 0x50001F80   # RTC-slow scratch: per-slot military flag, card enabled
# marker colours: (dark theme, light theme)
COL_NORMAL = (0x65ffd6, 0x00afc1)      # stock
COL_MIL = (0x4f8fff, 0x1c4fd6)         # azure blue / strong blue
COL_HELI = (0xb39dff, 0x7e57c2)        # lavender / purple
EXPECT_SHA = '6e9ef775c418b348305d33c68446f81ed5e22993bd40592df17cef472cce8382'

# ---- firmware symbols (V0.4.41, recovered by disassembly) ----
F = dict(
    LV_OBJ_CREATE=0x4201c870, REMOVE_STYLE_ALL=0x42021f34, ADD_FLAG=0x4201c88c, REMOVE_FLAG=0x4201c91c,
    SET_SIZE=0x4201e45c, BG_COLOR=0x42022920, BG_OPA=0x42022940, RADIUS=0x42022ac4, CLIP_CORNER=0x42022ad8,
    TEXT_ALIGN=0x42022ab0, MAKE_LABEL=0x42010370, SET_VIEW=0x42019a78, SETTINGS_GET=0x42005674,
    SETTINGS_SET=0x42005680, BUSY=0x4200e160, MIRROR_DIRTY=0x42018d38, EVENT=0x42002a1c,
    WEATHER_CREATE=0x420168d4)
V = dict(VIEW=0x3fca4c67, FLIGHT=0x3fca4c74, WEATHER=0x3fca4c70, READY=0x3fca4c66, MODE=0x3fca4c60,
         LONGPRESS=0x3fca4c65, MIRROR=0x3fca4c62)
STATE, MAGIC = 0x50001FE0, 0x33504148            # 'HAP3'
FONT_TITLE, FONT_MAIN, FONT_SUB = 0x3c16e0e4, 0x3c1635d8, 0x3c1656d0   # 15 / 21 / 17 px, full ASCII
COL_BG, COL_TITLE, COL_MAIN, COL_SUB = 0x030a09, 0x75a69c, 0xf0fffb, 0x5fffd2

TEXTS = [('RADAR 360  /  HOME', 34, FONT_TITLE, COL_TITLE),
         ('Home Assistant', 158, FONT_MAIN, COL_MAIN),
         ('Coming soon', 188, FONT_SUB, COL_SUB)]
STR_BASE = 32                                    # strings live at a1+32.. in create_ha's 128-byte frame

# ---- load + verify input ----
d = bytearray(open(SRC, 'rb').read())
body = len(d) - 32
assert hashlib.sha256(d[:body]).hexdigest() == EXPECT_SHA, 'input is not stock radar21en V0.4.41'
nseg = d[1]; pos = 24; segs = []
for _ in range(nseg):
    a, l = struct.unpack('<II', d[pos:pos + 8]); segs.append([a, bytearray(d[pos + 8:pos + 8 + l])]); pos += 8 + l
irom = next(s for s in segs if s[0] == 0x42000020)
CAVE = irom[0] + len(irom[1])
assert CAVE == 0x4211C9B8 and CAVE % 4 == 0

def patch(va, new, old):
    o = va - irom[0]
    assert bytes(irom[1][o:o + len(old)]) == bytes(old), f'unexpected bytes at {va:x}'
    irom[1][o:o + len(new)] = new

# ---- strings packed as little-endian words (copied to stack at runtime; IROM isn't data-readable) ----
str_words, str_offs = [], []
for txt, *_ in TEXTS:
    b = txt.encode() + b'\0'
    b += b'\0' * (-len(b) % 4)
    str_offs.append(STR_BASE + 4 * len(str_words))
    str_words += list(struct.unpack(f'<{len(b)//4}I', b))
assert STR_BASE + 4 * len(str_words) <= 112

# ---- cave program ----
P = []
lit = lambda name, val: P.extend([('label', name), ('word', val)])
for k, v in F.items(): lit('F_' + k, v)
for k, v in V.items(): lit('V_' + k, v)
lit('L_STATE', STATE); lit('L_MAGIC', MAGIC); lit('C_BG', COL_BG); lit('C_RADIUS', 0x7fff)
for i, (txt, y, font, col) in enumerate(TEXTS):
    lit(f'T{i}_FONT', font); lit(f'T{i}_COL', col)
for i, w in enumerate(str_words): lit(f'S{i}', w)
if CARD_ON_PRESS or MIL_HELI:
    lit('L_CARD', CARD_EN); lit('L_MILARR', MILARR); lit('L_FLCFG', FL_CFG); lit('L_HELI', HELI_ARR)
    lit('K_1650', 0x1650)
    lit('R_SELA', 0x42016108); lit('R_SELB', 0x42016110); lit('R_NONSEL', 0x420160c3)
    lit('C_NORM_D', COL_NORMAL[0]); lit('C_NORM_L', COL_NORMAL[1])
    lit('C_MIL_D', COL_MIL[0]); lit('C_MIL_L', COL_MIL[1]); lit('C_HELI_D', COL_HELI[0]); lit('C_HELI_L', COL_HELI[1])
if CARD_ON_PRESS:
    lit('F_PRESS', 0x420136e8); lit('R_SEL', 0x42014cd6); lit('R_PREV', 0x42014b9b)
    lit('L_SELHEX', 0x3fca3d61); lit('F_FLUPDATE', 0x42013914)
TRAIL_DETOUR = LONG_TRAILS and TRAIL_SPACING not in B4CONST
if TRAIL_DETOUR:
    lit('R_SPC_CONT', 0x42011637); lit('R_SPC_SKIP', 0x42011666)
if LONG_HEADING:
    lit('K_TRAIL', struct.unpack('<I', struct.pack('<f', HEADING_SCALE))[0]); lit('K_1654', 0x1654)
    lit('R_TRAIL', 0x42015d2a)
if MIL_HELI:
    lit('F_COPYFIELD', 0x420032cc); lit('F_GETITEM', 0x4201be50); lit('R_COPY', 0x42015083)
    lit('W_DBF0', struct.unpack('<I', b'dbFl')[0]); lit('W_DBF1', struct.unpack('<I', b'ags\0')[0])
if WX_COLORS:
    lit('R_WXRET', 0x42008583)                   # radar tile resampler: loop branch after the pixel store
if HA_DASH:
    import ha_dash
    _tok = open(OPTS['ha-token-file'], 'rb').read().decode('ascii').strip()
    DASH = ha_dash.gen(_tok, HA_URL)
    P += DASH['lits']
P.append(('align', 4))

def call(fn):
    P.extend([('l32r', 'a8', 'F_' + fn), ('callx8', 'a8')])

# apply(v): stock set_view only when both containers exist (same guard as stock code)
P += [('label', 'apply'), ('entry', 'a1', 32),
      ('l32r', 'a8', 'V_FLIGHT'), ('l32i', 'a8', 'a8', 0), ('beqz', 'a8', 'apply_r'),
      ('l32r', 'a8', 'V_WEATHER'), ('l32i', 'a8', 'a8', 0), ('beqz', 'a8', 'apply_r'),
      ('mov', 'a10', 'a2')]
call('SET_VIEW')
P += [('label', 'apply_r'), ('retw',), ('align', 4)]

# poke(): mark mirror canvas dirty (stock code does this after every view change)
P += [('label', 'poke'), ('entry', 'a1', 32),
      ('l32r', 'a8', 'V_MIRROR'), ('l8ui', 'a8', 'a8', 0), ('beqz', 'a8', 'poke_r')]
call('MIRROR_DIRTY')
P += [('label', 'poke_r'), ('retw',), ('align', 4)]

# cycle_next() -> a2 = view to persist (0/1) or -1 (don't persist)
P += [('label', 'cycle_next'), ('entry', 'a1', 32)]
if CARD_ON_PRESS:   # leaving/entering any view hides the big card again until the next press
    P += [('l32r', 'a8', 'L_CARD'), ('movi', 'a9', 0), ('s32i', 'a9', 'a8', 0)]
P += [('l32r', 'a4', 'L_STATE'), ('l32r', 'a6', 'V_VIEW'),
      ('l32i', 'a8', 'a4', 0), ('l32r', 'a9', 'L_MAGIC'), ('bne', 'a8', 'a9', 'cn_legacy'),
      ('l32i', 'a5', 'a4', 4), ('bnez', 'a5', 'cn_from_ha'),
      ('l8ui', 'a7', 'a6', 0), ('bnez', 'a7', 'cn_to_ha'),
      # flight -> weather
      ('movi', 'a7', 1), ('s8i', 'a7', 'a6', 0), ('mov', 'a10', 'a7'), ('call8', 'apply'),
      ('movi', 'a2', 1), ('retw',),
      # weather -> HA (weather stays underneath)
      ('label', 'cn_to_ha'),
      ('movi', 'a8', 1), ('s32i', 'a8', 'a4', 4),
      ('l32i', 'a10', 'a4', 8), ('movi', 'a11', 1)]
call('REMOVE_FLAG')
if HA_DASH:   # weather view stays hidden underneath -> cheap mirror snapshots while the dashboard animates
    P += [('l32r', 'a8', 'V_WEATHER'), ('l32i', 'a10', 'a8', 0), ('beqz', 'a10', 'cn_th'), ('movi', 'a11', 1)]
    call('ADD_FLAG')
    P += [('label', 'cn_th')]
P += [('call8', 'poke'), ('movi', 'a2', -1), ('retw',),
      # HA -> flight
      ('label', 'cn_from_ha'),
      ('movi', 'a8', 0), ('s32i', 'a8', 'a4', 4),
      ('l32i', 'a10', 'a4', 8), ('movi', 'a11', 1)]
call('ADD_FLAG')
P += [('movi', 'a7', 0), ('s8i', 'a7', 'a6', 0), ('movi', 'a10', 0), ('call8', 'apply'),
      ('call8', 'poke')]
if CARD_ON_PRESS: P += [('call8', 'fl_reset')]          # radar page entered: nothing selected
P += [('movi', 'a2', 0), ('retw',),
      # no HA page -> stock 2-state behaviour
      ('label', 'cn_legacy'),
      ('l8ui', 'a7', 'a6', 0), ('movi', 'a8', 1), ('xor', 'a7', 'a7', 'a8'), ('s8i', 'a7', 'a6', 0),
      ('mov', 'a10', 'a7'), ('call8', 'apply')]
if CARD_ON_PRESS: P += [('bnez', 'a7', 'cn_l_ret'), ('call8', 'fl_reset'), ('label', 'cn_l_ret')]
P += [('mov', 'a2', 'a7'), ('retw',), ('align', 4)]

# new_toggle(): replacement for stock long-press handler 0x4201a204 (same guards, same frame layout)
P += [('label', 'new_toggle'), ('entry', 'a1', 672),
      ('l32r', 'a8', 'V_READY'), ('l8ui', 'a8', 'a8', 0), ('beqz', 'a8', 'nt_ret'),
      ('l32r', 'a8', 'V_MODE'), ('l8ui', 'a8', 'a8', 0), ('bnez', 'a8', 'nt_ret')]
call('BUSY')
P += [('bnez', 'a10', 'nt_ret'),
      ('l32r', 'a9', 'V_LONGPRESS'), ('memw',), ('l8ui', 'a8', 'a9', 0), ('beqz', 'a8', 'nt_ret'),
      ('movi', 'a8', 0), ('memw',), ('s8i', 'a8', 'a9', 0),
      ('call8', 'cycle_next'), ('mov', 'a7', 'a10'), ('bltz', 'a7', 'nt_np'),
      ('mov', 'a10', 'a1')]
call('SETTINGS_GET')
P += [('l32i', 'a8', 'a1', 132), ('beq', 'a8', 'a7', 'nt_np'),
      ('s32i', 'a7', 'a1', 132), ('mov', 'a10', 'a1')]
call('SETTINGS_SET')
P += [('label', 'nt_np'), ('call8', 'poke'), ('movi', 'a10', 35)]
call('EVENT')
P += [('label', 'nt_ret'), ('retw',), ('align', 4)]

# create_hook(scr): stock weather_create(scr), then create the HA page; returns weather obj
P += [('label', 'create_hook'), ('entry', 'a1', 32), ('mov', 'a10', 'a2')]
call('WEATHER_CREATE')
P += [('mov', 'a7', 'a10'), ('mov', 'a10', 'a2'), ('call8', 'create_ha')]
if CARD_ON_PRESS or MIL_HELI:   # RTC-slow scratch is random at power-on / stale after soft reset
    P += [('movi', 'a9', 0), ('l32r', 'a8', 'L_CARD'), ('s32i', 'a9', 'a8', 0), ('l32r', 'a8', 'L_MILARR')]
    P += [('s32i', 'a9', 'a8', 4 * k) for k in range(8)]
if HA_DASH:
    P += [('l32r', 'a8', 'L_STATE'), ('l32i', 'a9', 'a8', 0), ('l32r', 'a8', 'L_MAGIC'), ('bne', 'a8', 'a9', 'ck_nt'),
          ('call8', 'ha_start_task'), ('label', 'ck_nt')]
P += [('mov', 'a2', 'a7'), ('retw',), ('align', 4)]

# ---- radar-page hooks ----
if MIL_HELI:
    # squawk_hook(item, key, dest, maxlen): stock copy_string_field + rec[86] = dbFlags & 1 (military)
    P += [('label', 'squawk_hook'), ('entry', 'a1', 64),   # key at a1+16 must stay below a1+N-32
          ('mov', 'a10', 'a2'), ('mov', 'a11', 'a3'), ('mov', 'a12', 'a4'), ('mov', 'a13', 'a5')]
    call('COPYFIELD')
    P += [('l32r', 'a8', 'W_DBF0'), ('s32i', 'a8', 'a1', 16), ('l32r', 'a8', 'W_DBF1'), ('s32i', 'a8', 'a1', 20),
          ('mov', 'a10', 'a2'), ('addi', 'a11', 'a1', 16)]
    call('GETITEM')                                         # cJSON_GetObjectItem(item, "dbFlags")
    P += [('movi', 'a6', 0), ('beqz', 'a10', 'sq_store'),
          ('l32i', 'a9', 'a10', 12), ('extui', 'a9', 'a9', 3, 1), ('beqz', 'a9', 'sq_store'),   # cJSON_Number
          ('l32i', 'a9', 'a10', 20), ('extui', 'a6', 'a9', 0, 1),                            # valueint & 1
          ('label', 'sq_store'), ('s8i', 'a6', 'a4', 52),   # dest = rec+34 -> rec+86 (struct padding)
          ('retw',), ('align', 4)]
    # d_copy (inline detour for 'l8ui a9, a8, 85' @0x42015080): a8 = &aircraft[i], a3 = marker slot
    P += [('label', 'd_copy'),
          ('l8ui', 'a9', 'a8', 85),                         # displaced instruction (helicopter flag)
          ('l8ui', 'a8', 'a8', 86),                         # military flag
          ('l32r', 'a11', 'L_MILARR'), ('add', 'a11', 'a11', 'a3'), ('s8i', 'a8', 'a11', 0),
          ('l32r', 'a8', 'R_COPY'), ('jx', 'a8'), ('align', 4)]
if CARD_ON_PRESS:
    # press_hook(): first short press only reveals the card; later presses cycle (stock handler)
    P += [('label', 'press_hook'), ('entry', 'a1', 32),
          ('l32r', 'a4', 'L_CARD'), ('l32i', 'a5', 'a4', 0), ('bnez', 'a5', 'ph_orig'),
          ('movi', 'a5', 1), ('s32i', 'a5', 'a4', 0), ('movi', 'a2', 1), ('retw',),
          ('label', 'ph_orig')]
    call('PRESS')
    P += [('mov', 'a2', 'a10'), ('retw',), ('align', 4)]
    # d_sel (inline detour for 's32i a6, a8, 236' @0x42014cd3): publish -1 while the card is off
    P += [('label', 'd_sel'),
          ('l32r', 'a9', 'L_CARD'), ('l32i', 'a9', 'a9', 0), ('beqz', 'a9', 'ds_none'),
          ('s32i', 'a6', 'a8', 236), ('j', 'ds_ret'),
          ('label', 'ds_none'), ('movi', 'a9', -1), ('s32i', 'a9', 'a8', 236),
          ('label', 'ds_ret'), ('l32r', 'a9', 'R_SEL'), ('jx', 'a9'), ('align', 4)]
    # fl_reset(): on entering the radar page drop the manual selection (empty hex = stock 'none'),
    # publish no selected slot and re-run the radar update now (stock waits for new data)
    P += [('label', 'fl_reset'), ('entry', 'a1', 32),
          ('l32r', 'a8', 'L_SELHEX'), ('movi', 'a9', 0), ('s8i', 'a9', 'a8', 0),
          ('l32r', 'a8', 'L_FLCFG'), ('movi', 'a9', -1), ('s32i', 'a9', 'a8', 236),
          ('l32r', 'a8', 'V_FLIGHT'), ('l32i', 'a10', 'a8', 0), ('beqz', 'a10', 'fr_ret')]
    call('FLUPDATE')                                         # radar update(flight container)
    P += [('call8', 'poke'), ('label', 'fr_ret'), ('retw',), ('align', 4)]
    # d_prev (inline detour for 'l32i a7, a8, 236' @0x42014b98): the auto-select fallback reuses the
    # previous slot; map our -1 back to 0 (stock start value) instead of clamping to the last aircraft
    P += [('label', 'd_prev'),
          ('l32i', 'a7', 'a8', 236), ('bgez', 'a7', 'dp_ret'), ('movi', 'a7', 0),
          ('label', 'dp_ret'), ('l32r', 'a8', 'R_PREV'), ('jx', 'a8'), ('align', 4)]
if LONG_HEADING:
    # d_trail (inline detour for 'l32r a8, =0x1654' @0x42015d27, right after L = fminf(gs/35 + 6, 24)):
    # a10 = L -> L * HEADING_SCALE (speed line in front of the aircraft); FP regs caller-saved, a8/a9 dead
    P += [('label', 'd_trail'),
          ('wfr', 'f0', 'a10'), ('l32r', 'a8', 'K_TRAIL'), ('wfr', 'f1', 'a8'), ('mul.s', 'f0', 'f0', 'f1'),
          ('rfr', 'a10', 'f0'),
          ('l32r', 'a8', 'K_1654'),                          # displaced instruction
          ('l32r', 'a9', 'R_TRAIL'), ('jx', 'a9'), ('align', 4)]
if TRAIL_DETOUR:
    # d_space (inline detour for 'blti a8, 2, skip' @0x42011634 in trail_add): a8 = |dx|+|dy|, a9 dead
    P += [('label', 'd_space'),
          ('movi', 'a9', TRAIL_SPACING), ('blt', 'a8', 'a9', 'dsp_skip'),
          ('l32r', 'a9', 'R_SPC_CONT'), ('jx', 'a9'),            # far enough: store the point
          ('label', 'dsp_skip'), ('l32r', 'a9', 'R_SPC_SKIP'), ('jx', 'a9'), ('align', 4)]
if CARD_ON_PRESS or MIL_HELI:
    # d_color (inline detour replacing the marker colour block @0x420150b4..0x420150e3)
    #   a3 = marker slot, [a1+0x1650] = selected slot; only a7/a8/a9 are touched (dead here)
    P += [('label', 'd_color'),
          ('l32r', 'a9', 'K_1650'), ('add', 'a9', 'a9', 'a1'), ('l32i', 'a9', 'a9', 0),
          ('bne', 'a9', 'a3', 'dc_notsel')]
    if CARD_ON_PRESS:
        P += [('l32r', 'a9', 'L_CARD'), ('l32i', 'a9', 'a9', 0), ('beqz', 'a9', 'dc_notsel')]
    P += [('l32r', 'a9', 'L_FLCFG'), ('l8ui', 'a9', 'a9', 251), ('beqz', 'a9', 'dc_selb'),
          ('l32r', 'a9', 'R_SELA'), ('jx', 'a9'),                 # stock selected path (light theme)
          ('label', 'dc_selb'), ('l32r', 'a9', 'R_SELB'), ('jx', 'a9'),   # stock selected path (dark)
          ('label', 'dc_notsel'),
          ('l32r', 'a9', 'L_FLCFG'), ('l8ui', 'a9', 'a9', 251),
          ('l32r', 'a8', 'C_NORM_L'), ('bnez', 'a9', 'dc_1'), ('l32r', 'a8', 'C_NORM_D'), ('label', 'dc_1')]
    if MIL_HELI:
        P += [('l32r', 'a7', 'L_MILARR'), ('add', 'a7', 'a7', 'a3'), ('l8ui', 'a7', 'a7', 0), ('beqz', 'a7', 'dc_2'),
              ('l32r', 'a8', 'C_MIL_D'), ('beqz', 'a9', 'dc_done'), ('l32r', 'a8', 'C_MIL_L'), ('j', 'dc_done'),
              ('label', 'dc_2'),
              ('l32r', 'a7', 'L_HELI'), ('add', 'a7', 'a7', 'a3'), ('l8ui', 'a7', 'a7', 0), ('beqz', 'a7', 'dc_done'),
              ('l32r', 'a8', 'C_HELI_D'), ('beqz', 'a9', 'dc_done'), ('l32r', 'a8', 'C_HELI_L')]
    P += [('label', 'dc_done'), ('l32r', 'a9', 'R_NONSEL'), ('jx', 'a9'), ('align', 4)]

# create_ha(scr)
P += [('label', 'create_ha'), ('entry', 'a1', 128), ('mov', 'a10', 'a2')]
call('LV_OBJ_CREATE')
P += [('mov', 'a6', 'a10'), ('beqz', 'a6', 'ch_ret'), ('mov', 'a10', 'a6')]
call('REMOVE_STYLE_ALL')
P += [('mov', 'a10', 'a6'), ('movi', 'a11', 16)]; call('REMOVE_FLAG')                 # not scrollable
P += [('mov', 'a10', 'a6'), ('movi', 'a11', 360), ('movi', 'a12', 360)]; call('SET_SIZE')
P += [('mov', 'a10', 'a6'), ('l32r', 'a11', 'C_BG'), ('movi', 'a12', 0)]; call('BG_COLOR')
P += [('mov', 'a10', 'a6'), ('movi', 'a11', 255), ('movi', 'a12', 0)]; call('BG_OPA')
if not HA_DASH:   # (dashboard: plain opaque rect, no clip-corner layer -> cheaper snapshots; screen is round anyway)
    P += [('mov', 'a10', 'a6'), ('l32r', 'a11', 'C_RADIUS'), ('movi', 'a12', 0)]; call('RADIUS')
    P += [('mov', 'a10', 'a6'), ('movi', 'a11', 1), ('movi', 'a12', 0)]; call('CLIP_CORNER')
P += [('mov', 'a10', 'a6'), ('movi', 'a11', 1)]; call('ADD_FLAG')                     # hidden
if HA_DASH:
    P += [('call8', 'ha_init'), ('mov', 'a10', 'a6'), ('call8', 'ha_build_ui')]
else:
    for i in range(len(str_words)):
        P += [('l32r', 'a8', f'S{i}'), ('s32i', 'a8', 'a1', STR_BASE + 4 * i)]
    for i, (txt, y, font, col) in enumerate(TEXTS):
        P += [('l32r', 'a8', f'T{i}_FONT'), ('s32i', 'a8', 'a1', 0),                       # 7th arg on stack
              ('mov', 'a10', 'a6'), ('addi', 'a11', 'a1', str_offs[i]), ('movi', 'a12', 0),
              ('movi', 'a13', y), ('movi', 'a14', 360), ('l32r', 'a15', f'T{i}_COL')]
        call('MAKE_LABEL')
        P += [('movi', 'a11', 2), ('movi', 'a12', 0)]; call('TEXT_ALIGN')                 # centre
P += [('l32r', 'a5', 'L_STATE'), ('s32i', 'a6', 'a5', 8), ('movi', 'a8', 0), ('s32i', 'a8', 'a5', 4),
      ('l32r', 'a8', 'L_MAGIC'), ('s32i', 'a8', 'a5', 0),
      ('label', 'ch_ret'), ('retw',), ('align', 4)]
if WX_COLORS:
    # d_wx (inline detour @0x4200856d in the RainViewer tile resampler, network task 0x420078fc):
    # a10=R a11=G a14=B a13=A of the decoded Universal Blue pixel; a7 = dest (ARGB8888); a8/a9 dead.
    #  snow palette (B=255, R<G)  -> lavender..violet by intensity t = 255-G
    #  rain >= 55 dBZ (R=B=255)   -> magenta (G/4)
    P += [('label', 'd_wx'), ('movi', 'a8', 255), ('bne', 'a14', 'a8', 'wx_pack'),
          ('bgeu', 'a10', 'a11', 'wx_hail'),
          ('sub', 'a9', 'a8', 'a11'),                       # t
          ('srli', 'a10', 'a9', 1), ('movi', 'a8', 235), ('sub', 'a8', 'a8', 'a10'),      # R' = 235 - t/2
          ('srli', 'a14', 'a9', 2), ('movi', 'a11', 220), ('sub', 'a11', 'a11', 'a10'),
          ('sub', 'a11', 'a11', 'a14'),                     # G' = 220 - 3t/4
          ('movi', 'a10', 255), ('sub', 'a14', 'a10', 'a14'),                            # B' = 255 - t/4
          ('mov', 'a10', 'a8'), ('j', 'wx_pack'),
          ('label', 'wx_hail'), ('bne', 'a10', 'a8', 'wx_pack'), ('srli', 'a11', 'a11', 2),
          ('label', 'wx_pack'),                             # displaced stock packing + store
          ('slli', 'a8', 'a10', 16), ('or', 'a8', 'a8', 'a14'), ('slli', 'a10', 'a13', 24),
          ('or', 'a8', 'a8', 'a10'), ('slli', 'a10', 'a11', 8), ('or', 'a8', 'a8', 'a10'),
          ('s32i.n', 'a8', 'a7', 0), ('addi', 'a7', 'a7', 4),
          ('l32r', 'a9', 'R_WXRET'), ('jx', 'a9'), ('align', 4)]
if HA_DASH:
    P += DASH['code']
P.append(('align', 16))

cave, sym = assemble(P, CAVE)
assert CAVE + len(cave) <= 0x42120000, 'cave would cross into the DROM MMU page'
irom[1] += cave

# ---- trampolines in the now-dead stock toggle function (0x4201a204..0x4201a284) ----
TR = 0x4201a204
tprog = [('word', sym['new_toggle']), ('word', sym['cycle_next']), ('word', sym['create_hook']),
         ('label', 't_toggle'), ('l32r', 'a9', TR + 0), ('jx', 'a9'), ('nop.n',),
         ('label', 't_cycle'), ('l32r', 'a9', TR + 4), ('jx', 'a9'), ('nop.n',),
         ('label', 't_create'), ('l32r', 'a9', TR + 8), ('jx', 'a9'), ('nop.n',)]
# extra trampolines (literals first, l32r must point backwards); a9 is dead at every site
extra = []
if MIL_HELI: extra += [('t_squawk', 'squawk_hook'), ('t_copy', 'd_copy')]
if CARD_ON_PRESS: extra += [('t_press', 'press_hook'), ('t_sel', 'd_sel'), ('t_prev', 'd_prev')]
if CARD_ON_PRESS or MIL_HELI: extra += [('t_color', 'd_color')]
if LONG_HEADING: extra += [('t_trail', 'd_trail')]
if TRAIL_DETOUR: extra += [('t_space', 'd_space')]
if WX_COLORS: extra += [('t_wx', 'd_wx')]
LIT2 = TR + 0x24
tprog += [('word', sym[target]) for _, target in extra]
for k, (name, _) in enumerate(extra):
    tprog += [('label', name), ('l32r', 'a9', LIT2 + 4 * k), ('jx', 'a9'), ('nop.n',)]
tr, tsym = assemble(tprog, TR)
assert len(tr) <= 0x80, 'trampoline area overflow'
o = TR - irom[0]
old_fn = bytes(irom[1][o:o + 0x80])
assert old_fn[:3] == bytes.fromhex('364105')
irom[1][o:o + 0x80] = tr + b'\0' * (0x80 - len(tr))       # rest = ill (traps if ever reached)

# ---- call-site patches ----
patch(0x4201a4fe, encode(('call8', tsym['t_toggle']), 0x4201a4fe, {}), bytes.fromhex('65d0ff'))    # long-press
patch(0x4201a6b3, encode(('call8', tsym['t_create']), 0x4201a6b3, {}), bytes.fromhex('2522fc'))    # UI init
cyc = encode(('call8', tsym['t_cycle']), 0x4201a4d9, {}) + encode(('j', 0x4201a4fe), 0x4201a4dc, {})
cyc += encode(('nop',), 0, {}) * 9 + encode(('nop.n',), 0, {}) * 2
assert len(cyc) == 0x4201a4fe - 0x4201a4d9
patch(0x4201a4d9, cyc, bytes.fromhex('81329d'))                                                   # auto-cycle

# ---- radar-page patches ----
NOP = encode(('nop',), 0, {})
if NO_LIVE:
    patch(0x42012bf9, NOP, bytes.fromhex('e5d014'))      # mirror painter: pill draw_rect  (68,35)-(127,58)
    patch(0x42012c86, NOP, bytes.fromhex('25e713'))      # mirror painter: pill draw_label ("Live"/"Cache"/...)
    patch(0x420120d0, bytes.fromhex('0c0e'), bytes.fromhex('1c8e'))   # LVGL pill: h 24 -> 0
    patch(0x420120d4, bytes.fromhex('0c0d'), bytes.fromhex('3ccd'))   # LVGL pill: w 60 -> 0 (label clipped)
if MIL_HELI:
    patch(0x42003aa2, encode(('call8', tsym['t_squawk']), 0x42003aa2, {}), bytes.fromhex('a582ff'))  # parser
    patch(0x42015080, encode(('j', tsym['t_copy']), 0x42015080, {}), bytes.fromhex('920855'))        # per-slot copy
if CARD_ON_PRESS:
    patch(0x42014cd3, encode(('j', tsym['t_sel']), 0x42014cd3, {}), bytes.fromhex('62683b'))         # FL_CFG+236
    patch(0x42019d09, encode(('call8', tsym['t_press']), 0x42019d09, {}), bytes.fromhex('e59df9'))   # short press
    patch(0x42014b98, encode(('j', tsym['t_prev']), 0x42014b98, {}), bytes.fromhex('72283b'))        # fallback idx
if CARD_ON_PRESS or MIL_HELI:
    patch(0x420150b4, encode(('j', tsym['t_color']), 0x420150b4, {}), bytes.fromhex('8120b0'))       # marker colour
if LONG_HEADING:
    patch(0x42015d27, encode(('j', tsym['t_trail']), 0x42015d27, {}), bytes.fromhex('8125ae'))       # speed line
if LONG_TRAILS:
    # trail_add(t, x, y) @0x42011614: 'blti a8, 2, return' -> new point only after TRAIL_SPACING px (Manhattan)
    if TRAIL_DETOUR:
        patch(0x42011634, encode(('j', tsym['t_space']), 0x42011634, {}), bytes.fromhex('a6282e'))
    else:
        patch(0x42011634, encode(('blti', 'a8', TRAIL_SPACING, 0x42011666), 0x42011634, {}), bytes.fromhex('a6282e'))

# ---- optional: blank map attribution lines (literal-pool entries, each loaded by exactly one l32r) ----
EMPTY = 0x3c12d5ec            # "" — the firmware already uses this to clear the second credit line
ATTRIBUTION_LITERALS = {
    # flight view (labels flight_state+16 / +20, created in 0x42011ea0, text set in 0x42013914)
    0x42001300: 0x3c1220c4,   # "Powered by Geoapify"        (initial text, l32r @0x420125fa)
    0x4200130c: 0x3c1220d8,   # "(c) OpenStreetMap contributors / OpenMapTiles" (@0x42012618)
    0x42001414: 0x3c122160,   # "Stadia | (c) OSM"           (@0x42013c3f)
    0x42001418: 0x3c122174,   # "MapTiler | (c) OSM"         (@0x42013c45)
    0x4200140c: 0x3c122134,   # "OpenFreeMap | (c) OSM"      (@0x42013c4b)
    0x42001410: 0x3c12214c,   # "Geoapify | (c) OSM"         (@0x42013c4e)
    # weather view (labels weather_state+36 / +40, text set in 0x4201724c)
    0x420017f4: 0x3c122160,   # Stadia                       (@0x42017eba)
    0x420017f8: 0x3c122174,   # MapTiler                     (@0x42017ec0)
    0x420017ec: 0x3c122134,   # OpenFreeMap                  (@0x42017ec6)
    0x420017f0: 0x3c12214c,   # Geoapify                     (@0x42017ec9)
    0x42001834: 0x3c1220d8,   # OSM contributors line        (@0x42017ed5)
}
if NO_ATTRIBUTION:
    assert segs[0][1][EMPTY - segs[0][0]] == 0, 'empty-string anchor moved'
    for la, old in ATTRIBUTION_LITERALS.items():
        patch(la, struct.pack('<I', EMPTY), struct.pack('<I', old))

# ---- optional: weather radar snow / hail colours ----
if WX_COLORS:
    patch(0x4200856d, encode(('j', tsym['t_wx']), 0x4200856d, {}), bytes.fromhex('008a11'))   # pixel pack -> d_wx

# ---- optional: auto-switch 5 / 10 / 15 s ----
def patch_any(va, new, old):
    seg = next(sg for sg in segs if sg[0] <= va < sg[0] + len(sg[1]))
    o = va - seg[0]
    assert bytes(seg[1][o:o + len(old)]) == bytes(old), f'unexpected bytes at {va:x}'
    assert len(new) == len(old)
    seg[1][o:o + len(new)] = new
if LONG_PRESS_MS != 1800:   # button task 0x42002750: 'movi a9, 1799; bgeu a9, held, no_long'
    assert 700 <= LONG_PRESS_MS <= 3000      # must stay above the 600 ms short-press window
    patch(0x420027ce, encode(('movi', 'a9', LONG_PRESS_MS - 1), 0x420027ce, {}), bytes.fromhex('92a707'))
if WX_COLORS:   # RainViewer tile options {smooth}_{snow}: 1_0 -> 1_1 (snow in its own palette)
    U = b'/256/%d/%.6f/%.6f/2/1_0.png'
    at = bytes(segs[0][1]).find(U); assert at > 0 and bytes(segs[0][1]).find(U, at + 1) < 0
    patch_any(segs[0][0] + at + len(U) - 5, b'1', b'0')
if CYCLE_SHORT:
    # settings sanitizer: 'addi a11, a9, -30; moveqz a8, a10, a11' -> accept 1..31 s (30 included)
    patch(0x42005585, encode(('bltui', 'a9', 32, 0x420055ad), 0x42005585, {}) + NOP, bytes.fromhex('b2c9e2b08a83'))
    # web POST /api/config check (handler 0x4200f590, a5 = value, 0 handled before): same pattern
    patch(0x4200f67a, encode(('bltui', 'a5', 32, 0x4200f6b5), 0x4200f67a, {}) + NOP, bytes.fromhex('a2c5e2a08983'))
    # 33 ms timer interval check: 'movi.n a13, 30; beq a12, a13, ok' -> 'bltui a12, 32, ok' (a12 != 0 here)
    patch(0x4201a40d, encode(('bltui', 'a12', 32, 0x4201a431), 0x4201a40d, {}) + encode(('nop.n',), 0, {}),
          bytes.fromhex('1cedd71c1e'))
    # web form: same-length rewrite of the <select> options + help text (DROM)
    OLD_OPTS = ("<option value='0'>Off (manual switching)</option><option value='30'>Every 30 seconds</option>"
                "<option value='60'>Every 1 minute</option><option value='120'>Every 2 minutes</option>"
                "<option value='300'>Every 5 minutes</option></select><small id='cycleHelp' class='note'>Alternate "
                "Flight and Weather automatically. Button use pauses switching for at least 2 minutes. Long-press "
                "still switches immediately. Paused during setup or updates, or when Weather view is disabled. "
                "Choose Off to keep one view. Save all settings to apply.</small>").encode()
    help_txt = ('Cycles Flight, Weather and Home. Button use pauses it for 2+ min; long-press switches '
                'at once. Paused during setup/updates or with Weather off. Save all settings to apply.')
    NEW_OPTS = ("<option value='0'>Off (manual)</option><option value='5'>Every 5 s</option>"
                "<option value='10'>Every 10 s</option><option value='15'>Every 15 s</option>"
                "<option value='30'>Every 30 s</option><option value='60'>Every 1 min</option>"
                "<option value='120'>Every 2 min</option><option value='300'>Every 5 min</option></select>"
                "<small id='cycleHelp' class='note'>" + help_txt + "</small>").encode()
    assert len(NEW_OPTS) <= len(OLD_OPTS), (len(NEW_OPTS), len(OLD_OPTS))
    NEW_OPTS += b' ' * (len(OLD_OPTS) - len(NEW_OPTS))           # whitespace before </label>
    drom = segs[0]
    at = bytes(drom[1]).find(OLD_OPTS)
    assert at > 0 and bytes(drom[1]).find(OLD_OPTS, at + 1) < 0
    patch_any(drom[0] + at, NEW_OPTS, OLD_OPTS)

# ---- re-serialize image, fix checksum + SHA-256 ----
out = bytearray(d[:24])
for a, data in segs:
    assert len(data) % 4 == 0
    out += struct.pack('<II', a, len(data)) + data
import functools, operator
x = 0xEF
for a, data in segs:
    x ^= functools.reduce(operator.xor, data, 0)
out += b'\0' * (15 - len(out) % 16) + bytes([x])
out += hashlib.sha256(out).digest()
open(DST, 'wb').write(out)
if LONG_PRESS_MS != 1800: print('long press:', LONG_PRESS_MS, 'ms')
if HA_DASH: print('ha dashboard:', {k: v for k, v in DASH['meta'].items() if k != 'url'}, 'url', HA_URL)
print(' '.join(sorted(FLAGS)) + (' ' if FLAGS else '') + f'cave 0x{CAVE:x}..0x{CAVE+len(cave):x} ({len(cave)} bytes); image {len(d)} -> {len(out)} bytes')
for k in ['apply', 'poke', 'cycle_next', 'new_toggle', 'create_hook', 'create_ha',
          'squawk_hook', 'd_copy', 'press_hook', 'd_sel', 'fl_reset', 'd_prev', 'd_color', 'd_trail', 'd_space', 'd_wx',
          'ha_init', 'mk_rect', 'mk_line', 'mk_label', 'ha_build_ui', 'fmt_power', 'ha_status', 'ha_cable_vis',
          'ha_apply', 'ha_animate', 'ha_tick', 'parse5', 'ha_fetch', 'ha_task', 'ha_start_task']:
    if k in sym: print(f'  {k:12s} 0x{sym[k]:x}')
for k, v in tsym.items():
    print(f'  {k:12s} 0x{v:x}')
