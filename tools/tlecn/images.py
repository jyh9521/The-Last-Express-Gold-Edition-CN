"""Regenerate menu title and button images with Chinese lettering.

Inputs are the original images (for size, background and colour sampling) and the
catalog entries in locales/zh-CN/catalog/images.json. Text is drawn with Noto Serif SC.
"""

import io
import json

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from . import common

SERIF = 'NotoSerifSC[wght].ttf'

# image path -> (kind, English lettering, context); the catalog ID is 'image:<path>'
IMAGES = {
    'res/menus/main/title_select.png': ('title', 'Select Game', 'save-slot screen title'),
    'res/menus/settings/title_options.png': ('title', 'Settings', 'settings screen title'),
    'res/menus/ingame/title_bonus.png': ('title', 'Bonus', 'bonus screen title'),
    'res/menus/ingame/continue.png': ('button', 'Continue', 'in-game menu button, enabled'),
    'res/menus/ingame/continue_off.png': ('button', 'Continue', 'in-game menu button, disabled'),
    'res/menus/ingame/quit.png': ('button', 'Menu', 'in-game menu button (returns to main menu), enabled'),
    'res/menus/ingame/quit_off.png': ('button', 'Menu', 'in-game menu button, disabled'),
    'res/menus/ingame/replay.png': ('button', 'Replay', 'in-game menu button, enabled'),
    'res/menus/ingame/replay_off.png': ('button', 'Replay', 'in-game menu button, disabled'),
}


def font(size, weight):
    f = ImageFont.truetype(str(common.VENDOR_DIR / 'fonts' / SERIF), size)
    f.set_variation_by_axes([weight])
    return f


def fit_font(text, max_w, max_h, weight, start):
    size = start
    while size > 8:
        f = font(size, weight)
        l, t, r, b = f.getbbox(text, anchor='mm')
        if r - l <= max_w and b - t <= max_h:
            return f
        size -= 1
    return font(8, weight)


def text_mask(size, text, f, spacing=0):
    w, h = size
    m = Image.new('L', (w, h), 0)
    d = ImageDraw.Draw(m)
    if spacing:
        widths = [f.getlength(c) for c in text]
        total = sum(widths) + spacing * (len(text) - 1)
        x = (w - total) / 2
        for c, cw in zip(text, widths):
            d.text((x + cw / 2, h / 2), c, font=f, fill=255, anchor='mm')
            x += cw + spacing
    else:
        d.text((w / 2, h / 2), text, font=f, fill=255, anchor='mm')
    return m


def gradient(size, stops):
    """Vertical gradient image from [(pos 0..1, (r, g, b))] stops, over the mask height."""
    w, h = size
    img = Image.new('RGBA', (w, h))
    px = img.load()
    for y in range(h):
        p = y / max(1, h - 1)
        for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
            if p0 <= p <= p1:
                t = (p - p0) / max(1e-6, p1 - p0)
                col = tuple(round(a + (b - a) * t) for a, b in zip(c0, c1))
                break
        for x in range(w):
            px[x, y] = col + (255,)
    return img


def make_title(orig, text):
    """Transparent title: orange/cream gradient lettering with a dark glow."""
    w, h = orig.size
    f = fit_font(text, w * 0.86, h * 0.62, 900, int(h * 0.62))
    spacing = max(2, f.size // 10)
    mask = text_mask((w, h), text, f, spacing)
    bbox = mask.getbbox()
    top, bottom = (bbox[1], bbox[3]) if bbox else (0, h)
    grad = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    g = gradient((w, bottom - top), [(0, (255, 160, 0)), (0.45, (255, 246, 214)),
                                      (0.62, (255, 236, 190)), (1, (255, 150, 0))])
    grad.paste(g, (0, top))
    glow = mask.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(4))
    shadow = Image.new('RGBA', (w, h), (20, 8, 0, 0))
    shadow.putalpha(glow.point(lambda v: int(v * 0.85)))
    edge = Image.new('RGBA', (w, h), (110, 50, 0, 0))
    edge.putalpha(mask.filter(ImageFilter.MaxFilter(3)))
    face = grad.copy()
    face.putalpha(mask)
    res = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    res.alpha_composite(shadow)
    res.alpha_composite(edge)
    res.alpha_composite(face)
    return res


def lum(p):
    return 0.299 * p[0] + 0.587 * p[1] + 0.114 * p[2]


def inpaint(img, mask, iterations=400):
    """Fill masked pixels by repeated neighbour averaging (smooth backgrounds only)."""
    w, h = img.size
    src = img.load()
    m = mask.load()
    data = [[list(src[x, y]) for x in range(w)] for y in range(h)]
    todo = [(x, y) for y in range(h) for x in range(w) if m[x, y]]
    for x, y in todo:
        data[y][x] = [0, 0, 0, data[y][x][3]]
    known = [[not m[x, y] for x in range(w)] for y in range(h)]
    for _ in range(iterations):
        for x, y in todo:
            acc, n = [0, 0, 0], 0
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = x + dx, y + dy
                if 0 <= nx < w and 0 <= ny < h and (known[ny][nx] or m[nx, ny]):
                    if not known[ny][nx] and data[ny][nx][:3] == [0, 0, 0]:
                        continue
                    for i in range(3):
                        acc[i] += data[ny][nx][i]
                    n += 1
            if n:
                data[y][x][:3] = [a / n for a in acc]
    out = img.copy()
    po = out.load()
    for x, y in todo:
        po[x, y] = tuple(int(round(v)) for v in data[y][x][:3]) + (src[x, y][3],)
    return out


def make_button(orig, text):
    """Remove the English lettering from a button and draw Chinese in its colour."""
    img = orig.convert('RGBA')
    w, h = img.size
    px = img.load()
    alpha = img.getchannel('A')
    body = alpha.point(lambda v: 255 if v == 255 else 0).filter(ImageFilter.MinFilter(17))
    bb = body.getbbox()
    vals = sorted(lum(px[x, y]) for y in range(bb[1], bb[3]) for x in range(bb[0], bb[2]))
    bg = vals[len(vals) // 2]
    mask = Image.new('L', (w, h), 0)
    mp = mask.load()
    bm = body.load()
    bright = []
    for y in range(h):
        for x in range(w):
            if bm[x, y] and lum(px[x, y]) > bg + 18:
                mp[x, y] = 255
                bright.append(px[x, y])
    tb = mask.getbbox()
    mask = mask.filter(ImageFilter.MaxFilter(7))
    mask = ImageChops.multiply(mask, body)
    clean = inpaint(img, mask)
    bright.sort(key=lum)
    top = bright[int(len(bright) * 0.7):] or [(255, 210, 120, 255)]
    col = tuple(sorted(c[i] for c in top)[len(top) // 2] for i in range(3))
    box_w = (tb[2] - tb[0]) if tb else w * 0.6
    box_h = (bb[3] - bb[1]) * 0.62
    f = fit_font(text, max(box_w, (bb[2] - bb[0]) * 0.55), box_h, 700, int(box_h))
    cx = (tb[0] + tb[2]) / 2 if tb else w / 2
    cy = (bb[1] + bb[3]) / 2
    m2 = Image.new('L', (w, h), 0)
    ImageDraw.Draw(m2).text((cx, cy), text, font=f, fill=255, anchor='mm')
    shadow = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    shadow.putalpha(m2.filter(ImageFilter.GaussianBlur(1.2)).point(lambda v: int(v * 0.8)))
    face = Image.new('RGBA', (w, h), col + (255,))
    face.putalpha(m2)
    clean.alpha_composite(shadow, (1, 1))
    clean.alpha_composite(face)
    return clean


def build_images(gdir, payload, used_text):
    cat = common.read_catalog('images')
    if cat is None:
        return {}
    targets = common.targets('images')
    report = {}
    for rel, (kind, _src, _ctx) in IMAGES.items():
        text = targets.get(f'image:{rel}')
        if not text:
            continue
        orig = Image.open(gdir / rel).convert('RGBA')
        out = make_title(orig, text) if kind == 'title' else make_button(orig, text)
        buf = io.BytesIO()
        out.save(buf, 'PNG', optimize=True)
        dest = payload / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(buf.getvalue())
        report[rel] = f'{kind} "{text}"'
    return report
