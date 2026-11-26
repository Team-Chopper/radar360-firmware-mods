#!/usr/bin/env python3
"""Tiny two-pass Xtensa (windowed ABI) assembler for ESP32-S3 binary patches.
Only 24-bit forms (plus retw.n / nop.n). Program = list of items:
  ('label', name) | ('align', n) | ('word', value_or_label) | ('bytes', b'...') | (mnemonic, *operands)
Operands: registers as 'aN', immediates as int, branch/call/literal targets as label names or ints."""
import struct

B4CONST = [-1, 1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 16, 32, 64, 128, 256]
B4CONSTU = [32768, 65536, 2, 3, 4, 5, 6, 7, 8, 10, 12, 16, 32, 64, 128, 256]

def _r(x):
    assert isinstance(x, str) and x[0] == 'a', x
    n = int(x[1:]); assert 0 <= n < 16; return n

def _b3(w):
    return bytes([w & 0xFF, (w >> 8) & 0xFF, (w >> 16) & 0xFF])

def _sig(v, bits, what):
    lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
    if not lo <= v <= hi:
        raise ValueError(f'{what} out of range: {v}')
    return v & ((1 << bits) - 1)

SIZES = {'retw.n': 2, 'nop.n': 2, 's32i.n': 2, 'l32i.n': 2, 'mov.n': 2}

def size_of(it):
    k = it[0]
    if k == 'label': return 0
    if k == 'word': return 4
    if k == 'bytes': return len(it[1])
    return SIZES.get(k, 3)

def encode(it, pc, sym):
    k, ops = it[0], it[1:]
    t = lambda x: sym[x] if isinstance(x, str) else x
    if k == 'word': return struct.pack('<I', t(ops[0]) & 0xFFFFFFFF)
    if k == 'bytes': return ops[0]
    if k == 'retw.n': return bytes([0x1D, 0xF0])
    if k == 'nop.n': return bytes([0x3D, 0xF0])
    if k in ('s32i.n', 'l32i.n'):
        at, as_, off = _r(ops[0]), _r(ops[1]), ops[2]
        assert off % 4 == 0 and 0 <= off <= 60, (k, off)
        w = (9 if k == 's32i.n' else 8) | (at << 4) | (as_ << 8) | ((off // 4) << 12)
        return bytes([w & 0xFF, w >> 8])
    if k == 'mov.n':
        at, as_ = _r(ops[0]), _r(ops[1])
        w = 0xD | (at << 4) | (as_ << 8)
        return bytes([w & 0xFF, w >> 8])
    if k == 'retw': return _b3(0x000090)
    if k == 'nop': return _b3(0x0020F0)
    if k == 'memw': return _b3(0x0020C0)
    if k == 'entry':
        s, fs = _r(ops[0]), ops[1]; assert fs % 8 == 0 and 0 <= fs // 8 < 4096
        return _b3(0x6 | (3 << 4) | (s << 8) | ((fs // 8) << 12))
    if k == 'callx8':
        return _b3((0xE << 4) | (_r(ops[0]) << 8))
    if k == 'jx':
        return _b3((0xA << 4) | (_r(ops[0]) << 8))
    if k in ('call0', 'call4', 'call8', 'call12'):
        n = {'call0': 0, 'call4': 1, 'call8': 2, 'call12': 3}[k]
        tg = t(ops[0]); assert tg % 4 == 0, 'call target must be 4-aligned'
        off = (tg - ((pc & ~3) + 4)) >> 2
        assert (pc & ~3) + 4 + (off << 2) == tg
        return _b3(5 | (n << 4) | (_sig(off, 18, 'call') << 6))
    if k == 'j':
        off = t(ops[0]) - (pc + 4)
        return _b3(6 | (_sig(off, 18, 'j') << 6))
    if k == 'l32r':
        at, lit = _r(ops[0]), t(ops[1])
        assert lit % 4 == 0
        d = lit - ((pc + 3) & ~3)
        assert d < 0 and d >= -0x40000, f'l32r literal unreachable from {pc:x}: {lit:x}'
        return _b3(1 | (at << 4) | (((d >> 2) & 0xFFFF) << 8))
    if k == 'movi':
        at, v = _r(ops[0]), t(ops[1])
        v12 = _sig(v, 12, 'movi')
        return _b3(2 | (at << 4) | ((v12 >> 8) << 8) | (0xA << 12) | ((v12 & 0xFF) << 16))
    LS = {'l8ui': (0, 1), 'l16ui': (1, 2), 'l32i': (2, 4), 's8i': (4, 1), 's16i': (5, 2), 's32i': (6, 4)}
    if k in LS:
        r, sc = LS[k]; at, as_, off = _r(ops[0]), _r(ops[1]), ops[2]
        assert off % sc == 0 and 0 <= off // sc < 256, (k, off)
        return _b3(2 | (at << 4) | (as_ << 8) | (r << 12) | ((off // sc) << 16))
    if k == 'addi':
        at, as_, v = _r(ops[0]), _r(ops[1]), ops[2]
        return _b3(2 | (at << 4) | (as_ << 8) | (0xC << 12) | (_sig(v, 8, 'addi') << 16))
    if k == 'mov':   # or ar, as, as
        ar, as_ = _r(ops[0]), _r(ops[1])
        return _b3((as_ << 4) | (as_ << 8) | (ar << 12) | (2 << 20))
    if k == 'wfr':     # wfr fr, as   (operands: 'fN', 'aN')
        fr, as_ = int(ops[0][1:]), _r(ops[1])
        return _b3((5 << 4) | (as_ << 8) | (fr << 12) | (0xA << 16) | (0xF << 20))
    if k == 'rfr':     # rfr ar, fs
        ar, fs = _r(ops[0]), int(ops[1][1:])
        return _b3((4 << 4) | (fs << 8) | (ar << 12) | (0xA << 16) | (0xF << 20))
    if k == 'mul.s':   # mul.s fr, fs, ft
        fr, fs, ft = (int(o[1:]) for o in ops)
        return _b3((ft << 4) | (fs << 8) | (fr << 12) | (0xA << 16) | (2 << 20))
    if k == 'extui':   # extui ar, at, shift, bits
        ar, at, sh, nb = _r(ops[0]), _r(ops[1]), ops[2], ops[3]
        assert 0 <= sh < 32 and 1 <= nb <= 16
        return _b3((at << 4) | ((sh & 0xF) << 8) | (ar << 12) | ((4 | (sh >> 4)) << 16) | ((nb - 1) << 20))
    RRR = {'and': 1, 'or': 2, 'xor': 3, 'add': 8, 'addx2': 9, 'addx4': 0xA, 'sub': 0xC}
    if k in RRR:
        ar, as_, at = _r(ops[0]), _r(ops[1]), _r(ops[2])
        return _b3((at << 4) | (as_ << 8) | (ar << 12) | (RRR[k] << 20))
    RRR2 = {'mull': (2, 8), 'quou': (2, 0xC), 'quos': (2, 0xD), 'remu': (2, 0xE), 'rems': (2, 0xF),
            'min': (3, 4), 'max': (3, 5), 'minu': (3, 6), 'maxu': (3, 7)}
    if k in RRR2:
        op1, op2 = RRR2[k]; ar, as_, at = _r(ops[0]), _r(ops[1]), _r(ops[2])
        return _b3((at << 4) | (as_ << 8) | (ar << 12) | (op1 << 16) | (op2 << 20))
    if k in ('neg', 'abs'):       # neg/abs ar, at
        ar, at = _r(ops[0]), _r(ops[1])
        return _b3((at << 4) | ((1 if k == 'abs' else 0) << 8) | (ar << 12) | (6 << 20))
    if k == 'srai':    # srai ar, at, sa
        ar, at, sa = _r(ops[0]), _r(ops[1]), ops[2]; assert 0 <= sa < 32
        return _b3((at << 4) | ((sa & 15) << 8) | (ar << 12) | (1 << 16) | ((2 | (sa >> 4)) << 20))
    if k == 'srli':    # srli ar, at, sa (0..15)
        ar, at, sa = _r(ops[0]), _r(ops[1]), ops[2]; assert 0 <= sa < 16
        return _b3((at << 4) | (sa << 8) | (ar << 12) | (1 << 16) | (4 << 20))
    if k == 'slli':    # slli ar, as, sa (1..31)
        ar, as_, sa = _r(ops[0]), _r(ops[1]), ops[2]; assert 1 <= sa < 32
        e = 32 - sa
        return _b3(((e & 15) << 4) | (as_ << 8) | (ar << 12) | (1 << 16) | ((e >> 4) << 20))
    if k == 'addmi':   # addmi at, as, imm (multiple of 256)
        at, as_, v = _r(ops[0]), _r(ops[1]), ops[2]; assert v % 256 == 0
        return _b3(2 | (at << 4) | (as_ << 8) | (0xD << 12) | (_sig(v // 256, 8, 'addmi') << 16))
    if k == 'l16si':
        at, as_, off = _r(ops[0]), _r(ops[1]), ops[2]; assert off % 2 == 0 and 0 <= off // 2 < 256
        return _b3(2 | (at << 4) | (as_ << 8) | (9 << 12) | ((off // 2) << 16))
    BZ = {'beqz': 0, 'bnez': 1, 'bltz': 2, 'bgez': 3}
    if k in BZ:
        s = _r(ops[0]); off = t(ops[1]) - (pc + 4)
        return _b3(6 | (1 << 4) | (BZ[k] << 6) | (s << 8) | (_sig(off, 12, k) << 12))
    BI = {'beqi': 0, 'bnei': 1, 'blti': 2, 'bgei': 3}
    if k in BI:
        s, c = _r(ops[0]), ops[1]; r = B4CONST.index(c); off = t(ops[2]) - (pc + 4)
        return _b3(6 | (2 << 4) | (BI[k] << 6) | (s << 8) | (r << 12) | (_sig(off, 8, k) << 16))
    BIU = {'bltui': 2, 'bgeui': 3}
    if k in BIU:
        s_, c = _r(ops[0]), ops[1]; r = B4CONSTU.index(c); off = t(ops[2]) - (pc + 4)
        return _b3(6 | (3 << 4) | (BIU[k] << 6) | (s_ << 8) | (r << 12) | (_sig(off, 8, k) << 16))
    BRR = {'beq': 1, 'blt': 2, 'bltu': 3, 'bany': 8, 'bne': 9, 'bge': 0xA, 'bgeu': 0xB}
    if k in BRR:
        s, tt = _r(ops[0]), _r(ops[1]); off = t(ops[2]) - (pc + 4)
        return _b3(7 | (tt << 4) | (s << 8) | (BRR[k] << 12) | (_sig(off, 8, k) << 16))
    raise ValueError(f'unknown mnemonic {k}')

_INV = {'beq': 'bne', 'bne': 'beq', 'blt': 'bge', 'bge': 'blt', 'bltu': 'bgeu', 'bgeu': 'bltu',
        'beqi': 'bnei', 'bnei': 'beqi', 'blti': 'bgei', 'bgei': 'blti', 'bltui': 'bgeui', 'bgeui': 'bltui',
        'beqz': 'bnez', 'bnez': 'beqz', 'bltz': 'bgez', 'bgez': 'bltz'}
_NARROW12 = {'beqz', 'bnez', 'bltz', 'bgez'}

def _relax(prog, base):
    """Rewrite out-of-range conditional branches as 'inverted-branch over j' (iterates until stable)."""
    n = 0
    while True:
        sym, pc, pcs = {}, base, []
        for it in prog:
            pcs.append(pc)
            if it[0] == 'label': sym[it[1]] = pc
            elif it[0] == 'align': pc = (pc + it[1] - 1) // it[1] * it[1]
            else: pc += size_of(it)
        out, changed = [], False
        for it, pc in zip(prog, pcs):
            k = it[0]
            if k in _INV and isinstance(it[-1], str) and it[-1] in sym:
                off = sym[it[-1]] - (pc + 4)
                lim = 2048 if k in _NARROW12 else 128
                if not -lim <= off < lim:
                    n += 1; skip = f'__rx{n}'
                    out += [(_INV[k],) + tuple(it[1:-1]) + (skip,), ('j', it[-1]), ('label', skip)]
                    changed = True
                    continue
            out.append(it)
        prog = out
        if not changed:
            return prog

def assemble(prog, base, extern=None):
    sym = dict(extern or {})
    prog = _relax(list(prog), base)
    pc = base
    for it in prog:            # pass 1: layout
        if it[0] == 'label':
            assert it[1] not in sym, it[1]; sym[it[1]] = pc
        elif it[0] == 'align':
            pc = (pc + it[1] - 1) // it[1] * it[1]
        else:
            pc += size_of(it)
    out = bytearray(); pc = base
    for it in prog:            # pass 2: encode
        if it[0] == 'label': continue
        if it[0] == 'align':
            while pc % it[1]:
                out.append(0); pc += 1
            continue
        b = encode(it, pc, sym)
        assert len(b) == size_of(it), it
        out += b; pc += len(b)
    return bytes(out), sym
