#!/usr/bin/env python3
"""Render a PNG preview of the HA energy dashboard layout (approximation of the LVGL output)."""
import sys
from PIL import Image, ImageDraw, ImageFont, ImageFilter
sys.path.insert(0, __import__('os').path.dirname(__file__))
from ha_layout import *

S = 4
FONTS = {FONT11: 11, FONT15: 15, FONT17: 17, FONT21: 21}

def rgb(c, a=255):
    return ((c >> 16) & 255, (c >> 8) & 255, c & 255, a)

def render(out, vals, phase=0.35):
    P, G, SOC, C, B = vals
    img = Image.new('RGBA', (360 * S, 360 * S), rgb(BG))
    def layer():
        return Image.new('RGBA', img.size, (0, 0, 0, 0))
    def line(pts, w, col, opa, rounded):
        l = layer(); d = ImageDraw.Draw(l)
        sp = [(x * S, y * S) for x, y in pts]
        d.line(sp, fill=rgb(col, opa), width=w * S, joint='curve')
        if rounded:
            for x, y in (sp[0], sp[-1]):
                r = w * S / 2; d.ellipse([x - r, y - r, x + r, y + r], fill=rgb(col, opa))
        img.alpha_composite(l)
    def rect(x, y, w, h, col, opa, rad, bw, bcol):
        l = layer(); d = ImageDraw.Draw(l)
        box = [x * S, y * S, (x + w) * S - 1, (y + h) * S - 1]
        if opa: d.rounded_rectangle(box, rad * S, fill=rgb(col, opa))
        if bw: d.rounded_rectangle(box, rad * S, outline=rgb(bcol), width=bw * S)
        img.alpha_composite(l)
    def text(t, x, y, w, col, font):
        f = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', int(FONTS[font] * S * 0.86))
        d = ImageDraw.Draw(img)
        tw = d.textlength(t, font=f)
        d.text((x * S + (w * S - tw) / 2, y * S), t, font=f, fill=rgb(col))

    flows = {'solar': P, 'batt': B, 'grid': G, 'home': C}
    for r in WINDOWS: rect(*r)
    for pts, w, col, opa, rnd in LINES:
        line(pts, w, col, opa, rnd)
    for name, s, e, col, dcol, n in CABLES:
        act = abs(flows[name]) >= 20
        if act: line([s, e], GLOW_W, col, GLOW_OPA, 1)
        line([s, e], CORE_W, col, CORE_OPA if act else IDLE_OPA, 1)
    rect(*HUB_GLOW); rect(*HUB_BOX); rect(*BATT_CAP); rect(*BATT_BODY)
    fh = max(2, SOC * BATT_FILL_H // 100)
    fc = C_BATT if SOC >= 50 else C_LOW if SOC >= 20 else C_CRIT
    rect(BATT_FILL_X, BATT_FILL_BOTTOM - fh, BATT_FILL_W, fh, fc, 255, 3, 0, 0)
    for name, s, e, col, dcol, n in CABLES:
        v = flows[name]
        if abs(v) < 20: continue
        fwd = v > 0
        for k in range(n):
            t = (phase + k / n) % 1.0
            if not fwd: t = 1 - t
            x = s[0] + (e[0] - s[0]) * t; y = s[1] + (e[1] - s[1]) * t
            rect(x - HALO / 2, y - HALO / 2, HALO, HALO, col, HALO_OPA, HALO, 0, 0)
            rect(x - CORE / 2, y - CORE / 2, CORE, CORE, dcol, 255, CORE, 0, 0)
    def pw(v):
        a = abs(v)
        if a < 1000: return f'{a} W'
        t = (a + 50) // 100; return f'{t // 10}.{t % 10} kW'
    txt = dict(cap_solar='SOLAR', val_solar=pw(P), cap_batt='CHARGING' if B < -20 else 'DISCHARGING' if B > 20 else 'BATTERY',
               val_soc=f'{SOC}%', val_batt=pw(B), cap_grid='IMPORT' if G > 20 else 'EXPORT' if G < -20 else 'GRID',
               val_grid=pw(G), cap_home='HOME', val_home=pw(C), status='')
    for key, t0, x, y, w, col, font in LABELS:
        text(txt[key], x, y, w, col, font)
    small = img.resize((360, 360), Image.LANCZOS)
    mask = Image.new('L', (360, 360), 0); ImageDraw.Draw(mask).ellipse([0, 0, 359, 359], fill=255)
    bg = Image.new('RGBA', (380, 380), (40, 40, 40, 255))
    bg.paste(small, (10, 10), mask)
    bg.save(out)

if __name__ == '__main__':
    render(sys.argv[1] if len(sys.argv) > 1 else 'ha_preview.png', (2400, -300, 78, 600, -1500))
