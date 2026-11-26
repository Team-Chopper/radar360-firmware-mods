"""Home Assistant energy dashboard for the Radar 360 HA page (code generator for build_ha_page.py).

gen(token, url) -> dict(lits=[...], code=[...], blob=bytes, meta={...})
  lits : literal-pool items (must be placed before any code that uses them)
  code : cave functions  ha_init, ha_build_ui(container), ha_tick(timer), ha_task(arg), ...
External labels used by the code: 'poke', 'L_STATE', 'L_MAGIC'.

Runtime layout (RTC slow memory, random at power-on -> ha_init rebuilds it at every boot):
  BLOB 0x50000100  strings, request, line points, cable/dot tables (copied from IROM literals)
  UI   0x50001C00  LVGL object pointers + animation state
  DATA 0x50001D00  values from the HA task: seq, P, G, SOC, C, B, status, http code, user_data{buf,len,cap}
  RESP 0x50001D80  HTTP response buffer (128 B)
Threads: ha_task (own FreeRTOS task) only writes DATA/RESP; everything LVGL happens in ha_tick
(LVGL timer, 100 ms) which picks up new data via DATA.seq.
"""
import struct
from ha_layout import *
from ha_template import body as ha_body

BLOB, UI, DATA, RESP = 0x50000100, 0x50001C00, 0x50001D00, 0x50001D80
UI_CONT, UI_HALO, UI_CORE, UI_GLOW, UI_LINE, UI_LBL = 0, 4, 40, 76, 92, 108
UI_FILL, UI_LASTSEQ, UI_LASTST, UI_ANIM, UI_DIRTY = 148, 152, 156, 160, 224
D_SEQ, D_P, D_G, D_S, D_C, D_B, D_ST, D_CODE, D_UD, D_BLOCK = 0, 4, 8, 12, 16, 20, 24, 28, 32, 44
RESP_CAP = 128
DATAOFF = {'solar': D_P, 'batt': D_B, 'grid': D_G, 'home': D_C}
TICK_MS, POLL_US, HTTP_TIMEOUT = 100, 5_000_000, 4000
TASK_STACK, TASK_PRIO = 6144, 2

FN = dict(
    LV_OBJ_CREATE=0x4201c870, REMOVE_STYLE_ALL=0x42021f34, ADD_FLAG=0x4201c88c, REMOVE_FLAG=0x4201c91c,
    SET_POS=0x4201e3d8, SET_SIZE=0x4201e45c, BG_COLOR=0x42022920, BG_OPA=0x42022940, RADIUS=0x42022ac4,
    BORDER_WIDTH=0x4202299c, BORDER_COLOR=0x42022968, TEXT_ALIGN=0x42022ab0, MAKE_LABEL=0x42010370,
    LABEL_SET_TEXT=0x4203c170, LINE_CREATE=0x4203ce00, LINE_SET_POINTS=0x4203ce14, LINE_WIDTH=0x42022a0c,
    LINE_ROUNDED=0x42022a20, LINE_COLOR=0x42022a34, LINE_OPA=0x42022a54, TIMER_CREATE=0x4203052c,
    SNPRINTF=0x420ecf38, HTTP_INIT=0x420740e0, HTTP_SET_METHOD=0x42114570, HTTP_SET_HEADER=0x42073924,
    HTTP_SET_POST=0x42074c3c, HTTP_PERFORM=0x420747c0, HTTP_STATUS=0x421145b8, HTTP_CLEANUP=0x42073d80,
    HTTP_EVT=0x4200d580, TASK_CREATE=0x4038170c, TASK_DELAY=0x4037fd94, TIMER_US=0x40377d04)
DROM_STR = dict(AUTHZ=0x3c125e7c, CTYPE=0x3c12107c, JSON=0x3c121068)   # "Authorization", "Content-Type", "application/json"


class Blob:
    def __init__(self):
        self.b = bytearray()
    def add(self, data, align=4):
        while len(self.b) % align: self.b.append(0)
        a = BLOB + len(self.b); self.b += data; return a
    def s(self, txt):
        return self.add(txt.encode() + b'\0')
    def words(self, ws):
        return self.add(struct.pack(f'<{len(ws)}i', *ws))


def gen(token, url):
    assert token and all(33 <= ord(c) < 127 for c in token), 'bad token'
    bl = Blob()
    # --- tables (word aligned) ---
    cab = []
    dots = []                                        # (cable index, phase offset)
    for c, (name, s, e, col, dcol, n) in enumerate(CABLES):
        ln = max(abs(e[0] - s[0]), abs(e[1] - s[1]))
        cab += [s[0], s[1], e[0] - s[0], e[1] - s[1], 26214 // ln, DATAOFF[name], n, 1024 // n]
        dots += [(c, k * 1024 // n) for k in range(n)]
    A_CAB = bl.words(cab)
    A_DOT = bl.words([c | (o << 8) for c, o in dots])
    NDOTS = len(dots)
    A_PTS = []
    for pts, *_ in LINES:
        A_PTS.append(bl.words([v for p in pts for v in p]))
    A_CPTS = [bl.words([s[0], s[1], e[0], e[1]]) for _, s, e, *_ in CABLES]
    S = {}
    strings = dict(URL=url, BEARER='Bearer ' + token, BODY=ha_body(), TASK='ha_energy', EMPTY='', DASH='--',
                   FMT_W='%d W', FMT_KW='%d.%d kW', FMT_PCT='%d%%', FMT_ERR='Home Assistant error %d',
                   CONNECT='Connecting to Home Assistant', OFFLINE='Home Assistant offline',
                   TOKEN='HA token rejected (401)', BADDATA='Unexpected HA answer',
                   BATTERY='BATTERY', CHARGING='CHARGING', DISCHARGING='DISCHARGING',
                   GRID='GRID', IMPORT='IMPORT', EXPORT='EXPORT')
    for k, v in strings.items():
        S[k] = bl.s(v)
    LBL_TXT = {}
    for key, txt, *_ in LABELS:
        LBL_TXT[key] = next((S[k] for k, v in strings.items() if v == txt), None) or bl.s(txt)
    BODY_LEN = len(strings['BODY'])
    blob = bytes(bl.b) + b'\0' * (-len(bl.b) % 4)
    assert BLOB + len(blob) <= UI, f'blob too large ({len(blob)} B)'
    LIDX = {key: i for i, (key, *_) in enumerate(LABELS)}
    assert UI_LBL + 4 * len(LABELS) <= UI_FILL and UI_HALO + 4 * NDOTS <= UI_CORE and UI_CORE + 4 * NDOTS <= UI_GLOW
    assert UI_GLOW + 4 * len(CABLES) <= UI_LINE and UI_LINE + 4 * len(CABLES) <= UI_LBL

    # --- literal pool ---
    lits, litval = [], {}
    def L(val):
        val &= 0xFFFFFFFF
        if val not in litval:
            name = f'HK{len(litval)}'; litval[val] = name
            lits.extend([('label', name), ('word', val)])
        return litval[val]
    def Lsym(sym):                                      # literal holding a label address
        name = 'HKS_' + sym
        if name not in litval.values():
            litval[('sym', sym)] = name
            lits.extend([('label', name), ('word', sym)])
        return name
    for k, v in FN.items(): lits.extend([('label', 'HF_' + k), ('word', v)])
    nwords = len(blob) // 4
    for i in range(nwords):
        lits.extend([('label', f'HB{i}'), ('word', struct.unpack_from('<I', blob, 4 * i)[0])])

    code = []
    def call(fn):
        code.extend([('l32r', 'a8', 'HF_' + fn), ('callx8', 'a8')])
    def ret_align():
        code.extend([('retw',), ('align', 4)])

    # ha_init(): copy blob to RTC, zero UI/DATA/RESP
    code += [('label', 'ha_init'), ('entry', 'a1', 32), ('l32r', 'a9', L(BLOB))]
    for i in range(nwords):
        code += [('l32r', 'a8', f'HB{i}'), ('s32i.n', 'a8', 'a9', 4 * (i % 16))]
        if i % 16 == 15 and i != nwords - 1:
            code += [('addi', 'a9', 'a9', 64)]
    code += [('l32r', 'a9', L(UI)), ('movi', 'a8', 0), ('movi', 'a10', (RESP + RESP_CAP - UI) // 4),
             ('label', 'hi_z'), ('s32i.n', 'a8', 'a9', 0), ('addi', 'a9', 'a9', 4), ('addi', 'a10', 'a10', -1),
             ('bnez', 'a10', 'hi_z'),
             ('l32r', 'a9', L(UI)), ('movi', 'a8', -1), ('s32i', 'a8', 'a9', UI_LASTST)]
    ret_align()

    # mk_rect(x, y, w, h, colour, style=opa|radius<<8|border<<16|hidden<<24) [stack: border colour] -> obj
    code += [('label', 'mk_rect'), ('entry', 'a1', 64),
             ('l32r', 'a8', L(UI)), ('l32i', 'a10', 'a8', UI_CONT)]
    call('LV_OBJ_CREATE')
    code += [('s32i', 'a10', 'a1', 16)]
    call('REMOVE_STYLE_ALL')
    code += [('l32i', 'a10', 'a1', 16), ('mov', 'a11', 'a2'), ('mov', 'a12', 'a3')]; call('SET_POS')
    code += [('l32i', 'a10', 'a1', 16), ('mov', 'a11', 'a4'), ('mov', 'a12', 'a5')]; call('SET_SIZE')
    code += [('l32i', 'a2', 'a1', 16),
             ('mov', 'a10', 'a2'), ('mov', 'a11', 'a6'), ('movi', 'a12', 0)]; call('BG_COLOR')
    code += [('mov', 'a10', 'a2'), ('extui', 'a11', 'a7', 0, 8), ('movi', 'a12', 0)]; call('BG_OPA')
    code += [('mov', 'a10', 'a2'), ('extui', 'a11', 'a7', 8, 8), ('movi', 'a12', 0)]; call('RADIUS')
    code += [('extui', 'a3', 'a7', 16, 8), ('beqz', 'a3', 'mr_nb'),
             ('mov', 'a10', 'a2'), ('mov', 'a11', 'a3'), ('movi', 'a12', 0)]; call('BORDER_WIDTH')
    code += [('mov', 'a10', 'a2'), ('l32i', 'a11', 'a1', 64), ('movi', 'a12', 0)]; call('BORDER_COLOR')
    code += [('label', 'mr_nb'), ('extui', 'a3', 'a7', 24, 1), ('beqz', 'a3', 'mr_r'),
             ('mov', 'a10', 'a2'), ('movi', 'a11', 1)]; call('ADD_FLAG')
    code += [('label', 'mr_r')]
    ret_align()

    # mk_line(points, n, width, colour, opa, rounded) -> obj
    code += [('label', 'mk_line'), ('entry', 'a1', 64),
             ('l32r', 'a8', L(UI)), ('l32i', 'a10', 'a8', UI_CONT)]
    call('LINE_CREATE')
    code += [('s32i', 'a10', 'a1', 16)]
    call('REMOVE_STYLE_ALL')
    code += [('l32i', 'a10', 'a1', 16), ('mov', 'a11', 'a2'), ('mov', 'a12', 'a3')]; call('LINE_SET_POINTS')
    code += [('l32i', 'a2', 'a1', 16),
             ('mov', 'a10', 'a2'), ('mov', 'a11', 'a4'), ('movi', 'a12', 0)]; call('LINE_WIDTH')
    code += [('mov', 'a10', 'a2'), ('mov', 'a11', 'a5'), ('movi', 'a12', 0)]; call('LINE_COLOR')
    code += [('mov', 'a10', 'a2'), ('mov', 'a11', 'a6'), ('movi', 'a12', 0)]; call('LINE_OPA')
    code += [('beqz', 'a7', 'ml_r'), ('mov', 'a10', 'a2'), ('movi', 'a11', 1), ('movi', 'a12', 0)]; call('LINE_ROUNDED')
    code += [('label', 'ml_r')]
    ret_align()

    # mk_label(text, x, y, w, colour, font) -> obj (centred)
    code += [('label', 'mk_label'), ('entry', 'a1', 64), ('s32i', 'a7', 'a1', 0),
             ('l32r', 'a8', L(UI)), ('l32i', 'a10', 'a8', UI_CONT),
             ('mov', 'a11', 'a2'), ('mov', 'a12', 'a3'), ('mov', 'a13', 'a4'), ('mov', 'a14', 'a5'), ('mov', 'a15', 'a6')]
    call('MAKE_LABEL')
    code += [('s32i', 'a10', 'a1', 16), ('movi', 'a11', 2), ('movi', 'a12', 0)]
    call('TEXT_ALIGN')
    code += [('l32i', 'a2', 'a1', 16)]
    ret_align()

    # ha_build_ui(container): all objects in z-order; a7 = UI base for the pointer stores
    def rect(r, store=None, hidden=False):
        x, y, w, h, col, opa, rad, bw, bcol = r
        code.extend([('movi', 'a10', x), ('movi', 'a11', y), ('movi', 'a12', w), ('movi', 'a13', h),
                     ('l32r', 'a14', L(col)), ('l32r', 'a15', L(opa | (rad << 8) | (bw << 16) | (int(hidden) << 24)))])
        if bw: code.extend([('l32r', 'a8', L(bcol)), ('s32i', 'a8', 'a1', 0)])
        code.append(('call8', 'mk_rect'))
        if store is not None: code.append(('s32i', 'a10', 'a7', store))
    def line(pts_addr, n, w, col, opa, rnd, store=None):
        code.extend([('l32r', 'a10', L(pts_addr)), ('movi', 'a11', n), ('movi', 'a12', w), ('l32r', 'a13', L(col)),
                     ('movi', 'a14', opa), ('movi', 'a15', rnd), ('call8', 'mk_line')])
        if store is not None: code.append(('s32i', 'a10', 'a7', store))
    code += [('label', 'ha_build_ui'), ('entry', 'a1', 48), ('l32r', 'a7', L(UI)), ('s32i', 'a2', 'a7', UI_CONT)]
    for r in WINDOWS: rect(r)
    for addr, (pts, w, col, opa, rnd) in zip(A_PTS, LINES): line(addr, len(pts), w, col, opa, rnd)
    for c, (name, s, e, col, dcol, n) in enumerate(CABLES):
        line(A_CPTS[c], 2, GLOW_W, col, 0, 1, UI_GLOW + 4 * c)
        line(A_CPTS[c], 2, CORE_W, col, IDLE_OPA, 1, UI_LINE + 4 * c)
    for r in (HUB_GLOW, HUB_BOX, BATT_CAP, BATT_BODY): rect(r)
    rect((BATT_FILL_X, BATT_FILL_BOTTOM - 2, BATT_FILL_W, 2, C_BATT, 255, 3, 0, 0), UI_FILL)
    for j, (c, o) in enumerate(dots):
        col, dcol = CABLES[c][3], CABLES[c][4]
        s = CABLES[c][1]
        rect((s[0] - HALO // 2, s[1] - HALO // 2, HALO, HALO, col, HALO_OPA, 255, 0, 0), UI_HALO + 4 * j, True)
        rect((s[0] - CORE // 2, s[1] - CORE // 2, CORE, CORE, dcol, 255, 255, 0, 0), UI_CORE + 4 * j, True)
    for i, (key, txt, x, y, w, col, font) in enumerate(LABELS):
        code += [('l32r', 'a10', L(LBL_TXT[key])), ('movi', 'a11', x), ('movi', 'a12', y), ('movi', 'a13', w),
                 ('l32r', 'a14', L(col)), ('l32r', 'a15', L(font)), ('call8', 'mk_label'),
                 ('s32i', 'a10', 'a7', UI_LBL + 4 * i)]
    code += [('l32r', 'a10', Lsym('ha_tick')), ('movi', 'a11', TICK_MS), ('movi', 'a12', 0)]
    call('TIMER_CREATE')
    ret_align()

    # fmt_power(label, value): "|v| W" below 1 kW, else "x.y kW"
    code += [('label', 'fmt_power'), ('entry', 'a1', 64), ('abs', 'a3', 'a3'),
             ('movi', 'a8', 1000), ('bge', 'a3', 'a8', 'fp_kw'),
             ('mov', 'a10', 'a1'), ('movi', 'a11', 24), ('l32r', 'a12', L(S['FMT_W'])), ('mov', 'a13', 'a3')]
    call('SNPRINTF')
    code += [('j', 'fp_set'), ('label', 'fp_kw'),
             ('addi', 'a3', 'a3', 50), ('movi', 'a8', 100), ('quou', 'a3', 'a3', 'a8'), ('movi', 'a8', 10),
             ('quou', 'a13', 'a3', 'a8'), ('remu', 'a14', 'a3', 'a8'),
             ('mov', 'a10', 'a1'), ('movi', 'a11', 24), ('l32r', 'a12', L(S['FMT_KW']))]
    call('SNPRINTF')
    code += [('label', 'fp_set'), ('mov', 'a10', 'a2'), ('mov', 'a11', 'a1')]
    call('LABEL_SET_TEXT')
    ret_align()

    # ha_status(): status line from DATA.status / DATA.code
    code += [('label', 'ha_status'), ('entry', 'a1', 64),
             ('l32r', 'a3', L(DATA)), ('l32i', 'a4', 'a3', D_ST),
             ('l32r', 'a8', L(UI)), ('l32i', 'a2', 'a8', UI_LBL + 4 * LIDX['status']),
             ('l32r', 'a11', L(S['CONNECT'])), ('beqz', 'a4', 'hs_set'),
             ('l32r', 'a11', L(S['EMPTY'])), ('beqi', 'a4', 1, 'hs_set'),
             ('l32r', 'a11', L(S['OFFLINE'])), ('beqi', 'a4', 2, 'hs_set'),
             ('l32r', 'a11', L(S['BADDATA'])), ('beqi', 'a4', 4, 'hs_set'),
             ('l32i', 'a13', 'a3', D_CODE), ('l32r', 'a11', L(S['TOKEN'])), ('l32r', 'a8', L(401)),
             ('beq', 'a13', 'a8', 'hs_set'),
             ('mov', 'a10', 'a1'), ('movi', 'a11', 32), ('l32r', 'a12', L(S['FMT_ERR']))]
    call('SNPRINTF')
    code += [('mov', 'a11', 'a1'),
             ('label', 'hs_set'), ('mov', 'a10', 'a2')]
    call('LABEL_SET_TEXT')
    ret_align()

    # ha_cable_vis(c, active): cable line opacity + show/hide its dots
    code += [('label', 'ha_cable_vis'), ('entry', 'a1', 32), ('l32r', 'a4', L(UI)),
             ('addx4', 'a5', 'a2', 'a4'),
             ('l32i', 'a10', 'a5', UI_LINE), ('movi', 'a11', IDLE_OPA), ('beqz', 'a3', 'cv_1'), ('movi', 'a11', CORE_OPA),
             ('label', 'cv_1'), ('movi', 'a12', 0)]
    call('LINE_OPA')
    code += [('l32i', 'a10', 'a5', UI_GLOW), ('movi', 'a11', 0), ('beqz', 'a3', 'cv_2'), ('movi', 'a11', GLOW_OPA),
             ('label', 'cv_2'), ('movi', 'a12', 0)]
    call('LINE_OPA')
    code += [('l32r', 'a5', 'HF_ADD_FLAG'), ('beqz', 'a3', 'cv_3'), ('l32r', 'a5', 'HF_REMOVE_FLAG'), ('label', 'cv_3'),
             ('movi', 'a6', 0),
             ('label', 'cv_l'), ('l32r', 'a8', L(A_DOT)), ('addx4', 'a8', 'a6', 'a8'), ('l32i', 'a8', 'a8', 0),
             ('extui', 'a8', 'a8', 0, 8), ('bne', 'a8', 'a2', 'cv_n'),
             ('addx4', 'a7', 'a6', 'a4'),
             ('l32i', 'a10', 'a7', UI_HALO), ('movi', 'a11', 1), ('callx8', 'a5'),
             ('l32i', 'a10', 'a7', UI_CORE), ('movi', 'a11', 1), ('callx8', 'a5'),
             ('label', 'cv_n'), ('addi', 'a6', 'a6', 1), ('movi', 'a8', NDOTS), ('blt', 'a6', 'a8', 'cv_l')]
    ret_align()

    # ha_apply(): new values -> cable states, labels, battery gauge
    code += [('label', 'ha_apply'), ('entry', 'a1', 64), ('l32r', 'a2', L(UI)), ('l32r', 'a3', L(DATA)),
             ('movi', 'a4', 0),
             ('label', 'ap_c'), ('l32r', 'a8', L(A_CAB)), ('slli', 'a9', 'a4', 5), ('add', 'a5', 'a8', 'a9'),
             ('l32i', 'a9', 'a5', 20), ('add', 'a9', 'a9', 'a3'), ('l32i', 'a6', 'a9', 0),
             ('movi', 'a8', UI_ANIM), ('add', 'a8', 'a8', 'a2'), ('slli', 'a9', 'a4', 4), ('add', 'a7', 'a8', 'a9'),
             ('movi', 'a9', 0), ('bgez', 'a6', 'ap_pos'), ('movi', 'a9', 1), ('label', 'ap_pos'), ('s32i', 'a9', 'a7', 8),
             ('abs', 'a6', 'a6'), ('movi', 'a9', 20), ('blt', 'a6', 'a9', 'ap_idle'),
             ('srai', 'a8', 'a6', 2), ('movi', 'a9', 160), ('add', 'a8', 'a8', 'a9'),
             ('movi', 'a9', 1280), ('min', 'a8', 'a8', 'a9'),
             ('l32i', 'a9', 'a5', 16), ('mull', 'a8', 'a8', 'a9'), ('srai', 'a8', 'a8', 12),
             ('movi', 'a9', 1), ('max', 'a8', 'a8', 'a9'), ('s32i', 'a8', 'a7', 4),
             ('movi', 'a11', 1), ('j', 'ap_vis'),
             ('label', 'ap_idle'), ('movi', 'a8', 0), ('s32i', 'a8', 'a7', 4), ('movi', 'a11', 0),
             ('label', 'ap_vis'), ('mov', 'a10', 'a4'), ('call8', 'ha_cable_vis'),
             ('addi', 'a4', 'a4', 1), ('movi', 'a9', len(CABLES)), ('blt', 'a4', 'a9', 'ap_c')]
    for key, off in (('val_solar', D_P), ('val_batt', D_B), ('val_grid', D_G), ('val_home', D_C)):
        code += [('l32i', 'a10', 'a2', UI_LBL + 4 * LIDX[key]), ('l32i', 'a11', 'a3', off), ('call8', 'fmt_power')]
    code += [('mov', 'a10', 'a1'), ('movi', 'a11', 16), ('l32r', 'a12', L(S['FMT_PCT'])), ('l32i', 'a13', 'a3', D_S)]
    call('SNPRINTF')
    code += [('l32i', 'a10', 'a2', UI_LBL + 4 * LIDX['val_soc']), ('mov', 'a11', 'a1')]
    call('LABEL_SET_TEXT')
    for key, off, pos_s, neg_s, idle_s in (('cap_batt', D_B, 'DISCHARGING', 'CHARGING', 'BATTERY'),
                                           ('cap_grid', D_G, 'IMPORT', 'EXPORT', 'GRID')):
        code += [('l32i', 'a6', 'a3', off),
                 ('l32r', 'a11', L(S[pos_s])), ('movi', 'a8', 20), ('blt', 'a8', 'a6', f'ap_{key}'),
                 ('l32r', 'a11', L(S[neg_s])), ('movi', 'a8', -20), ('blt', 'a6', 'a8', f'ap_{key}'),
                 ('l32r', 'a11', L(S[idle_s])),
                 ('label', f'ap_{key}'), ('l32i', 'a10', 'a2', UI_LBL + 4 * LIDX[key])]
        call('LABEL_SET_TEXT')
    code += [('l32i', 'a6', 'a3', D_S), ('movi', 'a8', 0), ('max', 'a6', 'a6', 'a8'), ('movi', 'a8', 100), ('min', 'a6', 'a6', 'a8'),
             ('movi', 'a8', BATT_FILL_H), ('mull', 'a7', 'a6', 'a8'), ('movi', 'a8', 100), ('quou', 'a7', 'a7', 'a8'),
             ('movi', 'a8', 2), ('max', 'a7', 'a7', 'a8'),
             ('l32i', 'a10', 'a2', UI_FILL), ('movi', 'a11', BATT_FILL_X), ('movi', 'a12', BATT_FILL_BOTTOM),
             ('sub', 'a12', 'a12', 'a7')]
    call('SET_POS')
    code += [('l32i', 'a10', 'a2', UI_FILL), ('movi', 'a11', BATT_FILL_W), ('mov', 'a12', 'a7')]
    call('SET_SIZE')
    code += [('l32r', 'a11', L(C_CRIT)), ('movi', 'a8', 20), ('blt', 'a6', 'a8', 'ap_fc'),
             ('l32r', 'a11', L(C_LOW)), ('movi', 'a8', 50), ('blt', 'a6', 'a8', 'ap_fc'),
             ('l32r', 'a11', L(C_BATT)),
             ('label', 'ap_fc'), ('l32i', 'a10', 'a2', UI_FILL), ('movi', 'a12', 0)]
    call('BG_COLOR')
    ret_align()

    # ha_animate() -> 1 if any dot moved
    code += [('label', 'ha_animate'), ('entry', 'a1', 48),
             ('l32r', 'a2', L(UI + UI_ANIM)), ('movi', 'a3', 0), ('movi', 'a4', len(CABLES)),
             ('label', 'an_p'), ('l32i', 'a5', 'a2', 4), ('beqz', 'a5', 'an_pn'), ('movi', 'a3', 1),
             ('l32i', 'a6', 'a2', 0), ('add', 'a6', 'a6', 'a5'), ('extui', 'a6', 'a6', 0, 10), ('s32i', 'a6', 'a2', 0),
             ('label', 'an_pn'), ('addi', 'a2', 'a2', 16), ('addi', 'a4', 'a4', -1), ('bnez', 'a4', 'an_p'),
             ('beqz', 'a3', 'an_r0'),
             ('movi', 'a2', 0),
             ('label', 'an_d'), ('l32r', 'a8', L(A_DOT)), ('addx4', 'a8', 'a2', 'a8'), ('l32i', 'a9', 'a8', 0),
             ('extui', 'a4', 'a9', 0, 8), ('extui', 'a5', 'a9', 8, 16),
             ('l32r', 'a8', L(UI + UI_ANIM)), ('slli', 'a6', 'a4', 4), ('add', 'a6', 'a6', 'a8'),
             ('l32i', 'a7', 'a6', 4), ('beqz', 'a7', 'an_dn'),
             ('l32i', 'a7', 'a6', 0), ('add', 'a5', 'a5', 'a7'), ('extui', 'a5', 'a5', 0, 10),
             ('l32i', 'a7', 'a6', 8), ('beqz', 'a7', 'an_fw'), ('movi', 'a7', 1023), ('sub', 'a5', 'a7', 'a5'),
             ('label', 'an_fw'),
             ('l32r', 'a8', L(A_CAB)), ('slli', 'a6', 'a4', 5), ('add', 'a6', 'a6', 'a8'),
             ('l32i', 'a7', 'a6', 8), ('mull', 'a7', 'a7', 'a5'), ('srai', 'a7', 'a7', 10), ('l32i', 'a8', 'a6', 0),
             ('add', 'a4', 'a7', 'a8'),
             ('l32i', 'a7', 'a6', 12), ('mull', 'a7', 'a7', 'a5'), ('srai', 'a7', 'a7', 10), ('l32i', 'a8', 'a6', 4),
             ('add', 'a5', 'a7', 'a8'),
             ('l32r', 'a8', L(UI)), ('addx4', 'a6', 'a2', 'a8'),
             ('l32i', 'a10', 'a6', UI_HALO), ('addi', 'a11', 'a4', -(HALO // 2)), ('addi', 'a12', 'a5', -(HALO // 2))]
    call('SET_POS')
    code += [('l32r', 'a8', L(UI)), ('addx4', 'a6', 'a2', 'a8'),
             ('l32i', 'a10', 'a6', UI_CORE), ('addi', 'a11', 'a4', -(CORE // 2)), ('addi', 'a12', 'a5', -(CORE // 2))]
    call('SET_POS')
    code += [('label', 'an_dn'), ('addi', 'a2', 'a2', 1), ('movi', 'a8', NDOTS), ('blt', 'a2', 'a8', 'an_d'),
             ('movi', 'a2', 1), ('retw',),
             ('label', 'an_r0'), ('movi', 'a2', 0)]
    ret_align()

    # ha_tick(timer): LVGL timer, only does work while the HA page is shown
    code += [('label', 'ha_tick'), ('entry', 'a1', 32),
             ('l32r', 'a2', 'L_STATE'), ('l32i', 'a3', 'a2', 0), ('l32r', 'a4', 'L_MAGIC'), ('bne', 'a3', 'a4', 'ht_r'),
             ('l32i', 'a3', 'a2', 4), ('beqz', 'a3', 'ht_r'),
             ('l32r', 'a2', L(UI)), ('l32r', 'a3', L(DATA)),
             ('memw',), ('l32i', 'a4', 'a3', D_ST), ('l32i', 'a5', 'a3', D_CODE), ('slli', 'a6', 'a5', 4),
             ('or', 'a6', 'a6', 'a4'),
             ('l32i', 'a5', 'a2', UI_LASTST), ('beq', 'a5', 'a6', 'ht_ns'), ('s32i', 'a6', 'a2', UI_LASTST),
             ('call8', 'ha_status'), ('movi', 'a5', 1), ('s32i', 'a5', 'a2', UI_DIRTY),
             ('label', 'ht_ns'), ('memw',), ('l32i', 'a4', 'a3', D_SEQ), ('l32i', 'a5', 'a2', UI_LASTSEQ),
             ('beq', 'a4', 'a5', 'ht_nd'), ('s32i', 'a4', 'a2', UI_LASTSEQ),
             ('call8', 'ha_apply'), ('movi', 'a5', 1), ('s32i', 'a5', 'a2', UI_DIRTY),
             ('label', 'ht_nd'), ('call8', 'ha_animate'),
             ('l32i', 'a5', 'a2', UI_DIRTY), ('or', 'a10', 'a10', 'a5'), ('beqz', 'a10', 'ht_r'),
             ('movi', 'a5', 0), ('s32i', 'a5', 'a2', UI_DIRTY), ('call8', 'poke'),
             ('label', 'ht_r')]
    ret_align()

    # parse5(str, out) -> number of integers parsed (max 5)
    code += [('label', 'parse5'), ('entry', 'a1', 32), ('movi', 'a4', 0),
             ('label', 'pa_n'), ('l8ui', 'a5', 'a2', 0), ('beqz', 'a5', 'pa_r'), ('movi', 'a6', 45),
             ('beq', 'a5', 'a6', 'pa_num'), ('addi', 'a6', 'a5', -48), ('bltui', 'a6', 10, 'pa_num'),
             ('addi', 'a2', 'a2', 1), ('j', 'pa_n'),
             ('label', 'pa_num'), ('movi', 'a7', 0), ('movi', 'a6', 45), ('bne', 'a5', 'a6', 'pa_d0'),
             ('movi', 'a7', 1), ('addi', 'a2', 'a2', 1),
             ('label', 'pa_d0'), ('movi', 'a6', 0),
             ('label', 'pa_d'), ('l8ui', 'a5', 'a2', 0), ('addi', 'a5', 'a5', -48), ('bgeui', 'a5', 10, 'pa_e'),
             ('movi', 'a8', 10), ('mull', 'a6', 'a6', 'a8'), ('add', 'a6', 'a6', 'a5'), ('addi', 'a2', 'a2', 1),
             ('j', 'pa_d'),
             ('label', 'pa_e'), ('beqz', 'a7', 'pa_s'), ('neg', 'a6', 'a6'),
             ('label', 'pa_s'), ('addx4', 'a8', 'a4', 'a3'), ('s32i', 'a6', 'a8', 0),
             ('addi', 'a4', 'a4', 1), ('movi', 'a8', 5), ('blt', 'a4', 'a8', 'pa_n'),
             ('label', 'pa_r'), ('mov', 'a2', 'a4')]
    ret_align()

    # ha_fetch(): one POST /api/template, results -> DATA
    CFG = 32
    code += [('label', 'ha_fetch'), ('entry', 'a1', 256), ('l32r', 'a4', L(DATA)),
             ('addi', 'a2', 'a1', CFG), ('movi', 'a3', 0), ('movi', 'a5', 48),
             ('label', 'hf_z'), ('s32i.n', 'a3', 'a2', 0), ('addi', 'a2', 'a2', 4), ('addi', 'a5', 'a5', -1),
             ('bnez', 'a5', 'hf_z'),
             ('l32r', 'a3', L(S['URL'])), ('s32i', 'a3', 'a1', CFG + 0),
             ('movi', 'a3', 1), ('s32i', 'a3', 'a1', CFG + 72),
             ('l32r', 'a3', L(HTTP_TIMEOUT)), ('s32i', 'a3', 'a1', CFG + 76),
             ('l32r', 'a3', 'HF_HTTP_EVT'), ('s32i', 'a3', 'a1', CFG + 92),
             ('movi', 'a3', 1024), ('s32i', 'a3', 'a1', CFG + 100), ('s32i', 'a3', 'a1', CFG + 104),
             ('addi', 'a3', 'a4', D_UD), ('s32i', 'a3', 'a1', CFG + 108),
             ('l32r', 'a3', L(RESP)), ('s32i', 'a3', 'a4', D_UD), ('movi', 'a5', 0), ('s32i', 'a5', 'a4', D_UD + 4),
             ('s8i', 'a5', 'a3', 0), ('movi', 'a5', RESP_CAP), ('s32i', 'a5', 'a4', D_UD + 8),
             ('addi', 'a10', 'a1', CFG)]
    call('HTTP_INIT')
    code += [('mov', 'a2', 'a10'), ('beqz', 'a2', 'hf_net'),
             ('mov', 'a10', 'a2'), ('movi', 'a11', 1)]; call('HTTP_SET_METHOD')
    code += [('mov', 'a10', 'a2'), ('l32r', 'a11', L(DROM_STR['AUTHZ'])), ('l32r', 'a12', L(S['BEARER']))]; call('HTTP_SET_HEADER')
    code += [('mov', 'a10', 'a2'), ('l32r', 'a11', L(DROM_STR['CTYPE'])), ('l32r', 'a12', L(DROM_STR['JSON']))]; call('HTTP_SET_HEADER')
    code += [('mov', 'a10', 'a2'), ('l32r', 'a11', L(S['BODY'])), ('l32r', 'a12', L(BODY_LEN))]; call('HTTP_SET_POST')
    code += [('mov', 'a10', 'a2')]; call('HTTP_PERFORM')
    code += [('mov', 'a3', 'a10'), ('mov', 'a10', 'a2')]; call('HTTP_STATUS')
    code += [('mov', 'a5', 'a10'), ('mov', 'a10', 'a2')]; call('HTTP_CLEANUP')
    code += [('l32r', 'a4', L(DATA)), ('bnez', 'a3', 'hf_net'),
             ('movi', 'a6', 200), ('bne', 'a5', 'a6', 'hf_http'),
             ('l32r', 'a10', L(RESP)), ('addi', 'a11', 'a1', CFG), ('call8', 'parse5'),
             ('movi', 'a6', 5), ('bne', 'a10', 'a6', 'hf_bad')]
    for i, off in enumerate((D_P, D_G, D_S, D_C, D_B)):
        code += [('l32i', 'a6', 'a1', CFG + 4 * i), ('s32i', 'a6', 'a4', off)]
    code += [('movi', 'a6', 0), ('s32i', 'a6', 'a4', D_CODE), ('movi', 'a6', 1), ('s32i', 'a6', 'a4', D_ST),
             ('memw',), ('l32i', 'a6', 'a4', D_SEQ), ('addi', 'a6', 'a6', 1), ('s32i', 'a6', 'a4', D_SEQ), ('retw',),
             ('label', 'hf_bad'), ('movi', 'a6', 4), ('s32i', 'a6', 'a4', D_ST), ('retw',),
             ('label', 'hf_http'), ('s32i', 'a5', 'a4', D_CODE), ('movi', 'a6', 3), ('s32i', 'a6', 'a4', D_ST),
             # 401/403: token rejected or IP banned -> no more requests until reboot (avoids HA's ip_ban)
             ('l32r', 'a6', L(401)), ('beq', 'a5', 'a6', 'hf_blk'), ('l32r', 'a6', L(403)), ('bne', 'a5', 'a6', 'hf_r'),
             ('label', 'hf_blk'), ('movi', 'a6', 1), ('s32i', 'a6', 'a4', D_BLOCK),
             ('label', 'hf_r'), ('retw',),
             ('label', 'hf_net'), ('l32r', 'a4', L(DATA)), ('movi', 'a6', 2), ('s32i', 'a6', 'a4', D_ST)]
    ret_align()

    # ha_task(arg): poll every 5 s while the HA page is shown, idle otherwise (never returns)
    code += [('label', 'ha_task'), ('entry', 'a1', 32),
             ('label', 'tk_top'), ('l32r', 'a2', 'L_STATE'), ('l32i', 'a3', 'a2', 0), ('l32r', 'a4', 'L_MAGIC'),
             ('bne', 'a3', 'a4', 'tk_idle'), ('memw',), ('l32i', 'a3', 'a2', 4), ('beqz', 'a3', 'tk_idle'),
             ('l32r', 'a3', L(DATA)), ('l32i', 'a3', 'a3', D_BLOCK), ('bnez', 'a3', 'tk_idle'),
             ('call8', 'ha_fetch')]
    call('TIMER_US')
    code += [('mov', 'a5', 'a10'),
             ('label', 'tk_w'), ('movi', 'a10', 10)]
    call('TASK_DELAY')
    code += [('l32r', 'a2', 'L_STATE'), ('memw',), ('l32i', 'a3', 'a2', 4), ('beqz', 'a3', 'tk_top')]
    call('TIMER_US')
    code += [('sub', 'a10', 'a10', 'a5'), ('l32r', 'a8', L(POLL_US)), ('bltu', 'a10', 'a8', 'tk_w'),
             ('j', 'tk_top'),
             ('label', 'tk_idle'), ('movi', 'a10', 10)]
    call('TASK_DELAY')
    code += [('j', 'tk_top'), ('align', 4)]

    # ha_start_task(): xTaskCreatePinnedToCore(ha_task, "ha_energy", 6144, NULL, 2, NULL, tskNO_AFFINITY)
    code += [('label', 'ha_start_task'), ('entry', 'a1', 48),
             ('l32r', 'a8', L(0x7fffffff)), ('s32i', 'a8', 'a1', 0),
             ('l32r', 'a10', Lsym('ha_task')), ('l32r', 'a11', L(S['TASK'])), ('l32r', 'a12', L(TASK_STACK)),
             ('movi', 'a13', 0), ('movi', 'a14', TASK_PRIO), ('movi', 'a15', 0)]
    call('TASK_CREATE')
    ret_align()

    meta = dict(blob_len=len(blob), body_len=BODY_LEN, ndots=NDOTS, url=url)
    return dict(lits=lits, code=code, blob=blob, meta=meta)
