#!/usr/bin/env python3
"""Draw the pictures of the installer window: a night train in ink and flat colour, and the panel below it.

usage: draw_installer.py FOLDER VERSION

The outlines are traced anew for every frame with a slightly unsteady hand, like the rotoscoped people in the
game, and the frames form a loop. Everything is drawn here; no picture from the game is used.
Places of the controls come from src/installer/resource.h; the pictures have twice the size of the window at 96 dpi.
"""

import math
import random
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tlecn import common, fonts_config  # noqa: E402

OUT, UP = 2, 3
K = OUT * UP
INK = (18, 14, 22)
GOLD, GOLD_DARK, GOLD_LIGHT = (222, 164, 58), (138, 82, 22), (255, 226, 146)
RESOURCE = common.ROOT / 'src/installer/resource.h'
TITLE = ('最后的快车', '黄金版')
SUBTITLE = '简体中文汉化补丁'


def places():
    text = RESOURCE.read_text(encoding='utf-8')
    return {m[1]: tuple(int(v) for v in m[2].split(',')) for m in re.finditer(r'#define R_(\w+) ([\d, ]+)', text)}


def frame_count():
    return int(re.search(r'#define FRAMES (\d+)', RESOURCE.read_text(encoding='utf-8'))[1])


def font(size, weight=900, name=fonts_config.SERIF):
    f = ImageFont.truetype(str(common.VENDOR_DIR / 'fonts' / name), round(size * K))
    f.set_variation_by_axes([weight])
    return f


# ---- shapes

def curve(points, closed=False, n=10):
    """Catmull-Rom curve through the points."""
    p = list(points)
    p = [p[-1]] + p + p[:2] if closed else [p[0]] + p + [p[-1]]
    out = []
    for a, b, c, d in zip(p, p[1:], p[2:], p[3:]):
        for i in range(n):
            t = i / n
            out.append(tuple(0.5 * (2 * b[k] + (c[k] - a[k]) * t + (2 * a[k] - 5 * b[k] + 4 * c[k] - d[k]) * t * t
                                    + (3 * b[k] - a[k] - 3 * c[k] + d[k]) * t ** 3) for k in (0, 1)))
    return out if closed else out + [p[-1]]


def ellipse(cx, cy, rx, ry=None, a0=0.0, a1=math.tau, n=48):
    ry = rx if ry is None else ry
    return [(cx + rx * math.cos(a0 + (a1 - a0) * i / n), cy + ry * math.sin(a0 + (a1 - a0) * i / n)) for i in range(n + (a1 - a0 < math.tau - 1e-6))]


def box(x0, y0, x1, y1, r=0.0):
    if not r:
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    q = math.pi / 2
    out = []
    for cx, cy, a in ((x1 - r, y0 + r, -q), (x1 - r, y1 - r, 0), (x0 + r, y1 - r, q), (x0 + r, y0 + r, 2 * q)):
        out += ellipse(cx, cy, r, r, a, a + q, 6)
    return out


class Sheet:
    def __init__(self, w, h, seed, shake=0.35):
        self.image = Image.new('RGB', (w * K, h * K))
        self.w, self.h, self.rnd, self.shake = w, h, random.Random(seed), shake

    def mask(self, shape):
        m = Image.new('L', self.image.size)
        ImageDraw.Draw(m).polygon([(x * K, y * K) for x, y in shape], fill=255)
        return m

    def fill(self, shape, color, inside=None):
        """Flat colour; `inside` keeps it within another shape."""
        if inside is None:
            ImageDraw.Draw(self.image).polygon([(x * K, y * K) for x, y in shape], fill=color)
        else:
            xs, ys = [p[0] for p in shape], [p[1] for p in shape]
            x0, y0 = max(0, int(min(xs) * K) - 2), max(0, int(min(ys) * K) - 2)
            x1, y1 = min(self.image.width, int(max(xs) * K) + 3), min(self.image.height, int(max(ys) * K) + 3)
            if x0 >= x1 or y0 >= y1:
                return
            a, b = Image.new('L', (x1 - x0, y1 - y0)), Image.new('L', (x1 - x0, y1 - y0))
            for m, s in ((a, shape), (b, inside)):
                ImageDraw.Draw(m).polygon([(x * K - x0, y * K - y0) for x, y in s], fill=255)
            self.image.paste(color, (x0, y0, x1, y1), ImageChops.multiply(a, b))

    def line(self, points, width=1.3, color=INK, closed=False, taper=True):
        """An ink line: unsteady, thicker in the middle than at its ends."""
        pts = list(points) + ([points[0]] if closed else [])
        dense = [pts[0]]
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            n = max(1, int(math.hypot(bx - ax, by - ay) / 0.8))
            dense += [(ax + (bx - ax) * i / n, ay + (by - ay) * i / n) for i in range(1, n + 1)]
        rnd, n = self.rnd, len(dense)
        waves = [(rnd.uniform(0.02, 0.11), rnd.uniform(0, 7), rnd.uniform(0, 7), rnd.uniform(0, 7)) for _ in range(3)]
        d, last = ImageDraw.Draw(self.image), None
        for i, (x, y) in enumerate(dense):
            dx = sum(math.sin(i * f * 0.8 + a) for f, a, _, _ in waves) * self.shake * 0.5
            dy = sum(math.sin(i * f * 0.8 + b) for f, _, b, _ in waves) * self.shake * 0.5
            w = width * (1 + 0.22 * math.sin(i * waves[0][0] * 0.8 + waves[0][3]))
            if taper and not closed and n > 6:
                w *= 0.45 + 0.55 * min(1, 5 * min(i, n - 1 - i) / n)
            now, r = ((x + dx) * K, (y + dy) * K), w * K / 2
            if last:
                d.line([last, now], fill=color, width=max(1, round(2 * r)))
            d.ellipse([now[0] - r, now[1] - r, now[0] + r, now[1] + r], fill=color)
            last = now

    def shape(self, points, color, shade=None, light=None, width=1.3):
        """Flat colour with a shadow and a light area, then the outline. shade and light: (shape, colour)."""
        self.fill(points, color)
        for extra in (shade, light):
            if extra:
                self.fill(extra[0], extra[1], points)
        self.line(points, width, closed=True)

    def finished(self, w=None, h=None):
        return self.image.resize(((w or self.w) * OUT, (h or self.h) * OUT), Image.LANCZOS)


def grain(image, strength, seed):
    """Paper: fine noise and some coarse stains, the same in every frame."""
    rnd = np.random.default_rng(seed)
    a = np.asarray(image, dtype=np.float32)
    h, w = a.shape[:2]
    fine = rnd.normal(0, 1, (h, w))
    fine = (fine + np.roll(fine, 1, 0) + np.roll(fine, 1, 1) + np.roll(fine, (1, 1), (0, 1))) / 2
    coarse = np.asarray(Image.fromarray(rnd.normal(0, 1, (h // 40 + 2, w // 40 + 2)).astype(np.float32)).resize((w, h), Image.BICUBIC))
    return Image.fromarray(np.clip(a * (1 + (fine * 0.9 + coarse * 0.8)[..., None] * strength), 0, 255).astype(np.uint8))


# ---- the scene

NIGHT = [(0, (13, 24, 48)), (70, (18, 38, 66)), (128, (30, 60, 84)), (172, (62, 90, 98)), (206, (128, 118, 92)), (232, (188, 138, 78))]
RAIL = 291


def sky(s):
    d = ImageDraw.Draw(s.image)
    rnd = random.Random(4)
    for y0, color in NIGHT:  # flat bands with a wavy edge, like cut paper
        a = [rnd.uniform(0, 6) for _ in range(3)]
        edge = [(x, y0 + 5 * math.sin(x / 90 + a[0]) + 3 * math.sin(x / 37 + a[1])) for x in range(-4, s.w + 8, 4)] if y0 else [(-4, -4), (s.w + 4, -4)]
        d.polygon([(x * K, y * K) for x, y in edge + [(s.w + 4, s.h), (-4, s.h)]], fill=color)
    mx, my = 706, 66
    for r, c in ((62, (26, 50, 78)), (48, (38, 66, 92))):
        s.fill(ellipse(mx, my, r), c)
    s.fill(ellipse(mx, my, 34), (244, 226, 170))
    s.fill(ellipse(mx + 13, my + 9, 34), (222, 194, 128), ellipse(mx, my, 34))
    s.line(ellipse(mx, my, 34), 1.3, closed=True)
    s.line(ellipse(mx, my, 48, a0=0.5, a1=2.9), 1.0, GOLD_DARK)
    s.line(ellipse(mx, my, 48, a0=3.7, a1=6.0), 1.0, GOLD_DARK)
    for _ in range(46):
        x, y, r = rnd.uniform(6, s.w - 6), rnd.uniform(6, 128), rnd.uniform(0.5, 1.2)
        if math.hypot(x - mx, y - my) > 70:
            s.fill([(x, y - 2.6 * r), (x + r * 0.7, y), (x, y + 2.6 * r), (x - r * 0.7, y)], (236, 220, 170))


def land(s):
    hills = curve([(-20, 224), (60, 206), (150, 216), (250, 196), (350, 212), (470, 200), (590, 214), (690, 196), (780, 206), (850, 198)])
    s.fill(hills + [(850, 340), (-20, 340)], (58, 66, 70))
    s.line(hills, 1.2, taper=False)
    near = curve([(-20, 246), (120, 236), (300, 244), (520, 234), (700, 240), (850, 230)])
    s.fill(near + [(850, 340), (-20, 340)], (36, 46, 48))
    s.line(near, 1.2, taper=False)
    # a village with a few lights
    for x, w, h in ((772, 12, 9), (786, 9, 12), (797, 13, 8), (760, 8, 7)):
        y = 233
        s.fill([(x, y), (x, y - h), (x + w / 2, y - h - 6), (x + w, y - h), (x + w, y)], (28, 32, 38))
        s.fill(box(x + w / 2 - 1.4, y - h + 1, x + w / 2 + 1.4, y - h + 5), (250, 204, 96))
    s.fill([(806, 233), (806, 216), (809, 200), (812, 216), (812, 233)], (28, 32, 38))


def poles(s, t):
    for i in range(-1, 4):
        x = i * 273 + 200 - t * 273
        s.line([(x, 300), (x, 130)], 3.2, taper=False)
        for y in (140, 151):
            s.line([(x - 13, y), (x + 13, y)], 2.2, taper=False)
        for y, dx in ((138, -11), (138, 11), (149, -11), (149, 11)):
            s.line(curve([(x + dx, y), (x + dx + 136, y + 15), (x + dx + 273, y)]), 0.7, taper=False)


def smoke(s, t):
    """Puffs that grow older; each takes the place of the next one when the loop ends."""
    puffs = []
    for i in range(23):
        age = i + t
        x = 716 - 36 * age - 8 * math.sin(age * 0.9)
        y = 146 - 9 * (1 - math.exp(-age / 1.6)) + 2.5 * math.sin(age * 1.1)
        r = 8 + 17 * (1 - math.exp(-age / 4.2))
        puffs.append((x, y, r, age))
    outlines = []
    for x, y, r, age in reversed(puffs):
        lobes = 8
        o = []
        for j in range(lobes):
            a0 = math.tau * j / lobes + age * 0.22
            for k in range(8):
                a = a0 + math.tau / lobes * k / 8
                rr = r * (0.86 + 0.17 * math.sin(math.pi * k / 8) + 0.05 * math.sin(j * 2.3))
                o.append((x + 1.22 * rr * math.cos(a), y + 0.92 * rr * math.sin(a)))
        outlines.append((x, y, r, o))
    for x, y, r, o in outlines:
        s.fill(o, INK)
        s.line(o, 2.4, closed=True)
    for x, y, r, o in outlines:
        s.fill(o, (146, 142, 134))
    for x, y, r, o in outlines:
        s.fill(ellipse(x + r * 0.12, y - r * 0.24, r * 0.98, r * 0.62), (206, 196, 174), o)
    for x, y, r, o in outlines:  # light of the moon from above, curls below
        s.fill(ellipse(x + r * 0.2, y - r * 0.42, r * 0.7, r * 0.34), (238, 228, 200), o)
        s.line(ellipse(x + r * 0.1, y + r * 0.05, r * 0.52, r * 0.4, 0.4, 2.5, 14), 0.9, (74, 68, 70))
    # the glow of the fire on the first puffs
    x, y, r, o = outlines[-1]
    s.fill(ellipse(x, y + r * 0.6, r, r * 0.6), (232, 142, 66), o)


def wheel(s, x, y, r, angle, spokes, color=(122, 26, 26)):
    s.shape(ellipse(x, y, r, n=40), (38, 34, 42), width=1.5)
    s.fill(ellipse(x, y, r * 0.84), (24, 22, 30))
    for i in range(spokes):
        a = angle + math.tau * i / spokes
        s.line([(x, y), (x + r * 0.84 * math.cos(a), y + r * 0.84 * math.sin(a))], 2.1 if r > 18 else 1.5, color, taper=False)
    s.line(ellipse(x, y, r * 0.86), 1.5, color, closed=True)
    s.fill(ellipse(x, y, r * 0.2), (196, 146, 60))
    s.line(ellipse(x, y, r * 0.2), 0.9, closed=True)


def passenger(s, kind, x, y, frame):
    """Head and shoulders behind a window; x is the middle, y the lower edge."""
    skin, dark = (232, 178, 128), (196, 128, 84)
    if kind == 'cap':       # a young man who looks out, in a green coat
        body = curve([(x - 14, y), (x - 12, y - 9), (x - 4, y - 14), (x + 5, y - 14), (x + 12, y - 8), (x + 14, y)])
        s.shape(body, (96, 104, 38), ([(x + 2, y), (x + 4, y - 16), (x + 20, y - 16), (x + 20, y)], (66, 74, 28)), width=1)
        s.fill([(x - 4, y - 14), (x + 1, y - 4), (x + 5, y - 14)], (240, 232, 210))
        s.line([(x + 1, y - 12), (x + 1, y - 4)], 1.8, (166, 24, 28))
        head = curve([(x - 6, y - 26), (x - 6, y - 19), (x - 2, y - 13), (x + 3, y - 13), (x + 7, y - 19), (x + 7, y - 27), (x, y - 31)], True, 5)
        s.shape(head, skin, (ellipse(x - 6, y - 20, 5, 12), dark), width=1)
        s.shape(curve([(x - 8, y - 24), (x - 8, y - 31), (x, y - 35), (x + 8, y - 32), (x + 8, y - 26), (x + 2, y - 28), (x - 4, y - 28)], True, 5), (176, 88, 34), width=1)
        for ex in (-2.6, 3.2):
            s.line([(x + ex - 1.8, y - 24.6), (x + ex + 1.6, y - 24.4)], 1.0)
            s.fill(ellipse(x + ex, y - 22.2, 1.5, 1.1), (246, 240, 224))
            s.fill(ellipse(x + ex + 0.5, y - 22.2, 0.8, 1.1), INK)
        s.line([(x, y - 16), (x + 4, y - 16)], 0.8)
    elif kind in ('lady', 'dame'):  # a lady with a wide hat, seen from the side
        gown, fold, hat = ((24, 108, 112), (14, 74, 80), (16, 80, 88)) if kind == 'lady' else ((122, 40, 84), (82, 24, 60), (84, 30, 66))
        body = curve([(x - 11, y), (x - 9, y - 8), (x - 3, y - 12), (x + 4, y - 12), (x + 10, y - 7), (x + 12, y)])
        s.shape(body, gown, ([(x - 14, y), (x - 14, y - 16), (x - 2, y - 14), (x - 4, y)], fold), width=1)
        s.fill([(x - 3, y - 11), (x + 1, y - 5), (x + 5, y - 11), (x + 4, y - 16), (x - 1, y - 16)], skin)
        head = curve([(x - 4, y - 26), (x - 4, y - 17), (x + 1, y - 13), (x + 6, y - 16), (x + 8, y - 20.5), (x + 6, y - 23), (x + 5, y - 28)], True, 5)
        s.shape(head, (244, 206, 168), width=0.9)
        s.fill(curve([(x - 7, y - 26), (x - 7, y - 16), (x - 2, y - 15), (x - 1, y - 24)], True, 5), (96, 34, 22))
        s.shape(curve([(x - 17, y - 25), (x - 6, y - 30), (x - 4, y - 37), (x + 6, y - 37), (x + 8, y - 30), (x + 17, y - 27), (x + 4, y - 26)], True, 6), hat, width=1)
        s.fill([(x + 3.4, y - 17.2), (x + 6.6, y - 17.4), (x + 5, y - 15.8)], (178, 22, 30))
        s.line([(x + 2.6, y - 23.4), (x + 6, y - 23)], 0.9)
        s.fill(ellipse(x + 4.4, y - 21.2, 0.9, 1.2), INK)
    elif kind == 'gent':    # a stout gentleman with a beard and glasses
        body = curve([(x - 16, y), (x - 14, y - 9), (x - 6, y - 14), (x + 6, y - 14), (x + 14, y - 9), (x + 16, y)])
        s.shape(body, (52, 40, 44), ([(x + 3, y), (x + 5, y - 16), (x + 20, y - 16), (x + 20, y)], (32, 24, 30)), width=1)
        s.fill([(x - 4, y - 14), (x, y - 3), (x + 4, y - 14)], (240, 232, 210))
        s.shape(ellipse(x, y - 22, 7.4, 9.4), skin, (ellipse(x + 7, y - 20, 5, 11), dark), width=1)
        s.fill(curve([(x - 6, y - 19), (x, y - 20), (x + 6, y - 19), (x + 4, y - 12), (x, y - 9), (x - 4, y - 12)], True, 5), (70, 46, 34))
        for dx in (-3, 3):
            s.line(ellipse(x + dx, y - 24, 2.3, n=12), 0.8, closed=True)
            s.fill(ellipse(x + dx + 0.3, y - 23.8, 0.8), INK)
        s.fill(ellipse(x, y - 29.6, 4, 1.2), (246, 206, 160))
    elif kind == 'waiter':  # a waiter who walks along with a tray
        sway = 1.2 * math.sin(frame * math.tau)
        x += sway - 6
        s.shape(curve([(x - 9, y), (x - 8, y - 11), (x - 2, y - 14), (x + 4, y - 14), (x + 8, y - 10), (x + 9, y)]), (240, 232, 212),
                ([(x - 12, y), (x - 12, y - 18), (x - 3, y - 16), (x - 3, y)], (196, 186, 170)), width=1)
        s.shape(ellipse(x + 1, y - 21, 5.4, 7), skin, width=0.9)
        s.fill(curve([(x - 5, y - 21), (x - 4, y - 28), (x + 3, y - 29), (x + 6, y - 25), (x, y - 25)], True, 5), INK)
        s.line([(x + 7, y - 9), (x + 13, y - 17)], 3, (240, 232, 212))
        s.line([(x + 6, y - 19), (x + 20, y - 19)], 1.7, (206, 206, 200))
        s.shape(box(x + 10, y - 26, x + 13, y - 19.5), (30, 84, 50), width=0.8)


def coach(s, x0, x1, t, people):
    top, floor = 184, 268
    for x in (x0 + 34, x0 + 60, x1 - 60, x1 - 34):
        wheel(s, x, RAIL - 12, 12, t * math.tau, 6, (92, 84, 88))
    s.shape(box(x0 + 16, 270, x1 - 16, 277), (34, 30, 38), width=1.2)
    roof = [(x0 - 3, top), (x0 + 3, top - 10), (x0 + 22, top - 13), (x0 + 30, top - 21), (x1 - 30, top - 21), (x1 - 22, top - 13), (x1 - 3, top - 10), (x1 + 3, top)]
    s.shape(roof, (74, 80, 92), (box(x0, top - 7, x1, top + 2), (48, 52, 66)), (box(x0 + 34, top - 21, x1 - 34, top - 17.5), (120, 128, 136)))
    s.line([(x0 + 24, top - 12), (x1 - 24, top - 12)], 1)
    for i in range(int((x1 - x0 - 70) / 21)):
        s.fill(box(x0 + 40 + i * 21, top - 17.4, x0 + 52 + i * 21, top - 13.6), (240, 184, 84))
    s.shape(box(x0, top, x1, floor), (26, 52, 112), (box(x0, 252, x1, floor), (16, 32, 76)), (box(x0, top + 3, x1, top + 7), (66, 98, 158)), 1.5)
    s.line([(x0 + 3, top + 10), (x1 - 3, top + 10)], 1.4, GOLD)
    s.line([(x0 + 3, 243), (x1 - 3, 243)], 1.4, GOLD)
    s.line([(x0 + 3, 263), (x1 - 3, 263)], 1.1, GOLD)
    step = (x1 - x0 - 16) / len(people)
    for i, who in enumerate(people):
        a = x0 + 8 + i * step + 4
        b = a + step - 8
        frame = box(a, top + 14, b, 240, 4)
        s.fill(frame, (252, 206, 104))
        s.fill(box(a, top + 14, b, top + 26), (255, 232, 158), frame)
        s.fill(box(a, 231, b, 241), (222, 150, 62), frame)
        if who:
            keep = s.image.copy()
            passenger(s, who, (a + b) / 2 + 1, 241, t)
            m = s.mask(frame)
            s.image = Image.composite(s.image, keep, m)
        for side in (1, -1):  # curtains
            e = a if side > 0 else b
            s.fill(curve([(e - side, top + 13), (e + side * 11, top + 13), (e + side * 6, top + 28), (e + side * 3, 241), (e - side, 241)], True, 5), (142, 28, 34), frame)
            s.line(curve([(e + side * 11, top + 14), (e + side * 6, top + 28), (e + side * 3, 240)]), 0.9)
        s.line(frame, 1.5, closed=True)
        s.line(box(a - 2, top + 12, b + 2, 242, 5), 0.8, GOLD, closed=True)


def engine(s, t):
    angle = t * math.tau
    steel, dark, light = (38, 60, 66), (20, 32, 40), (92, 128, 128)
    # tender
    for x in (402, 434, 466):
        wheel(s, x, RAIL - 13, 13, angle * 2, 6)
    s.shape(curve([(390, 214), (402, 202), (420, 206), (438, 198), (456, 205), (472, 200), (484, 212)], n=4), (22, 20, 26))
    s.shape(box(386, 212, 486, 268), steel, (box(386, 246, 486, 270), dark), (box(386, 214, 486, 219), light), 1.6)
    s.line(box(394, 224, 478, 258, 5), 1.2, GOLD, closed=True)
    # frame, small wheels, boiler
    s.fill(box(486, 252, 748, 268), (20, 18, 26))
    for x in (690, 726):
        wheel(s, x, RAIL - 12, 12, angle * 2, 6)
    barrel = box(540, 190, 738, 244, 4)
    s.shape(barrel, steel, (box(536, 224, 740, 246), dark), (box(536, 196, 740, 203), light), 1.7)
    s.fill(box(536, 192, 740, 194), (190, 206, 190), barrel)  # the edge of the moonlight
    for x in (572, 612, 652, 694):
        s.line([(x, 191), (x, 243)], 2.2, GOLD_DARK, taper=False)
        s.line([(x - 0.6, 191), (x - 0.6, 230)], 0.9, GOLD_LIGHT, taper=False)
    for i in range(12):  # hatching in the shadow
        x = 556 + i * 15
        s.line([(x, 240), (x + 7, 229)], 0.8)
    s.shape([(738, 193), (747, 198), (750, 217), (747, 237), (738, 242)], (60, 84, 88), width=1.5)
    s.shape(box(749, 211, 753, 222, 1.5), GOLD, width=1)
    # chimney, domes, bell
    s.shape([(708, 191), (711, 168), (706, 160), (732, 160), (727, 168), (730, 191)], dark, None, (box(713, 166, 717, 192), light), 1.6)
    s.shape(box(704, 156, 734, 162, 2), GOLD, (box(704, 159.5, 734, 163), GOLD_DARK), width=1.3)
    for x, r, c in ((632, 15, GOLD), (592, 12, steel)):
        dome = [(x - r - 3, 192), (x - r, 184)] + ellipse(x, 181, r, 11, math.pi, math.tau, 14) + [(x + r, 184), (x + r + 3, 192)]
        s.shape(dome, c, ([(x + 3, 192), (x + 5, 166), (x + 24, 166), (x + 24, 192)], GOLD_DARK if c == GOLD else dark),
                (ellipse(x - r * 0.45, 178, 2.6, 5), GOLD_LIGHT if c == GOLD else light), 1.5)
    s.line([(664, 190), (664, 180), (672, 180), (672, 190)], 1.3, GOLD)
    s.shape(curve([(664.6, 188), (666, 182), (668, 180.6), (670, 182), (671.4, 188)], True, 4), GOLD, width=0.9)
    # cab with the glow of the fire and the driver
    cab = [(486, 186), (542, 186), (542, 250), (548, 262), (486, 262)]
    s.shape(cab, steel, ([(486, 236), (550, 236), (550, 264), (486, 264)], dark), width=1.6)
    window = box(497, 195, 531, 222, 3)
    s.fill(window, (250, 150, 58) if int(t * 12) % 3 else (255, 176, 78))
    s.fill(box(497, 212, 531, 223), (226, 96, 38), window)
    s.fill(curve([(505, 223), (507, 212), (512, 209), (510, 203), (514, 199), (519, 200), (520, 205), (518, 209), (524, 213), (526, 223)], True, 5), (34, 22, 28), window)
    s.line([(509, 201.6), (523, 201)], 2.2, (34, 22, 28))
    s.line(window, 1.6, closed=True)
    s.line(box(493, 229, 535, 251, 3), 1.1, GOLD, closed=True)
    s.shape([(478, 187), (481, 180), (505, 175), (530, 175), (547, 180), (550, 187)], (74, 80, 92), (box(476, 184, 552, 189), (48, 52, 66)), width=1.6)
    # running board, cylinder
    s.shape(box(542, 244, 744, 249), (122, 26, 26), width=1.3)
    for x in (570, 622, 674):
        wheel(s, x - 4, RAIL - 24, 24, angle, 12)
    s.shape(box(700, 251, 736, 269, 3), steel, (box(700, 261, 736, 270), dark), (box(703, 253, 733, 255.5), light), 1.5)
    s.line([(708, 251), (708, 269)], 1.1, GOLD)
    s.line([(728, 251), (728, 269)], 1.1, GOLD)
    # rods
    px, py = 11 * math.cos(angle), 11 * math.sin(angle)
    pins = [(x - 4 + px, RAIL - 24 + py) for x in (570, 622, 674)]
    cross = (690 + px * 0.95 - 4, 260)
    for a, b, w in ((pins[0], pins[2], 4.4), (pins[1], cross, 3.8), (cross, (704, 260), 2.6)):
        s.line([a, b], w + 1.8, taper=False)
        s.line([a, b], w, (190, 196, 190), taper=False)
    for p in pins + [cross]:
        s.shape(ellipse(*p, 3.2, n=14), GOLD, width=1)
    # buffer beam, cowcatcher rail, lamp
    s.shape(box(744, 247, 752, 269), (150, 30, 30), width=1.4)
    s.shape(box(752, 254, 760, 260), (60, 62, 72), width=1.2)
    s.shape(box(759, 250, 762, 264, 1), (90, 92, 100), width=1.2)
    s.shape(box(741, 176, 754, 191, 3), GOLD, (box(741, 185, 754, 192), GOLD_DARK), width=1.3)
    s.shape(ellipse(754, 183.5, 3, 5.6), (255, 248, 206), width=1.1)


def beam(s):
    """The light of the lamp, as two flat transparent wedges."""
    layer = Image.new('L', s.image.size)
    d = ImageDraw.Draw(layer)
    d.polygon([(x * K, y * K) for x, y in ((755, 181), (840, 150), (840, 262), (755, 187))], fill=54)
    d.polygon([(x * K, y * K) for x, y in ((755, 182), (840, 172), (840, 226), (755, 186))], fill=104)
    s.image.paste((255, 226, 142), (0, 0), layer)


def ground(s, t):
    s.fill([(-4, 288), (s.w + 4, 288), (s.w + 4, 334), (-4, 334)], (66, 54, 46))
    s.fill(curve([(-10, 312), (200, 306), (420, 313), (640, 306), (840, 312)]) + [(840, 334), (-10, 334)], (38, 34, 34))
    for i in range(-1, 32):
        x = i * 27.3 - t * 27.3 * 5 % 27.3
        s.fill([(x, 295), (x + 14, 295), (x + 12, 299), (x - 3, 299)], (32, 24, 24))
    s.line([(-4, RAIL + 2), (s.w + 4, RAIL + 2)], 3.4, taper=False)
    s.line([(-4, RAIL + 1.2), (s.w + 4, RAIL + 1.2)], 1.1, (208, 196, 164), taper=False)
    rnd = random.Random(12)
    for _ in range(46):  # stones and grass that rush by
        x, y, n = rnd.uniform(0, 410), rnd.uniform(303, 326), rnd.uniform(14, 44)
        for i in range(-1, 3):
            a = x + i * 410 - t * 410
            s.line([(a, y), (a + n, y + 0.6)], 1.0 + (y - 300) / 22, (92, 76, 58) if y < 314 else (20, 18, 22))


def lettering(s):
    """Title in the upper left corner: gold with an ink outline and a hard shadow."""
    big, small, sub = font(54), font(33), font(17, 700)
    x, y = 32, 12
    size = s.image.size
    ink, face = Image.new('L', size), Image.new('L', size)
    di, df = ImageDraw.Draw(ink), ImageDraw.Draw(face)
    edition = big.getlength(TITLE[0]) / K + x + 12
    for text, f, at in ((TITLE[0], big, (x, y)), (TITLE[1], small, (edition, y + 25))):
        p = (at[0] * K, at[1] * K)
        di.text(p, text, 255, f, stroke_width=round(3.2 * K))
        di.text((p[0] + 3 * K, p[1] + 3.4 * K), text, 255, f, stroke_width=round(3 * K))
        df.text(p, text, 255, f)
    s.image.paste(INK, (0, 0), ink)
    s.image.paste(GOLD, (0, 0), face)
    upper = Image.new('L', size)
    ImageDraw.Draw(upper).polygon([(px * K, py * K) for px, py in curve([(0, 57), (90, 53), (180, 58), (300, 53), (420, 57), (520, 54)])] + [(520 * K, 0), (0, 0)], fill=255)
    s.image.paste(GOLD_LIGHT, (0, 0), ImageChops.multiply(face, upper))
    # the second line with a stretch of track on both sides
    tx, ty = x + 62, y + 78
    d = ImageDraw.Draw(s.image)
    widths = [sub.getlength(c) / K + 7 for c in SUBTITLE]
    cx = tx
    for c, w in zip(SUBTITLE, widths):
        d.text((cx * K, ty * K), c, (250, 232, 184), sub, stroke_width=round(2 * K), stroke_fill=INK)
        cx += w
    for a, b in ((x + 2, tx - 10), (cx + 3, cx + 122)):
        for yy in (ty + 9, ty + 16):
            s.line([(a, yy), (b, yy)], 3.2)
        for i in range(int((b - a) / 7) + 1):
            s.line([(a + 1 + i * 7, ty + 6), (a + 1 + i * 7, ty + 19)], 3.2)
        for yy in (ty + 9, ty + 16):
            s.line([(a, yy), (b, yy)], 1.2, GOLD)
        for i in range(int((b - a) / 7) + 1):
            s.line([(a + 1 + i * 7, ty + 6), (a + 1 + i * 7, ty + 19)], 1.2, GOLD)


def scene(job):
    folder, i, count = job
    t = i / count
    p = places()['SCENE']
    s = Sheet(p[2], p[3], 100 + i // 2)  # each tracing is kept for two frames
    sky(s)
    land(s)
    poles(s, t)
    ground(s, t)
    coach(s, -70, 100, t, ['gent', None, 'dame'])
    s.line([(98, 262), (116, 262)], 4)
    coach(s, 114, 374, t, ['lady', 'cap', 'waiter', 'gent', None])
    s.line([(372, 262), (388, 262)], 4)
    engine(s, t)
    beam(s)
    smoke(s, t)
    lettering(s)
    grain(s.finished(), 0.035, 1).save(Path(folder) / f'frame{i}.jpg', quality=88, subsampling=0, optimize=True)


# ---- the panel

def corner(s, x, y, sx, sy):
    """A whiplash curve as on posters around 1900."""
    at = lambda pts: [(x + sx * a * 0.62, y + sy * b * 0.62) for a, b in pts]  # noqa: E731
    for width, color in ((3.6, INK), (1.7, GOLD)):
        s.rnd.seed(5)
        s.line(at(curve([(6, 74), (6, 40), (12, 20), (28, 9), (52, 6), (86, 6)])), width, color)
        s.line(at(curve([(6, 52), (13, 34), (27, 25), (37, 30), (34, 40), (25, 38), (27, 32)])), width, color)
        s.line(at(curve([(56, 6), (42, 13), (36, 24), (43, 32), (51, 27), (47, 20)])), width, color)
    s.shape(at(curve([(13, 13), (22, 10), (24, 20), (15, 23)], True, 5)), (150, 28, 34), width=1)


def panel(folder, version):
    p = places()
    _, _, w, h = p['WINDOW']
    top = p['SCENE'][3]
    s = Sheet(w, h, 9, 0.3)
    s.fill(box(0, 0, w, h), (52, 10, 14))
    # dark leather that gets lighter towards the middle, in flat steps
    for i, c in enumerate(((60, 12, 16), (68, 14, 18), (76, 16, 20))):
        s.fill(curve([(x * w / 2 + w / 2, top + (h - top) / 2 + y * (h - top) / 2)
                      for x, y in ellipse(0, 0, 1.02 - i * 0.1, 0.94 - i * 0.14, n=18)], True, 6), c)
    s.fill(box(0, top - 2, w, top + 7), INK)
    s.fill(box(0, top, w, top + 5), GOLD)
    s.fill(box(0, top + 3, w, top + 5), GOLD_DARK)
    s.line([(0, top - 1), (w, top - 1)], 1.6, taper=False)
    s.line([(0, top + 6), (w, top + 6)], 1.6, taper=False)
    for sx, x in ((1, 4), (-1, w - 4)):
        corner(s, x, top + 8, sx, 1)
        corner(s, x, h - 3, sx, -1)
    # the folder on a paper label
    x, y, fw, fh = p['FOLDER']
    label = box(x - 12, y - 7, x + fw + 12, y + fh + 7)
    s.fill([(a + 3, b + 3) for a, b in label], (24, 6, 10))
    s.shape(label, (240, 226, 190), width=1.6)
    s.line(box(x - 8.5, y - 3.5, x + fw + 8.5, y + fh + 3.5), 0.7, (168, 128, 72), closed=True)
    d = ImageDraw.Draw(s.image)
    d.text(((x - 24) * K, (y + fh / 2) * K), '游戏目录', GOLD_LIGHT, font(17, 700), anchor='rm', stroke_width=round(1.2 * K), stroke_fill=INK)
    d.text((60 * K, (p['CLOSE'][1] + p['CLOSE'][3] / 2) * K), f'版本 {version}', (196, 150, 92), font(13, 600), anchor='lm')
    image = grain(s.finished(), 0.035, 2)
    paper = tuple(np.asarray(image.crop((x * OUT, y * OUT, (x + fw) * OUT, (y + fh) * OUT))).reshape(-1, 3).mean(0).round().astype(int))
    ImageDraw.Draw(image).rectangle((x * OUT, y * OUT, (x + fw) * OUT, (y + fh) * OUT), fill=paper)  # one colour behind the text box
    image.save(Path(folder) / 'panel.png', optimize=True)
    return paper


def icon(folder):
    """The front of the engine at night."""
    s = Sheet(64, 64, 3, 0.2)
    s.image.paste((13, 24, 48), (0, 0, 64 * K, 64 * K))
    s.fill(ellipse(48, 14, 9), (244, 226, 170))
    s.fill(box(0, 54, 64, 64), (66, 54, 46))
    s.shape([(24, 14), (25, 6), (39, 6), (40, 14)], (20, 32, 40), width=2)
    s.shape(ellipse(32, 31, 19), (38, 60, 66), (ellipse(38, 40, 19), (20, 32, 40)), width=2.4)
    s.line(ellipse(32, 31, 14), 2.2, GOLD, closed=True)
    s.shape(ellipse(32, 31, 7), (255, 240, 180), width=2)
    s.shape(box(9, 48, 55, 56), (150, 30, 30), width=2)
    for x in (18, 46):
        s.shape(ellipse(x, 52, 4.5), GOLD, width=1.6)
    image = s.image.resize((256, 256), Image.LANCZOS).convert('RGBA')
    m = Image.new('L', (64 * K, 64 * K))
    ImageDraw.Draw(m).rounded_rectangle((0, 0, 64 * K - 1, 64 * K - 1), 12 * K, fill=255)
    image.putalpha(m.resize((256, 256), Image.LANCZOS))
    image.save(Path(folder) / 'app.ico', sizes=[(n, n) for n in (16, 20, 24, 32, 48, 64, 128, 256)])


def draw_all(folder, version):
    count = frame_count()
    with ProcessPoolExecutor(6) as pool:
        list(pool.map(scene, [(str(folder), i, count) for i in range(count)]))
    paper = panel(folder, version)
    icon(folder)
    (Path(folder) / 'frames.rc').write_text(''.join(f'{120 + i} RCDATA "frame{i}.jpg"\n' for i in range(count)), encoding='ascii')
    (Path(folder) / 'paper.h').write_text(f'#define PAPER RGB({paper[0]}, {paper[1]}, {paper[2]})\n', encoding='ascii')


if __name__ == '__main__':
    draw_all(Path(sys.argv[1]), sys.argv[2])
