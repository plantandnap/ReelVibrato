#!/usr/bin/env python3
"""
Procedural artwork generator for the Reel Vibrato plug-in GUI.

Everything is rendered from heightfield + material maps lit by a single studio light, so the
metal, chrome, bakelite and walnut all react to the same light.  Output goes to ../Assets and
the layout constants shared with the C++ editor go to ../Source/GeneratedLayout.h.

    python3 make_assets.py            # writes Assets/*.png|jpg and Source/GeneratedLayout.h
    python3 make_assets.py --preview  # also writes a flat composite preview (Assets/_preview.png)

Requires numpy, scipy, Pillow.
"""
import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import gaussian_filter, gaussian_filter1d

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ASSETS = os.path.join(ROOT, "Assets")
SOURCE = os.path.join(ROOT, "Source")

# ----------------------------------------------------------------------------------------------
# Layout (logical pixels).  The plug-in window is W x H; assets are rendered at S x.
# ----------------------------------------------------------------------------------------------
S = 2                       # asset scale (retina-ready)
SS = 2                      # supersampling used for anti-aliased masks
W, H = 880, 640
PW, PH = W * S, H * S

FACE = (26, 26, 854, 614)   # faceplate rectangle
SPLIT_Y = 406               # chrome strip between tape deck and control panel
REEL_L = (250, 206)
REEL_R = (630, 206)
REEL_OUTER = 146            # flange radius
PACK_L = 104                # tape pack radius, supply reel (nearly full)
PACK_R = 68                 # tape pack radius, take-up reel
KNOB_RATE = (300, 510)
KNOB_DEPTH = (580, 510)
KNOB_FRAME = 88             # logical size of one knob frame
KNOB_CAP_R = 38
KNOB_FRAMES = 128
KNOB_SWEEP = 135.0          # degrees either side of straight up
LAMP_C = (440, 498)
LAMP_FRAME = 120
LAMP_R = 15
TAPE_Y = 346

rng = np.random.default_rng(1963)

FONT_BOLD = "/usr/share/fonts/truetype/adf/GilliusADF-Bold.otf"
FONT_COND = "/usr/share/fonts/truetype/adf/GilliusADF-BoldCond.otf"
for f in (FONT_BOLD, FONT_COND):
    if not os.path.exists(f):
        raise SystemExit(f"font missing: {f}")


# ----------------------------------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------------------------------
def blur(a, sigma_logical):
    return gaussian_filter(a, sigma_logical * S, mode="nearest")


def fnoise(shape, sigma, seed_rng=None):
    r = seed_rng or rng
    a = gaussian_filter(r.standard_normal(shape).astype(np.float32), sigma, mode="wrap")
    return a / (a.std() + 1e-6)


def lerp(a, b, t):
    return a + (b - a) * t


def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def new_mask():
    return Image.new("L", (PW * SS, PH * SS), 0)


def to_arr(img):
    return np.asarray(img.reduce(SS), dtype=np.float32) / 255.0


K = S * SS


def m_ellipse(cx, cy, r, ry=None):
    ry = r if ry is None else ry
    im = new_mask()
    ImageDraw.Draw(im).ellipse([(cx - r) * K, (cy - ry) * K, (cx + r) * K, (cy + ry) * K], fill=255)
    return to_arr(im)


def m_ring(cx, cy, r_out, r_in):
    return np.clip(m_ellipse(cx, cy, r_out) - m_ellipse(cx, cy, r_in), 0, 1)


def m_rrect(x0, y0, x1, y1, rad):
    im = new_mask()
    ImageDraw.Draw(im).rounded_rectangle([x0 * K, y0 * K, x1 * K, y1 * K], radius=rad * K, fill=255)
    return to_arr(im)


def m_poly(points):
    im = new_mask()
    ImageDraw.Draw(im).polygon([(x * K, y * K) for x, y in points], fill=255)
    return to_arr(im)


def m_ribbon(points, width):
    im = new_mask()
    d = ImageDraw.Draw(im)
    d.line([(x * K, y * K) for x, y in points], fill=255, width=int(width * K), joint="curve")
    r = width * K / 2
    for x, y in (points[0], points[-1]):
        d.ellipse([x * K - r, y * K - r, x * K + r, y * K + r], fill=255)
    return to_arr(im)


def m_text(text, cx, cy, size, font=FONT_BOLD, tracking=0.0):
    """Centered text mask; size/tracking in logical px."""
    im = new_mask()
    d = ImageDraw.Draw(im)
    fnt = ImageFont.truetype(font, int(size * K))
    widths = [d.textlength(ch, font=fnt) for ch in text]
    total = sum(widths) + tracking * K * (len(text) - 1)
    x = cx * K - total / 2
    for ch, w in zip(text, widths):
        d.text((x, cy * K), ch, font=fnt, fill=255, anchor="lm")
        x += w + tracking * K
    return to_arr(im)


# ----------------------------------------------------------------------------------------------
# Scene buffers + lighting
# ----------------------------------------------------------------------------------------------
class Scene:
    def __init__(self, h, w):
        self.alb = np.zeros((h, w, 3), np.float32)
        self.hgt = np.zeros((h, w), np.float32)
        self.ks = np.full((h, w), 0.1, np.float32)
        self.shn = np.full((h, w), 20.0, np.float32)
        self.env = np.zeros((h, w), np.float32)

    def paint(self, mask, color, ks=None, shn=None, env=None):
        m = mask[..., None]
        col = np.asarray(color, np.float32)
        self.alb = self.alb * (1 - m) + col * m
        for arr, v in ((self.ks, ks), (self.shn, shn), (self.env, env)):
            if v is not None:
                arr[:] = arr * (1 - mask) + v * mask

    def raise_(self, mask, elev, bevel):
        """Adds elev * gaussian(mask, bevel) to the height field (negative elev = recess)."""
        self.hgt += elev * (blur(mask, bevel) if bevel > 0 else mask)

    def shadow(self, mask, dx, dy, radius, strength):
        sh = blur(np.roll(np.roll(mask, int(dy * S), 0), int(dx * S), 1), radius)
        sh = np.clip(sh * (1 - mask), 0, 1) * strength
        self.alb *= (1 - sh)[..., None]


def env_fn(rx, ry, rz):
    box = np.exp(-(((rx + 0.50) ** 2 + (ry + 0.55) ** 2) / 0.10))
    dark = np.exp(-(((rx - 0.50) ** 2 + (ry - 0.50) ** 2) / 0.18))
    return 0.95 + 1.15 * box - 0.60 * dark


LIGHT = np.array([-0.50, -0.55, 0.67], np.float32)
LIGHT /= np.linalg.norm(LIGHT)


def light_pass(sc, ppu):
    """ppu = pixels per logical unit (heights are in logical units)."""
    gy, gx = np.gradient(sc.hgt)
    gx = gx * ppu
    gy = gy * ppu
    nz = 1.0 / np.sqrt(1.0 + gx * gx + gy * gy)
    nx, ny = -gx * nz, -gy * nz
    ndl = np.clip(nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2], 0, 1)
    diff = np.clip(0.55 + 0.45 * ndl / LIGHT[2], 0.05, 1.7)
    hv = LIGHT + np.array([0, 0, 1], np.float32)
    hv /= np.linalg.norm(hv)
    ndh = np.clip(nx * hv[0] + ny * hv[1] + nz * hv[2], 0, 1)
    spec = sc.ks * ndh ** sc.shn
    e = env_fn(2 * nz * nx, 2 * nz * ny, 2 * nz * nz - 1)
    env = sc.env[..., None]
    base = sc.alb * diff[..., None]
    metal = sc.alb * e[..., None]
    out = base * (1 - env) + metal * env
    out = out + (spec * (1.0 - 0.5 * sc.env))[..., None]
    return out


# ----------------------------------------------------------------------------------------------
# Material textures
# ----------------------------------------------------------------------------------------------
def brushed(shape, base, grain=0.06, vertical=False):
    h, w = shape
    n = fnoise((h, w), (0.7, 55) if not vertical else (55, 0.7)) * 0.7 + fnoise((h, w), (0.4, 14)) * 0.3
    return np.asarray(base, np.float32) * (1 + grain * n)[..., None]


def concentric(shape, cx, cy, base, grain=0.05, scale=1.0):
    h, w = shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    r = np.hypot(xx - cx * S, yy - cy * S)
    line = gaussian_filter1d(rng.standard_normal(int(r.max() * 3) + 8).astype(np.float32), 0.9 * scale)
    line /= line.std()
    n = np.interp(r * 3, np.arange(len(line)), line)
    return np.asarray(base, np.float32) * (1 + grain * n)[..., None]


def wood(shape, vertical, seed):
    r = np.random.default_rng(seed)
    h, w = shape
    sh = (h, w)
    big = gaussian_filter(r.standard_normal(sh).astype(np.float32), (7, 140) if not vertical else (140, 7))
    big /= big.std()
    pores = gaussian_filter(r.standard_normal(sh).astype(np.float32), (0.45, 22) if not vertical else (22, 0.45))
    pores /= pores.std()
    fine = gaussian_filter(r.standard_normal(sh).astype(np.float32), (0.8, 6) if not vertical else (6, 0.8))
    fine /= fine.std()
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    perp = yy if not vertical else xx
    bands = np.sin(2 * np.pi * (perp / (34.0 * S) + 0.9 * big))
    bands2 = np.sin(2 * np.pi * (perp / (9.0 * S) + 1.7 * big))
    t = 0.50 + 0.17 * bands + 0.07 * bands2 + 0.10 * pores + 0.05 * fine
    t = np.clip(t, 0, 1)[..., None]
    c0 = np.array([54, 28, 15], np.float32)
    c1 = np.array([112, 64, 34], np.float32)
    c2 = np.array([158, 100, 58], np.float32)
    col = np.where(t < 0.5, lerp(c0, c1, t * 2), lerp(c1, c2, (t - 0.5) * 2))
    return col / 255.0


def screw(sc, cx, cy, r=6.0, angle=20.0):
    disc = m_ellipse(cx, cy, r)
    sc.shadow(disc, 1.2, 2.0, 1.6, 0.55)
    sc.paint(disc, np.array([176, 176, 172]) / 255.0, ks=0.8, shn=60, env=0.8)
    sc.raise_(disc, 3.0, 1.5)
    for a in (angle, angle + 90):
        im = new_mask()
        d = ImageDraw.Draw(im)
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
        L, T = r * 0.78, r * 0.13
        pts = [(cx + ca * L - sa * T, cy + sa * L + ca * T), (cx + ca * L + sa * T, cy + sa * L - ca * T),
               (cx - ca * L + sa * T, cy - sa * L - ca * T), (cx - ca * L - sa * T, cy - sa * L + ca * T)]
        d.polygon([(x * K, y * K) for x, y in pts], fill=255)
        slot = to_arr(im)
        sc.paint(slot, np.array([60, 60, 58]) / 255.0, ks=0.1, env=0.0)
        sc.raise_(slot, -2.2, 0.5)


def tick_angle(i, n=10):
    return -90.0 + (-KNOB_SWEEP + 2 * KNOB_SWEEP * i / n)


# ----------------------------------------------------------------------------------------------
# Background (case, faceplate, deck, control panel)
# ----------------------------------------------------------------------------------------------
def build_background():
    print("  background ...")
    sc = Scene(PH, PW)
    x0, y0, x1, y1 = FACE

    # ---- walnut case (mitred frame, grain follows each bar) ----
    wood_h = wood((PH, PW), vertical=False, seed=11)
    wood_v = wood((PH, PW), vertical=True, seed=12)
    top = m_poly([(0, 0), (W, 0), (x1, y0), (x0, y0)])
    bot = m_poly([(0, H), (W, H), (x1, y1), (x0, y1)])
    lef = m_poly([(0, 0), (x0, y0), (x0, y1), (0, H)])
    rig = m_poly([(W, 0), (x1, y0), (x1, y1), (W, H)])
    horiz = np.clip(top + bot, 0, 1)[..., None]
    vert = np.clip(lef + rig, 0, 1)[..., None]
    wood_col = (wood_h * horiz + wood_v * vert) / np.maximum(horiz + vert, 1e-3)
    case = m_rrect(0, 0, W, H, 0)
    sc.paint(case, wood_col, ks=0.55, shn=28, env=0.0)
    # rounded outer edge
    edge = m_rrect(7, 7, W - 7, H - 7, 6)
    sc.raise_(edge, 7.0, 3.0)
    # mitre seams
    for seam in ([(0, 0), (x0, y0)], [(W, 0), (x1, y0)], [(0, H), (x0, y1)], [(W, H), (x1, y1)]):
        s = m_ribbon(seam, 0.7)
        sc.paint(s, np.array([20, 10, 5]) / 255.0, ks=0.0)
        sc.raise_(s, -1.0, 0.3)

    # ---- faceplate (brushed anodised aluminium) ----
    face = m_rrect(x0, y0, x1, y1, 9)
    sc.shadow(face, 0, 0, 3.0, 0.85)
    al = brushed((PH, PW), np.array([190, 190, 185]) / 255.0, grain=0.055)
    yy, xx = np.mgrid[0:PH, 0:PW].astype(np.float32)
    sheen = 1.0 + 0.10 * np.exp(-(((xx / S) * 0.55 + (yy / S) * 0.83 - 330) / 150.0) ** 2)
    sheen *= 1.0 - 0.10 * smoothstep(0, 1, (xx / S) / W * 0.6 + (yy / S) / H * 0.5)
    al = al * sheen[..., None]
    sc.paint(face, al, ks=0.35, shn=40, env=0.85)
    sc.raise_(face, -3.0, 1.2)       # recessed below the walnut lip

    # ---- control panel (black crackle-free enamel, fine brushed) ----
    panel = m_rrect(x0 + 5, SPLIT_Y + 8, x1 - 5, y1 - 5, 6)
    dark = brushed((PH, PW), np.array([33, 33, 35]) / 255.0, grain=0.07)
    dark = dark * (1.0 + 0.10 * np.exp(-(((xx / S) * 0.4 + (yy / S) * 0.9 - 600) / 110.0) ** 2))[..., None]
    sc.paint(panel, dark, ks=0.30, shn=30, env=0.10)
    sc.raise_(panel, 1.6, 1.0)

    # chrome divider strip
    strip = m_rrect(x0, SPLIT_Y - 1, x1, SPLIT_Y + 9, 2)
    sc.paint(strip, np.array([210, 210, 208]) / 255.0, ks=0.9, shn=80, env=1.0)
    sc.raise_(strip, 5.0, 2.0)
    sc.shadow(strip, 0, 2.5, 2.5, 0.45)

    # ---- reel platters (circular machined, shadows) ----
    for (cx, cy) in (REEL_L, REEL_R):
        well = m_ellipse(cx, cy, 160)
        plat = concentric((PH, PW), cx, cy, np.array([158, 158, 154]) / 255.0, grain=0.05)
        sc.paint(well, plat, ks=0.4, shn=35, env=0.8)
        sc.raise_(well, 1.5, 1.2)
        ring = m_ring(cx, cy, 163, 159)
        sc.paint(ring, np.array([120, 120, 116]) / 255.0)
        sc.raise_(ring, -2.0, 0.8)
    # (reel + contact shadows are added below, after the tape path)

    # ---- tape path ----
    def tangent(cx, cy, r, qx, qy, pick):
        dx, dy = qx - cx, qy - cy
        d = math.hypot(dx, dy)
        a0 = math.atan2(dy, dx)
        al_ = math.acos(r / d)
        a = a0 + pick * al_
        return cx + r * math.cos(a), cy + r * math.sin(a)

    GL = (352, TAPE_Y - 3)
    GR = (528, TAPE_Y - 3)
    tl = tangent(REEL_L[0], REEL_L[1], PACK_L, GL[0], GL[1], +1)
    tr = tangent(REEL_R[0], REEL_R[1], PACK_R, GR[0], GR[1], -1)

    # head cover + heads (behind the tape)
    cover = m_rrect(366, 322, 514, 396, 6)
    sc.shadow(cover, 2, 4, 3.5, 0.55)
    sc.paint(cover, brushed((PH, PW), np.array([28, 28, 30]) / 255.0, 0.05), ks=0.5, shn=40, env=0.2)
    sc.raise_(cover, 7.0, 2.2)
    for hx in (404, 440, 476):
        hd = m_rrect(hx - 14, 330, hx + 14, 366, 3)
        sc.shadow(hd, 1.5, 2.5, 2.2, 0.5)
        sc.paint(hd, np.array([170, 170, 168]) / 255.0, ks=0.9, shn=70, env=0.95)
        sc.raise_(hd, 4.0, 1.4)
        gap = m_rrect(hx - 1.2, 334, hx + 1.2, 362, 1)
        sc.paint(gap, np.array([22, 22, 22]) / 255.0, env=0.0)
        sc.raise_(gap, -2.0, 0.4)
    for sx, sy in ((376, 386), (504, 386)):
        screw(sc, sx, sy, 4.0, 35)

    # tape ribbon
    ribbon = m_ribbon([tl, GL, GR, tr], 6.4)
    sc.shadow(ribbon, 1.5, 3.0, 1.8, 0.55)
    tape_col = brushed((PH, PW), np.array([66, 40, 26]) / 255.0, grain=0.08)
    sc.paint(ribbon, tape_col, ks=0.55, shn=30, env=0.15)
    sc.raise_(ribbon, 2.2, 0.8)

    # guide posts
    for gx_, gy_ in (GL, GR):
        gy_ += 3
        post = m_ellipse(gx_, gy_, 9)
        sc.shadow(post, 2.5, 4.5, 3.0, 0.6)
        sc.paint(post, np.array([200, 200, 198]) / 255.0, ks=0.95, shn=90, env=1.0)
        sc.raise_(post, 9.0, 4.0)
        cap = m_ellipse(gx_, gy_, 4.2)
        sc.paint(cap, np.array([150, 150, 148]) / 255.0, ks=0.9, shn=60, env=0.9)
        sc.raise_(cap, 2.0, 1.0)

    # reel shadows (solid disc offset down-right) - makes the cut-outs read as deep
    for (cx, cy) in (REEL_L, REEL_R):
        disc = m_ellipse(cx, cy, REEL_OUTER - 2)
        sc.shadow(disc, 7, 11, 8, 0.62)
        # darker, deeper "well" visible through the cut-outs
        inner = m_ellipse(cx + 2, cy + 3, REEL_OUTER - 14)
        sc.alb *= (1 - 0.42 * blur(inner, 5))[..., None]

    # ---- nameplate ----
    plate = m_rrect(366, 62, 514, 122, 5)
    sc.shadow(plate, 1.5, 3, 2.5, 0.5)
    sc.paint(plate, brushed((PH, PW), np.array([24, 24, 26]) / 255.0, 0.06), ks=0.6, shn=50, env=0.3)
    sc.raise_(plate, 3.2, 1.2)
    rim = m_ring_rrect = None
    border = np.clip(m_rrect(369.5, 65.5, 510.5, 118.5, 3) - m_rrect(371, 67, 509, 117, 2.2), 0, 1)
    sc.paint(border, np.array([196, 190, 170]) / 255.0, ks=0.7, shn=50, env=0.6)
    title = m_text("REEL VIBRATO", 440, 87, 15.5, FONT_BOLD, tracking=0.9)
    sc.paint(title, np.array([228, 220, 196]) / 255.0, ks=0.3, env=0.0)
    sub = m_text("TAPE PITCH MODULATOR", 440, 106, 6.4, FONT_BOLD, tracking=1.0)
    sc.paint(sub, np.array([196, 188, 166]) / 255.0, ks=0.2, env=0.0)
    for rx, ry in ((373, 70), (507, 70), (373, 114), (507, 114)):
        rv = m_ellipse(rx, ry, 1.7)
        sc.paint(rv, np.array([190, 190, 186]) / 255.0, ks=0.9, shn=60, env=0.9)
        sc.raise_(rv, 1.4, 0.6)

    # ---- screws ----
    for sx, sy in ((44, 44), (836, 44), (44, 596), (836, 596)):
        screw(sc, sx, sy, 6.0, (sx * 7 + sy * 3) % 90)

    # ---- control panel hardware + printing ----
    ink = np.array([232, 226, 206]) / 255.0
    for (kx, ky), name, lo, hi in ((KNOB_RATE, "RATE", "SLOW", "FAST"), (KNOB_DEPTH, "DEPTH", "LOW", "HIGH")):
        bez = m_ellipse(kx, ky, 50)
        sc.shadow(bez, 2.0, 4.5, 3.5, 0.75)
        sc.paint(bez, np.array([208, 208, 206]) / 255.0, ks=0.95, shn=90, env=1.0)
        sc.raise_(bez, 6.0, 2.4)
        well = m_ellipse(kx, ky, 43.5)
        sc.paint(well, concentric((PH, PW), kx, ky, np.array([40, 40, 42]) / 255.0, 0.10), ks=0.5, shn=40, env=0.35)
        sc.raise_(well, -3.2, 1.2)
        # scale: ticks + numerals
        for i in range(11):
            a = math.radians(tick_angle(i))
            ca, sa = math.cos(a), math.sin(a)
            tk = m_ribbon([(kx + ca * 56, ky + sa * 56), (kx + ca * 63, ky + sa * 63)], 1.5)
            sc.paint(tk, ink)
            num = m_text(str(i), kx + ca * 73.5, ky + sa * 73.5, 11.5, FONT_BOLD)
            sc.paint(num, ink)
            if i < 10:
                am = math.radians(tick_angle(i + 0.5))
                cm, sm = math.cos(am), math.sin(am)
                mt = m_ribbon([(kx + cm * 56, ky + sm * 56), (kx + cm * 60, ky + sm * 60)], 1.0)
                sc.paint(mt, ink * 0.85)
        sc.paint(m_text(name, kx, ky + 90, 16.5, FONT_BOLD, tracking=2.4), ink)
        a_lo = math.radians(tick_angle(0))
        a_hi = math.radians(tick_angle(10))
        sc.paint(m_text(lo, kx - 47, ky + 82, 7.2, FONT_BOLD, tracking=0.9), ink * 0.9)
        sc.paint(m_text(hi, kx + 47, ky + 82, 7.2, FONT_BOLD, tracking=0.9), ink * 0.9)

    # lamp bezel
    lx, ly = LAMP_C
    bz = m_ellipse(lx, ly, 25)
    sc.shadow(bz, 1.8, 3.8, 3.0, 0.75)
    sc.paint(bz, np.array([208, 208, 206]) / 255.0, ks=0.95, shn=90, env=1.0)
    sc.raise_(bz, 5.0, 2.0)
    hole = m_ellipse(lx, ly, 17.5)
    sc.paint(hole, np.array([10, 8, 8]) / 255.0, ks=0.1, env=0.0)
    sc.raise_(hole, -4.0, 1.0)
    sc.paint(m_text("POWER", lx, ly + 41, 10.5, FONT_BOLD, tracking=2.0), ink)

    # ---- render ----
    img = light_pass(sc, ppu=S)
    img *= np.array([1.02, 1.0, 0.96], np.float32)          # warm cast
    # grain + vignette + dust
    img *= (1 + 0.014 * rng.standard_normal((PH, PW, 1)).astype(np.float32))
    yy, xx = np.mgrid[0:PH, 0:PW].astype(np.float32)
    vig = 1 - 0.20 * (((xx / PW - 0.5) * 1.5) ** 2 + ((yy / PH - 0.5) * 1.5) ** 2)
    img *= vig[..., None]
    for _ in range(260):
        px, py = int(rng.integers(0, PW)), int(rng.integers(0, PH))
        rr = int(rng.integers(1, 3))
        img[max(0, py - rr):py + rr, max(0, px - rr):px + rr] *= float(rng.uniform(0.82, 1.12))
    return np.clip(img, 0, 1)


# ----------------------------------------------------------------------------------------------
# Reels (rotating layer + static highlight overlay)
# ----------------------------------------------------------------------------------------------
RS = 4                                  # reel hi-res factor (reduced by 2 -> asset scale S=2)
RSIZE = int(2 * REEL_OUTER) * RS


def reel_geometry():
    n = RSIZE
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    x = (xx - n / 2 + 0.5) / RS
    y = (yy - n / 2 + 0.5) / RS
    return x, y, np.hypot(x, y), np.arctan2(y, x)


def red(a, f=2):
    """box-reduce a (n,n) or (n,n,c) float array by factor f."""
    if a.ndim == 2:
        n = a.shape[0] // f
        return a.reshape(n, f, n, f).mean(axis=(1, 3))
    n = a.shape[0] // f
    return a.reshape(n, f, n, f, a.shape[2]).mean(axis=(1, 3))


def make_reel(pack_r, seed):
    r_ = np.random.default_rng(seed)
    x, y, r, th = reel_geometry()
    n = RSIZE

    # --- cut-outs: annulus minus three spokes, corners rounded ---
    ann = (r > 47) & (r < 124)
    spoke_w = 25.0
    spokes = np.zeros_like(ann)
    for k in range(3):
        a = math.radians(90 + 120 * k)
        ux, uy = math.cos(a), math.sin(a)
        along = x * ux + y * uy
        perp = np.abs(-x * uy + y * ux)
        spokes |= (perp < spoke_w / 2) & (along > 0)
    cut = (ann & ~spokes).astype(np.float32)
    rr = 6.5 * RS
    cut_s = gaussian_filter(cut, rr * 0.55)
    cut = (cut_s > 0.5).astype(np.float32)
    # the blur-threshold rounds convex corners; round concave ones by closing
    cut = gaussian_filter(cut, 0.6 * RS)
    cut_a = np.clip((cut - 0.5) * 6 + 0.5, 0, 1)

    disc = np.clip((REEL_OUTER - 0.4 - r) * RS * 0.9 + 0.5, 0, 1)
    face = np.clip(disc - cut_a, 0, 1)

    # --- face albedo (rotation-invariant lighting) ---
    line = gaussian_filter1d(r_.standard_normal(int(r.max() * RS * 3) + 8).astype(np.float32), 1.0 * RS)
    line /= line.std()
    conc = np.interp(r * RS * 1.5, np.arange(len(line)), line)
    base = np.array([186, 188, 186], np.float32) / 255.0
    alb = base * (1 + 0.05 * conc)[..., None]

    # darkening towards cut-out edges (ambient occlusion) + chamfer line
    ao = gaussian_filter(cut_a, 4.5 * RS)
    chamfer = np.clip(gaussian_filter(cut_a, 0.9 * RS) - cut_a, 0, 1) * 2.2
    alb = alb * (1 - 0.40 * ao)[..., None] + (0.11 * chamfer)[..., None]

    # rolled rim profile
    rim_prof = np.where(r > 124,
                        0.78 + 0.30 * np.sin(np.clip((r - 124) / 22.0, 0, 1) * math.pi * 0.95) +
                        0.10 * smoothstep(138, 146, r) * -1.0, 1.0)
    rim_groove = 1 - 0.30 * np.exp(-((r - 126.2) / 1.6) ** 2)
    alb = alb * (rim_prof * rim_groove)[..., None]
    alb = alb * (1 - 0.35 * smoothstep(144.0, 146.0, r))[..., None]

    # stiffening slots in each spoke + small hole near the hub
    for k in range(3):
        a = math.radians(90 + 120 * k)
        ux, uy = math.cos(a), math.sin(a)
        along = x * ux + y * uy
        perp = -x * uy + y * ux
        slot = (np.clip(1 - np.maximum(np.abs(perp) - 2.6, 0) * RS * 0.9, 0, 1) *
                np.clip(1 - np.maximum(np.abs(along - 88) - 13, 0) * RS * 0.9, 0, 1))
        slot = gaussian_filter(slot, 0.5 * RS)
        alb = alb * (1 - 0.45 * slot)[..., None]
        hole = np.clip(1 - (np.hypot(along - 62, perp) - 3.4) * RS * 0.9, 0, 1)
        alb = alb * (1 - 0.85 * hole)[..., None]
        ring = np.clip(1 - np.abs(np.hypot(along - 62, perp) - 4.6) * RS * 0.9, 0, 1)
        alb = alb + (0.10 * ring)[..., None]

    # --- hub: darker ring, three clamp lobes, knurled chrome cap ---
    hub_disc = np.clip((47.5 - r) * RS * 0.9 + 0.5, 0, 1)
    hub_alb = np.array([120, 122, 120], np.float32) / 255.0 * (1 + 0.05 * conc)[..., None]
    hub_alb = hub_alb * (0.70 + 0.30 * smoothstep(30, 47, r) )[..., None]
    for k in range(3):
        a = math.radians(30 + 120 * k)
        hx_, hy_ = 38.5 * math.cos(a), 38.5 * math.sin(a)
        d = np.hypot(x - hx_, y - hy_)
        lobe = np.clip(1 - (d - 6.0) * RS * 0.9, 0, 1)
        hub_alb = hub_alb * (1 - 0.8 * lobe)[..., None]
        lobe2 = np.clip(1 - np.abs(d - 7.4) * RS * 0.9, 0, 1)
        hub_alb = hub_alb + (0.12 * lobe2)[..., None]
    cap_r = 25.0
    knurl = 1 + 0.10 * np.sin(th * 36)
    cap_alb = np.array([205, 205, 202], np.float32) / 255.0 * (0.80 + 0.35 * np.clip(1 - r / cap_r, 0, 1))[..., None]
    cap_alb = cap_alb * np.where(r > cap_r - 4.2, knurl, 1.0)[..., None]
    cap_alb = cap_alb * (1 - 0.8 * np.exp(-(r / 3.2) ** 2))[..., None]               # centre hole
    cap_mask = np.clip((cap_r - r) * RS * 0.9 + 0.5, 0, 1)
    cap_edge = np.clip(1 - np.abs(r - cap_r) * RS * 0.7, 0, 1)
    hub_alb = hub_alb * (1 - cap_mask[..., None]) + cap_alb * cap_mask[..., None]
    hub_alb = hub_alb * (1 - 0.55 * cap_edge)[..., None]
    alb = alb * (1 - hub_disc[..., None]) + hub_alb * hub_disc[..., None]

    # --- tape pack, visible through the cut-outs ---
    ripple = 0.9 * np.sin(th * 7 + 1.3) + 0.7 * np.sin(th * 13 + 0.4) + 0.5 * np.sin(th * 3 + 2.1)
    pack_edge = pack_r + 0.32 * ripple
    pack_m = np.clip((pack_edge - r) * RS * 0.9 + 0.5, 0, 1) * (r > 20)
    pline = gaussian_filter1d(r_.standard_normal(int(r.max() * RS * 3) + 8).astype(np.float32), 0.7 * RS)
    pline /= pline.std()
    pn = np.interp(r * RS * 1.5, np.arange(len(pline)), pline)
    pack_col = np.array([62, 40, 28], np.float32) / 255.0
    pack_alb = pack_col * (1 + 0.10 * pn)[..., None]
    pack_alb = pack_alb * (0.55 + 0.45 * smoothstep(40, pack_r, r))[..., None]
    pack_alb = pack_alb + (0.10 * np.exp(-((r - pack_edge) / 0.9) ** 2))[..., None]
    pack_alb = pack_alb * (1 - 0.55 * ao)[..., None]

    # --- compose rotating layer: face over pack ---
    face_a = np.clip(face + hub_disc * (1 - cut_a), 0, 1) * disc
    rgb = alb * face_a[..., None] + pack_alb * (pack_m * cut_a * (1 - face_a))[..., None]
    a_out = np.clip(face_a + pack_m * cut_a * (1 - face_a), 0, 1)
    rgb = rgb / np.maximum(a_out[..., None], 1e-4)

    pre = np.concatenate([rgb * a_out[..., None], a_out[..., None]], axis=-1)
    pre = red(pre, 2)
    a2 = pre[..., 3:4]
    out = np.concatenate([pre[..., :3] / np.maximum(a2, 1e-4), a2], axis=-1)
    return np.clip(out, 0, 1)


def make_reel_overlay():
    """Static highlights drawn on top of the spinning reel (rim + hub only, rotation-invariant)."""
    x, y, r, th = reel_geometry()
    # rim: rolled edge reflects a big soft-box from the upper left
    rim_w = smoothstep(124.0, 129, r) * (1 - smoothstep(144.0, 146.0, r))
    def lobe(ang_deg, width):
        d = np.angle(np.exp(1j * (th - math.radians(ang_deg))))
        return np.exp(-(d / width) ** 2)
    rim_hi = rim_w * (0.85 * lobe(-135, 0.42) + 0.30 * lobe(45, 0.55) + 0.12)
    ridge = np.exp(-((r - 137.0) / 2.6) ** 2)
    rim_hi = rim_hi * (0.35 + 0.65 * ridge)
    rim_dark = rim_w * (0.55 * lobe(35, 0.70)) * (0.5 + 0.5 * (1 - ridge))
    # outermost lip catch-light
    lip = np.exp(-((r - 145.0) / 0.9) ** 2) * (0.5 * lobe(-135, 0.9))
    # hub dome: specular blob + shading
    hubm = 1 - smoothstep(24.0, 26.0, r)
    blob = np.exp(-(((x + 8) ** 2 + (y + 9) ** 2) / 55.0))
    hub_hi = hubm * (0.65 * blob + 0.10)
    hub_dark = hubm * 0.30 * np.exp(-(((x - 9) ** 2 + (y - 10) ** 2) / 140.0))
    hubring = np.exp(-((r - 36.0) / 5.0) ** 2) * (1 - hubm) * (r < 47.5)
    light_a = np.clip(0.80 * rim_hi + 0.5 * lip + 0.75 * hub_hi + 0.10 * hubring * lobe(-135, 0.9), 0, 0.9)
    dark_a = np.clip(0.55 * rim_dark + 0.9 * hub_dark, 0, 0.6)
    total = light_a + dark_a * (1 - light_a)
    color = light_a / np.maximum(total, 1e-4)
    pre = np.concatenate([(color * total)[..., None].repeat(3, -1), total[..., None]], axis=-1)
    pre = red(pre, 2)
    a2 = pre[..., 3:4]
    out = np.concatenate([pre[..., :3] / np.maximum(a2, 1e-4), a2], axis=-1)
    return np.clip(out, 0, 1)


# ----------------------------------------------------------------------------------------------
# Knob filmstrip
# ----------------------------------------------------------------------------------------------
def knob_frame(deg):
    """One lit frame of the bakelite knob with its pointer at 'deg' (-135..135 from straight up)."""
    ks_ = 4                                         # render scale (logical->px), reduced to S=2
    n = KNOB_FRAME * ks_
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    x = (xx - n / 2 + 0.5) / ks_
    y = (yy - n / 2 + 0.5) / ks_
    r = np.hypot(x, y)
    th = np.arctan2(y, x)
    rho = r / KNOB_CAP_R
    phi = math.radians(-90 + deg)
    rel = th - phi

    h = np.zeros_like(r)
    flute = np.where(rho > 0.80, np.cos(26 * rel), 0.0)
    # side wall chamfer with flutes cut into it
    cham = smoothstep(0.80, 1.0, rho)
    h += 11.0 - 8.5 * cham * (1.0 + 0.22 * flute) - 1.4 * cham * np.maximum(-flute, 0)
    # concave dish on the top face
    h += np.where(rho < 0.80, 1.6 * (rho / 0.80) ** 2, 1.6)
    # shallow step to the aluminium insert + dome
    ins = np.clip((0.42 - rho) * 40, 0, 1)
    h += ins * (0.9 + 1.6 * (1 - (rho / 0.42) ** 2))
    h *= (rho < 1.12)
    # pointer inlay
    along = x * math.cos(phi) + y * math.sin(phi)
    perp = -x * math.sin(phi) + y * math.cos(phi)
    pw = 2.6
    pl0, pl1 = 0.50 * KNOB_CAP_R, 0.935 * KNOB_CAP_R
    pm = np.clip((pw - np.abs(perp)) * ks_ * 0.9 + 0.5, 0, 1) * \
         np.clip((along - pl0) * ks_ * 0.9 + 0.5, 0, 1) * np.clip((pl1 - along) * ks_ * 0.9 + 0.5, 0, 1)
    h += pm * 0.5

    alb = np.zeros(r.shape + (3,), np.float32)
    ks = np.zeros_like(r)
    shn = np.full_like(r, 30.0)
    envm = np.zeros_like(r)
    bak = np.array([26, 22, 20], np.float32) / 255.0
    alb[:] = bak
    ks[:] = 0.55
    shn[:] = 50
    envm[:] = 0.04
    # aluminium insert
    insm = np.clip((0.42 - rho) * 60 + 0.5, 0, 1)
    al_c = np.array([205, 205, 201], np.float32) / 255.0
    conc = 1 + 0.06 * np.sin(r * 9.0 + 0.3 * np.sin(r * 2.3))
    alb = alb * (1 - insm[..., None]) + (al_c * conc[..., None]) * insm[..., None]
    ks = ks * (1 - insm) + 0.85 * insm
    shn = shn * (1 - insm) + 70 * insm
    envm = envm * (1 - insm) + 0.90 * insm
    # insert rim groove
    gr = np.exp(-((rho - 0.43) / 0.012) ** 2)
    alb = alb * (1 - 0.6 * gr)[..., None]
    # pointer paint
    cream = np.array([238, 232, 210], np.float32) / 255.0
    alb = alb * (1 - pm[..., None]) + cream * pm[..., None]
    ks = ks * (1 - pm) + 0.30 * pm
    envm = envm * (1 - pm)
    # tiny speckle so it doesn't look CG-clean
    alb = alb * (1 + 0.03 * np.random.default_rng(int(deg * 100) % 1000 + 7).standard_normal(r.shape)[..., None]).astype(np.float32)

    sc = Scene(n, n)
    sc.alb, sc.hgt, sc.ks, sc.shn, sc.env = alb, h.astype(np.float32), ks.astype(np.float32), shn.astype(np.float32), envm.astype(np.float32)
    col = light_pass(sc, ppu=ks_)
    col = np.clip(col, 0, 1)

    cap_a = np.clip((KNOB_CAP_R + 0.6 - r) * ks_ * 0.9 + 0.5, 0, 1)
    # contact shadow on the chrome bezel
    sh = gaussian_filter(np.clip((KNOB_CAP_R + 1.5 - np.hypot(x - 1.6, y - 3.2)) * ks_ * 0.9 + 0.5, 0, 1), 2.6 * ks_)
    sh_a = np.clip(sh * 0.78, 0, 1)
    tot = cap_a + sh_a * (1 - cap_a)
    rgb = col * cap_a[..., None] / np.maximum(tot[..., None], 1e-4)
    pre = np.concatenate([rgb * tot[..., None], tot[..., None]], axis=-1)
    n2 = n // 2
    pre = pre.reshape(n2, 2, n2, 2, 4).mean(axis=(1, 3))
    a2 = pre[..., 3:4]
    return np.concatenate([pre[..., :3] / np.maximum(a2, 1e-4), a2], axis=-1)


def build_knob_strip():
    print("  knob filmstrip (%d frames) ..." % KNOB_FRAMES)
    frames = []
    for i in range(KNOB_FRAMES):
        deg = -KNOB_SWEEP + 2 * KNOB_SWEEP * i / (KNOB_FRAMES - 1)
        frames.append(knob_frame(deg))
    return np.concatenate(frames, axis=0)


# ----------------------------------------------------------------------------------------------
# Power lamp
# ----------------------------------------------------------------------------------------------
def lamp_frame(on):
    ks_ = 4
    n = LAMP_FRAME * ks_
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    x = (xx - n / 2 + 0.5) / ks_
    y = (yy - n / 2 + 0.5) / ks_
    r = np.hypot(x, y)
    jr = LAMP_R
    rho = r / jr
    jewel = np.clip((jr - r) * ks_ * 0.9 + 0.5, 0, 1)

    # faceted dome: radial gradient + facet ripple
    facets = 1 + 0.06 * np.cos(np.arctan2(y, x) * 8) * smoothstep(0.35, 0.9, rho)
    if on:
        core = np.array([255, 244, 214], np.float32) / 255.0
        mid = np.array([255, 128, 38], np.float32) / 255.0
        edge = np.array([196, 34, 12], np.float32) / 255.0
    else:
        core = np.array([96, 22, 18], np.float32) / 255.0
        mid = np.array([66, 12, 10], np.float32) / 255.0
        edge = np.array([34, 6, 5], np.float32) / 255.0
    t1 = smoothstep(0.0, 0.55, rho)[..., None]
    t2 = smoothstep(0.45, 1.0, rho)[..., None]
    col = lerp(lerp(core, mid, t1), edge, t2) * facets[..., None]
    # glass specular highlights
    hl = np.exp(-(((x + 5.2) ** 2 + (y + 6.0) ** 2) / 9.0))
    hl2 = np.exp(-(((x - 4.5) ** 2 + (y - 5.5) ** 2) / 14.0)) * 0.35
    col = col + ((0.55 if on else 0.75) * hl + hl2 * (0.4 if on else 0.6))[..., None]
    rim_dark = np.exp(-((r - jr) / 1.1) ** 2) * 0.35
    col = col * (1 - rim_dark)[..., None]
    col = np.clip(col, 0, 1)

    alpha = jewel
    rgb = col
    if on:
        glow_c = np.array([255, 112, 36], np.float32) / 255.0
        glow_a = np.clip(0.55 * np.exp(-(np.maximum(r - jr, 0) / 7.5) ** 2) +
                         0.22 * np.exp(-(np.maximum(r - jr, 0) / 20.0) ** 2), 0, 1) * (1 - jewel)
        tot = alpha + glow_a * (1 - alpha)
        rgb = (col * alpha[..., None] + glow_c * (glow_a * (1 - alpha))[..., None]) / np.maximum(tot[..., None], 1e-4)
        alpha = tot
    pre = np.concatenate([rgb * alpha[..., None], alpha[..., None]], axis=-1)
    n2 = n // 2
    pre = pre.reshape(n2, 2, n2, 2, 4).mean(axis=(1, 3))
    a2 = pre[..., 3:4]
    return np.clip(np.concatenate([pre[..., :3] / np.maximum(a2, 1e-4), a2], axis=-1), 0, 1)


# ----------------------------------------------------------------------------------------------
# IO
# ----------------------------------------------------------------------------------------------
def save_png(arr, name, optimize=True):
    im = Image.fromarray((np.clip(arr, 0, 1) * 255 + 0.5).astype(np.uint8), "RGBA" if arr.shape[-1] == 4 else "RGB")
    im.save(os.path.join(ASSETS, name), optimize=optimize)
    print("   ", name, im.size, "%.0f KB" % (os.path.getsize(os.path.join(ASSETS, name)) / 1024))


def write_layout_header():
    txt = f"""// Generated by tools/make_assets.py - do not edit by hand.
#pragma once

namespace layout
{{
    constexpr int   windowWidth   = {W};
    constexpr int   windowHeight  = {H};
    constexpr int   assetScale    = {S};

    constexpr int   reelOuter     = {REEL_OUTER};      // flange radius, logical px
    constexpr int   reelLeftX     = {REEL_L[0]};
    constexpr int   reelLeftY     = {REEL_L[1]};
    constexpr int   reelRightX    = {REEL_R[0]};
    constexpr int   reelRightY    = {REEL_R[1]};

    constexpr int   knobFrameSize = {KNOB_FRAME};
    constexpr int   knobFrames    = {KNOB_FRAMES};
    constexpr float knobSweepDeg  = {KNOB_SWEEP}f;
    constexpr int   rateKnobX     = {KNOB_RATE[0]};
    constexpr int   rateKnobY     = {KNOB_RATE[1]};
    constexpr int   depthKnobX    = {KNOB_DEPTH[0]};
    constexpr int   depthKnobY    = {KNOB_DEPTH[1]};

    constexpr int   lampFrameSize = {LAMP_FRAME};
    constexpr int   lampX         = {LAMP_C[0]};
    constexpr int   lampY         = {LAMP_C[1]};
}}
"""
    with open(os.path.join(SOURCE, "GeneratedLayout.h"), "w") as f:
        f.write(txt)
    print("    Source/GeneratedLayout.h")


def preview(bg, reel_l, reel_r, overlay, strip, lamp_on, rate_pos=0.46, depth_pos=0.30, angle=20.0):
    """Flat composite approximating what the plug-in editor draws."""
    canvas = Image.fromarray((bg * 255 + 0.5).astype(np.uint8), "RGB").convert("RGBA")

    def to_img(a):
        return Image.fromarray((np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8), "RGBA")

    for (cx, cy), reel, ang in ((REEL_L, reel_l, angle), (REEL_R, reel_r, angle * 1.4)):
        ri = to_img(reel).rotate(-ang, resample=Image.BICUBIC)
        pos = (int((cx - REEL_OUTER) * S), int((cy - REEL_OUTER) * S))
        canvas.alpha_composite(ri, pos)
        canvas.alpha_composite(to_img(overlay), pos)
    fs = KNOB_FRAME * S
    for (kx, ky), p in ((KNOB_RATE, rate_pos), (KNOB_DEPTH, depth_pos)):
        i = int(round(p * (KNOB_FRAMES - 1)))
        fr = to_img(strip[i * fs:(i + 1) * fs])
        canvas.alpha_composite(fr, (int((kx - KNOB_FRAME / 2) * S), int((ky - KNOB_FRAME / 2) * S)))
    lf = LAMP_FRAME * S
    canvas.alpha_composite(to_img(lamp_on), (int((LAMP_C[0] - LAMP_FRAME / 2) * S), int((LAMP_C[1] - LAMP_FRAME / 2) * S)))
    return canvas.convert("RGB")


def main():
    os.makedirs(ASSETS, exist_ok=True)
    os.makedirs(SOURCE, exist_ok=True)
    print("rendering assets ...")
    bg = build_background()
    Image.fromarray((bg * 255 + 0.5).astype(np.uint8), "RGB").save(
        os.path.join(ASSETS, "background.jpg"), quality=94, subsampling=0, optimize=True)
    print("    background.jpg", "%.0f KB" % (os.path.getsize(os.path.join(ASSETS, "background.jpg")) / 1024))
    print("  reels ...")
    rl = make_reel(PACK_L, 21)
    rr = make_reel(PACK_R, 22)
    ov = make_reel_overlay()
    save_png(rl, "reel_left.png")
    save_png(rr, "reel_right.png")
    save_png(ov, "reel_overlay.png")
    strip = build_knob_strip()
    save_png(strip, "knob_strip.png")
    print("  lamp ...")
    lon, loff = lamp_frame(True), lamp_frame(False)
    save_png(lon, "lamp_on.png")
    save_png(loff, "lamp_off.png")
    write_layout_header()
    if "--preview" in sys.argv:
        pv = preview(bg, rl, rr, ov, strip, lon)
        pv.save(os.path.join(ASSETS, "_preview.png"))
        print("    _preview.png")


if __name__ == "__main__":
    main()
