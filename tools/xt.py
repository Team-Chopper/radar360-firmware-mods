#!/usr/bin/env python3
"""Minimal Xtensa LX7 (ESP32-S3) disassembler + image helpers for binary patching.
Covers core ISA, windowed, density, MUL/DIV, loops, booleans-ish, FP loads. Unknown -> '.byte'."""
import struct, sys, re

B4CONST = [-1, 1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 16, 32, 64, 128, 256]
B4CONSTU = [32768, 65536, 2, 3, 4, 5, 6, 7, 8, 10, 12, 16, 32, 64, 128, 256]
SR = {3: 'sar', 0: 'lbeg', 1: 'lend', 2: 'lcount', 4: 'br', 5: 'litbase', 72: 'windowbase', 73: 'windowstart',
      230: 'ps', 231: 'vecbase', 232: 'exccause', 234: 'ccount', 235: 'prid', 238: 'excvaddr', 226: 'interrupt',
      228: 'intenable', 16: 'acclo', 17: 'acchi', 32: 'm0', 33: 'm1', 34: 'm2', 35: 'm3', 97: 'atomctl', 99: 'memctl', 12: 'scompare1'}

def sx(v, bits):
    return v - (1 << bits) if v & (1 << (bits - 1)) else v

class Image:
    def __init__(self, path):
        self.d = open(path, 'rb').read()
        d = self.d
        assert d[0] == 0xE9
        n = d[1]; pos = 24; self.segs = []
        for _ in range(n):
            a, l = struct.unpack('<II', d[pos:pos + 8])
            self.segs.append((a, l, pos + 8))
            pos += 8 + l

    def off(self, va):
        for a, l, fo in self.segs:
            if a <= va < a + l:
                return fo + (va - a)
        return None

    def va(self, fo):
        for a, l, f in self.segs:
            if f <= fo < f + l:
                return a + (fo - f)
        return None

    def read(self, va, n):
        o = self.off(va)
        return None if o is None else self.d[o:o + n]

    def u32(self, va):
        b = self.read(va, 4)
        return None if b is None or len(b) < 4 else struct.unpack('<I', b)[0]

    def cstr(self, va, maxlen=200):
        b = self.read(va, maxlen)
        if b is None:
            return None
        s = b.split(b'\0', 1)[0]
        try:
            t = s.decode('ascii')
            if all(32 <= ord(c) < 127 or c in '\n\t\r' for c in t) and len(t) >= 1:
                return t
        except UnicodeDecodeError:
            pass
        return None

    def code_segs(self):
        return [(a, l, f) for a, l, f in self.segs if 0x40370000 <= a < 0x403E0000 or 0x42000000 <= a < 0x44000000]


def decode(b, pc):
    """Return (length, mnemonic, operands, info) where info has 'target','lit','call','ret','branch','jump'."""
    if len(b) < 2:
        return 1, '.byte', '', {}
    op0 = b[0] & 0xF
    info = {}
    if 8 <= op0 <= 0xD:
        w = b[0] | b[1] << 8
        t = (w >> 4) & 0xF; s = (w >> 8) & 0xF; r = (w >> 12) & 0xF
        if op0 == 8: return 2, 'l32i.n', f'a{t}, a{s}, {r*4}', {'ld': (t, s, r * 4)}
        if op0 == 9: return 2, 's32i.n', f'a{t}, a{s}, {r*4}', {'st': (t, s, r * 4)}
        if op0 == 0xA: return 2, 'add.n', f'a{r}, a{s}, a{t}', {}
        if op0 == 0xB: return 2, 'addi.n', f'a{r}, a{s}, {t if t else -1}', {}
        if op0 == 0xC:
            if not (t & 8):
                imm = ((t & 7) << 4) | r
                if imm >= 96: imm -= 128
                return 2, 'movi.n', f'a{s}, {imm}', {'movi': (s, imm)}
            imm = ((t & 3) << 4) | r
            tgt = pc + 4 + imm
            return 2, ('bnez.n' if t & 4 else 'beqz.n'), f'a{s}, 0x{tgt:x}', {'target': tgt, 'branch': 1}
        if op0 == 0xD:
            if r == 0: return 2, 'mov.n', f'a{t}, a{s}', {'mov': (t, s)}
            if r == 0xF:
                if t == 0: return 2, 'ret.n', '', {'ret': 1}
                if t == 1: return 2, 'retw.n', '', {'ret': 1}
                if t == 2: return 2, 'break.n', f'{s}', {}
                if t == 3: return 2, 'nop.n', '', {}
                if t == 6: return 2, 'ill.n', '', {'ret': 1}
            return 2, '.short', f'0x{w:04x}', {}
    if len(b) < 3:
        return 1, '.byte', '', {}
    w = b[0] | b[1] << 8 | b[2] << 16
    t = (w >> 4) & 0xF; s = (w >> 8) & 0xF; r = (w >> 12) & 0xF
    op1 = (w >> 16) & 0xF; op2 = (w >> 20) & 0xF
    imm8 = (w >> 16) & 0xFF; imm12 = (w >> 12) & 0xFFF; imm16 = (w >> 8) & 0xFFFF
    n = (w >> 4) & 3; m = (w >> 6) & 3
    if op0 == 1:
        lit = ((pc + 3) & ~3) + ((imm16 - 0x10000) << 2)
        return 3, 'l32r', f'a{t}, 0x{lit:x}', {'lit': lit, 'l32r': (t, lit)}
    if op0 == 2:
        nm = {0: ('l8ui', 1), 1: ('l16ui', 2), 2: ('l32i', 4), 4: ('s8i', 1), 5: ('s16i', 2), 6: ('s32i', 4),
              9: ('l16si', 2), 0xB: ('l32ai', 4), 0xE: ('s32c1i', 4), 0xF: ('s32ri', 4)}
        if r in nm:
            mn, sc = nm[r]
            k = 'st' if mn.startswith('s') else 'ld'
            return 3, mn, f'a{t}, a{s}, {imm8*sc}', {k: (t, s, imm8 * sc), 'sz': sc}
        if r == 0xA:
            v = sx((s << 8) | imm8, 12)
            return 3, 'movi', f'a{t}, {v}', {'movi': (t, v)}
        if r == 0xC: return 3, 'addi', f'a{t}, a{s}, {sx(imm8, 8)}', {'addi': (t, s, sx(imm8, 8))}
        if r == 0xD: return 3, 'addmi', f'a{t}, a{s}, {sx(imm8, 8) << 8}', {'addi': (t, s, sx(imm8, 8) << 8)}
        if r == 7: return 3, 'cache', f'op{t} a{s}, {imm8}', {}
    if op0 == 3:
        nm = {0: 'lsi', 4: 'ssi', 8: 'lsiu', 0xC: 'ssiu'}
        if r in nm: return 3, nm[r], f'f{t}, a{s}, {imm8*4}', {}
    if op0 == 5:
        off = sx(w >> 6, 18)
        tgt = (pc & ~3) + (off << 2) + 4
        return 3, f'call{n*4}', f'0x{tgt:x}', {'target': tgt, 'call': n * 4}
    if op0 == 6:
        if n == 0:
            tgt = pc + 4 + sx(w >> 6, 18)
            return 3, 'j', f'0x{tgt:x}', {'target': tgt, 'jump': 1}
        if n == 1:
            tgt = pc + 4 + sx(imm12, 12)
            return 3, ['beqz', 'bnez', 'bltz', 'bgez'][m], f'a{s}, 0x{tgt:x}', {'target': tgt, 'branch': 1}
        if n == 2:
            tgt = pc + 4 + sx(imm8, 8)
            return 3, ['beqi', 'bnei', 'blti', 'bgei'][m], f'a{s}, {B4CONST[r]}, 0x{tgt:x}', {'target': tgt, 'branch': 1, 'cmpi': (s, B4CONST[r])}
        if n == 3:
            if m == 0: return 3, 'entry', f'a{s}, {imm12*8}', {'entry': imm12 * 8}
            if m == 1:
                tgt = pc + 4 + sx(imm8, 8)
                if r == 0: return 3, 'bf', f'b{s}, 0x{tgt:x}', {'target': tgt, 'branch': 1}
                if r == 1: return 3, 'bt', f'b{s}, 0x{tgt:x}', {'target': tgt, 'branch': 1}
                tgt = pc + 4 + imm8
                if r == 8: return 3, 'loop', f'a{s}, 0x{tgt:x}', {'loopend': tgt}
                if r == 9: return 3, 'loopnez', f'a{s}, 0x{tgt:x}', {'loopend': tgt}
                if r == 0xA: return 3, 'loopgtz', f'a{s}, 0x{tgt:x}', {'loopend': tgt}
            tgt = pc + 4 + sx(imm8, 8)
            return 3, ['', '', 'bltui', 'bgeui'][m], f'a{s}, {B4CONSTU[r]}, 0x{tgt:x}', {'target': tgt, 'branch': 1, 'cmpi': (s, B4CONSTU[r])}
    if op0 == 7:
        tgt = pc + 4 + sx(imm8, 8)
        nm = ['bnone', 'beq', 'blt', 'bltu', 'ball', 'bbc', 'bbci', 'bbci', 'bany', 'bne', 'bge', 'bgeu', 'bnall', 'bbs', 'bbsi', 'bbsi']
        if r in (6, 7, 0xE, 0xF):
            return 3, nm[r], f'a{s}, {((r & 1) << 4) | t}, 0x{tgt:x}', {'target': tgt, 'branch': 1}
        return 3, nm[r], f'a{s}, a{t}, 0x{tgt:x}', {'target': tgt, 'branch': 1}
    if op0 == 0:
        if op1 == 0:
            if op2 == 0:
                if r == 0:
                    mm, nn = t >> 2, t & 3
                    if mm == 0 and nn == 0: return 3, 'ill', '', {'ret': 1}
                    if mm == 2:
                        if nn == 0: return 3, 'ret', '', {'ret': 1}
                        if nn == 1: return 3, 'retw', '', {'ret': 1}
                        if nn == 2: return 3, 'jx', f'a{s}', {'ret': 1, 'jx': s}
                    if mm == 3: return 3, f'callx{nn*4}', f'a{s}', {'callx': s, 'call': nn * 4}
                if r == 1: return 3, 'movsp', f'a{t}, a{s}', {}
                if r == 2: return 3, {0: 'isync', 1: 'rsync', 2: 'esync', 3: 'dsync', 8: 'excw', 0xC: 'memw', 0xD: 'extw', 0xF: 'nop'}.get(t, 'sync?'), '', {}
                if r == 3: return 3, 'rfe*', f'{s},{t}', {'ret': 1}
                if r == 4: return 3, 'break', f'{s}, {t}', {}
                if r == 5: return 3, 'syscall', '', {}
                if r == 6: return 3, 'rsil', f'a{t}, {s}', {}
                if r == 7: return 3, 'waiti', f'{s}', {}
            if op2 == 1: return 3, 'and', f'a{r}, a{s}, a{t}', {}
            if op2 == 2:
                if s == t: return 3, 'mov', f'a{r}, a{s}', {'mov': (r, s)}
                return 3, 'or', f'a{r}, a{s}, a{t}', {}
            if op2 == 3: return 3, 'xor', f'a{r}, a{s}, a{t}', {}
            if op2 == 4:
                nm = {0: ('ssr', f'a{s}'), 1: ('ssl', f'a{s}'), 2: ('ssa8l', f'a{s}'), 3: ('ssa8b', f'a{s}'),
                      4: ('ssai', f'{s | ((t & 1) << 4)}'), 8: ('rotw', f'{sx(t,4)}'), 0xE: ('nsa', f'a{t}, a{s}'), 0xF: ('nsau', f'a{t}, a{s}')}
                if r in nm: return 3, nm[r][0], nm[r][1], {}
            if op2 == 6:
                if s == 0: return 3, 'neg', f'a{r}, a{t}', {}
                if s == 1: return 3, 'abs', f'a{r}, a{t}', {}
            nm = {8: 'add', 9: 'addx2', 0xA: 'addx4', 0xB: 'addx8', 0xC: 'sub', 0xD: 'subx2', 0xE: 'subx4', 0xF: 'subx8'}
            if op2 in nm: return 3, nm[op2], f'a{r}, a{s}, a{t}', {}
        if op1 == 1:
            if op2 in (0, 1): return 3, 'slli', f'a{r}, a{s}, {32 - (((op2 & 1) << 4) | t)}', {}
            if op2 in (2, 3): return 3, 'srai', f'a{r}, a{t}, {((op2 & 1) << 4) | s}', {}
            if op2 == 4: return 3, 'srli', f'a{r}, a{t}, {s}', {}
            if op2 == 6: return 3, 'xsr', f'a{t}, {SR.get((r << 4) | s, (r << 4) | s)}', {}
            nm = {8: ('src', f'a{r}, a{s}, a{t}'), 9: ('srl', f'a{r}, a{t}'), 0xA: ('sll', f'a{r}, a{s}'), 0xB: ('sra', f'a{r}, a{t}'),
                  0xC: ('mul16u', f'a{r}, a{s}, a{t}'), 0xD: ('mul16s', f'a{r}, a{s}, a{t}')}
            if op2 in nm: return 3, nm[op2][0], nm[op2][1], {}
        if op1 == 2:
            nm = {8: 'mull', 0xA: 'muluh', 0xB: 'mulsh', 0xC: 'quou', 0xD: 'quos', 0xE: 'remu', 0xF: 'rems'}
            if op2 in nm: return 3, nm[op2], f'a{r}, a{s}, a{t}', {}
        if op1 == 3:
            if op2 == 0: return 3, 'rsr', f'a{t}, {SR.get((r << 4) | s, (r << 4) | s)}', {}
            if op2 == 1: return 3, 'wsr', f'a{t}, {SR.get((r << 4) | s, (r << 4) | s)}', {}
            if op2 == 2: return 3, 'sext', f'a{r}, a{s}, {t + 7}', {}
            if op2 == 3: return 3, 'clamps', f'a{r}, a{s}, {t + 7}', {}
            nm = {4: 'min', 5: 'max', 6: 'minu', 7: 'maxu', 8: 'moveqz', 9: 'movnez', 0xA: 'movltz', 0xB: 'movgez'}
            if op2 in nm: return 3, nm[op2], f'a{r}, a{s}, a{t}', {}
            if op2 == 0xC: return 3, 'movf', f'a{r}, a{s}, b{t}', {}
            if op2 == 0xD: return 3, 'movt', f'a{r}, a{s}, b{t}', {}
            if op2 == 0xE: return 3, 'rur', f'a{r}, ur{(s << 4) | t}', {}
            if op2 == 0xF: return 3, 'wur', f'a{t}, ur{(r << 4) | s}', {}
        if op1 in (4, 5):
            return 3, 'extui', f'a{r}, a{t}, {((op1 & 1) << 4) | s}, {op2 + 1}', {}
        if op1 == 8:
            nm = {0: 'lsx', 1: 'lsxu', 4: 'ssx', 5: 'ssxu'}
            if op2 in nm: return 3, nm[op2], f'f{r}, a{s}, a{t}', {}
        if op1 == 9:
            if op2 == 0: return 3, 'l32e', f'a{t}, a{s}, {(r - 16) * 4}', {}
            if op2 == 4: return 3, 's32e', f'a{t}, a{s}, {(r - 16) * 4}', {}
        if op1 == 0xA:
            nm = {0: 'add.s', 1: 'sub.s', 2: 'mul.s', 4: 'madd.s', 5: 'msub.s', 8: 'round.s', 9: 'trunc.s', 0xA: 'floor.s',
                  0xB: 'ceil.s', 0xC: 'float.s', 0xD: 'ufloat.s', 0xE: 'utrunc.s'}
            if op2 in nm: return 3, nm[op2], f'r{r}, s{s}, t{t}', {}
            if op2 == 0xF:
                fn = {0: 'mov.s', 1: 'abs.s', 4: 'rfr', 5: 'wfr', 6: 'neg.s'}.get(t, f'fp1?{t}')
                return 3, fn, f'r{r}, s{s}', {}
        if op1 == 0xB:
            nm = {1: 'un.s', 2: 'oeq.s', 3: 'ueq.s', 4: 'olt.s', 5: 'ult.s', 6: 'ole.s', 7: 'ule.s', 8: 'moveqz.s', 9: 'movnez.s',
                  0xA: 'movltz.s', 0xB: 'movgez.s', 0xC: 'movf.s', 0xD: 'movt.s'}
            if op2 in nm: return 3, nm[op2], f'r{r}, s{s}, t{t}', {}
    if op0 == 4:
        return 3, 'mac16', f'0x{w:06x}', {}
    return 3, '.word24', f'0x{w:06x}', {'unk': 1}


def disasm(img, start, end=None, count=None, stop_at_ret=False):
    out = []
    pc = start
    while True:
        if end is not None and pc >= end: break
        if count is not None and len(out) >= count: break
        b = img.read(pc, 3)
        if not b: break
        ln, mn, ops, info = decode(b, pc)
        out.append((pc, ln, mn, ops, info))
        pc += ln
        if stop_at_ret and info.get('ret') and False:
            break
    return out


def fmt(img, ins, labels=None):
    pc, ln, mn, ops, info = ins
    raw = img.read(pc, ln).hex()
    s = f'{pc:08x}: {raw:<8} {mn:<8} {ops}'
    note = ''
    if 'lit' in info:
        v = img.u32(info['lit'])
        if v is not None:
            note = f'= 0x{v:08x}'
            st = img.cstr(v, 80)
            if st: note += f' "{st[:70]}"'
            if labels and v in labels: note += f' <{labels[v]}>'
    if 'target' in info and labels and info['target'] in labels:
        note += f' <{labels[info["target"]]}>'
    return s + (('   ; ' + note) if note else '')


def func_starts(img):
    """4-aligned 'entry a1, N' sites in code segments."""
    res = []
    for a, l, f in img.code_segs():
        d = img.d
        for o in range(f + ((4 - (a & 3)) & 3), f + l - 3, 4):
            if d[o] == 0x36 and (d[o + 1] & 0xF) == 1:
                res.append(img.va(o))
    return res


def find_lit_refs(img, value):
    """Return list of (literal_addr, [l32r pcs]) for 4-aligned words == value in code segments."""
    out = []
    pat = struct.pack('<I', value)
    for a, l, f in img.code_segs():
        seg = img.d[f:f + l]
        i = seg.find(pat)
        while i != -1:
            la = a + i
            if la % 4 == 0:
                pcs = []
                # l32r at pc reaches back up to 256KB: lit = ((pc+3)&~3) - k*4 ; scan forward
                for pc in range(la - 2, min(la + 0x40000, a + l), 1):
                    o = f + (pc - a)
                    if o + 3 > f + l: break
                    if (img.d[o] & 0xF) == 1:
                        w = img.d[o] | img.d[o + 1] << 8 | img.d[o + 2] << 16
                        imm16 = (w >> 8) & 0xFFFF
                        if ((pc + 3) & ~3) + ((imm16 - 0x10000) << 2) == la:
                            pcs.append(pc)
                out.append((la, pcs))
            i = seg.find(pat, i + 1)
    return out


def find_string(img, s):
    """All vaddrs where NUL-terminated string s starts (exact match)."""
    res = []
    pat = s.encode() + b'\0'
    for a, l, f in img.segs:
        seg = img.d[f:f + l]
        i = seg.find(pat)
        while i != -1:
            if i == 0 or seg[i - 1] == 0 or True:
                res.append(a + i)
            i = seg.find(pat, i + 1)
    return res


def containing_func(starts_sorted, pc):
    import bisect
    i = bisect.bisect_right(starts_sorted, pc) - 1
    return starts_sorted[i] if i >= 0 else None


def find_calls_to(img, target):
    res = []
    for a, l, f in img.code_segs():
        d = img.d
        for o in range(f, f + l - 3):
            if (d[o] & 0xF) == 5:
                w = d[o] | d[o + 1] << 8 | d[o + 2] << 16
                pc = a + (o - f)
                if (pc & ~3) + (sx(w >> 6, 18) << 2) + 4 == target:
                    res.append(pc)
    return res
