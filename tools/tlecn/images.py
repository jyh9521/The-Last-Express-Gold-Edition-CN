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
    'res/menus/ingame/backgroundInventory-iPad.png': ('inventory', 'Inventory', 'title painted on the inventory screen background'),
    'res/menus/ingame/back.png': ('button', 'Back', 'back button'),
    'res/menus/ingame/continue.png': ('button', 'Continue', 'in-game menu button, enabled'),
    'res/menus/ingame/continue_off.png': ('button', 'Continue', 'in-game menu button, disabled'),
    'res/menus/ingame/quit.png': ('button', 'Menu', 'in-game menu button (returns to main menu), enabled'),
    'res/menus/ingame/quit_off.png': ('button', 'Menu', 'in-game menu button, disabled'),
    'res/menus/ingame/replay.png': ('button', 'Replay', 'in-game menu button, enabled'),
    'res/menus/ingame/replay_off.png': ('button', 'Replay', 'in-game menu button, disabled'),
    'res/menus/ingame/map-ipad.jpg': ('map', 'Paris - Constantinople', 'title of the in-game train map (4:3 layout)'),
    'res/menus/ingame/map-iphone@2x.jpg': ('map', 'Paris - Constantinople', 'title of the in-game train map (tall layout)'),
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


def make_inventory(orig, text):
    """The inventory screen: its title is painted on the half-transparent backdrop above the
    two shelves. The lettering and its glow are replaced row by row from the backdrop on either
    side (the shelf's shadow reaches up into the lowest rows), and the Chinese title is set
    where the English one was, at its height."""
    import numpy as np
    a = np.asarray(orig.convert('RGBA')).copy()
    plain = a[2, 2].astype(int)
    diff = np.abs(a.astype(int) - plain).sum(2) > 0
    full = np.nonzero(diff.all(1))[0]
    band = int(full[0]) if len(full) else a.shape[0] // 8    # first row of the shelf
    mid = a.shape[1] // 2
    cols = np.nonzero(diff[:band - 14, mid - mid // 2:mid + mid // 2].any(0))[0] + mid - mid // 2
    rows = np.nonzero(diff[:band - 14, cols[0]:cols[-1] + 1].any(1))[0]
    x0, x1, y0, y1 = int(cols[0]) - 16, int(cols[-1]) + 17, int(rows[0]), int(rows[-1]) + 1
    glow = np.nonzero(diff[:band - 1, 8:-8].any(0))[0] + 8     # the glow spreads wider than the letters
    gx0, gx1 = int(glow[0]) - 2, int(glow[-1]) + 3
    t = np.linspace(0, 1, gx1 - gx0)[None, :, None]
    low = band      # the capital's shadow also falls on the shelf's own shadow, down to the rail
    while not a[low, 4, :3].any():
        low += 1
    a[:low, gx0:gx1] = np.round(a[:low, gx0 - 1:gx0] * (1 - t) + a[:low, gx1:gx1 + 1] * t)
    out = Image.fromarray(a)
    h = y1 - y0
    title = make_title(Image.new('RGBA', (x1 - x0 + 80, int(h / 0.62)), (0, 0, 0, 0)), text)
    out.alpha_composite(title, ((x0 + x1 - title.width) // 2, (y0 + y1 - title.height) // 2))
    return out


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
    # the frame's glow reaches into the body on some buttons and is as bright as the
    # lettering: bright pieces that touch the body's rim are frame, not letters (taken
    # for lettering they pulled the text off-centre and the fill dented the frame)
    import cv2
    import numpy as np
    arr = (np.asarray(mask) > 0).astype(np.uint8)
    inner = np.asarray(body.filter(ImageFilter.MinFilter(5))) > 0
    n_, lab = cv2.connectedComponents(arr, connectivity=8)
    rim = np.unique(lab[(arr > 0) & ~inner])
    arr[np.isin(lab, rim[rim > 0])] = 0
    mask = Image.fromarray(arr * 255)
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


def make_map(path, text):
    """The train map's title: white capitals on blueprint paper. The lettering and its
    faint glow are lifted out and the paper is filled from a clear band of the same sheet
    above or below, matched to the local light; the Chinese is set in a heavy serif, white,
    soft edged and letter spaced like the original capitals, with the same glow."""
    import cv2
    import numpy as np
    a = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR).astype(np.float32)
    h, w, _ = a.shape
    g = a.mean(2)
    loc = cv2.medianBlur(g.astype(np.uint8), 31).astype(np.float32)
    lit = (g - loc) > 18
    # the title: the first band of bright lettering from the top
    rows = lit[:int(h * 0.3)].sum(1)
    on = np.nonzero(rows > 2)[0]
    run = np.split(on, np.nonzero(np.diff(on) > 8)[0] + 1)[0]
    y0, y1 = int(run[0]), int(run[-1]) + 1
    cols = np.nonzero(lit[y0:y1].any(0))[0]
    x0, x1 = int(cols[0]), int(cols[-1]) + 1
    th = y1 - y0
    m = np.zeros((h, w), np.uint8)
    m[max(y0 - 12, 0):y1 + 12, max(x0 - 12, 0):x1 + 12] = lit[max(y0 - 12, 0):y1 + 12, max(x0 - 12, 0):x1 + 12]
    m = cv2.dilate(m, np.ones((9, 9), np.uint8))
    # a band of plain paper: the shift that brings the fewest marks into the hole, bright
    # lines or dark ones (the tall layout has a map pin under the title, whose dark body
    # once came up into the fill)
    mark = cv2.dilate((np.abs(g - loc) > 12).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    # under a crowded title no band is wholly clear: each pixel takes the best shift whose
    # source pixel there is plain paper (shifts tried in order of how clear their band is)
    tries = []
    for sh in [d * s for s in (1, -1) for d in range(th + 16, int(h * 0.5), 2)]:
        if y0 - 12 + sh < 0 or y1 + 12 + sh > h:
            continue
        tries.append((int(mark[np.roll(m, sh, axis=0) > 0].sum()), sh))
    tries.sort()
    src = np.roll(a, -tries[0][1], axis=0)
    smark = np.roll(mark, -tries[0][1], axis=0)
    # (the hole's feathered edge included)
    todo = (cv2.dilate(m, np.ones((9, 9), np.uint8)) > 0) & smark
    for _bad, sh in tries[1:]:
        if not todo.any():
            break
        ok = todo & ~np.roll(mark, -sh, axis=0)
        src[ok] = np.roll(a, -sh, axis=0)[ok]
        smark[ok] = False
        todo &= ~ok
    # the light here and the light of the source, both from plain paper only (a pin or a
    # line nearby would darken or brighten the fill in a patch)
    known = ((m == 0) & ~mark).astype(np.float32)
    tgt = cv2.GaussianBlur(a * known[..., None], (0, 0), 14) / np.maximum(cv2.GaussianBlur(known, (0, 0), 14), 1e-3)[..., None]
    sk = (~smark).astype(np.float32)
    sl = cv2.GaussianBlur(src * sk[..., None], (0, 0), 12) / np.maximum(cv2.GaussianBlur(sk, (0, 0), 12), 1e-3)[..., None]
    fill = src * tgt / np.maximum(sl, 1)
    fm = cv2.GaussianBlur(m.astype(np.float32), (0, 0), 2)[..., None]
    out = a * (1 - fm) + fill * fm
    # the Chinese title
    track = 0.12
    size = int(th * 0.95)
    while True:
        f = font(size, 800)
        widths = [f.getlength(c) for c in text]
        total = sum(widths) + track * size * (len(text) - 1)
        if total <= (x1 - x0) * 0.8 or size <= 10:
            break
        size -= 1
    lay = Image.new('L', (w, h), 0)
    d = ImageDraw.Draw(lay)
    x = (x0 + x1) / 2 - total / 2
    for c, cw in zip(text, widths):
        d.text((x + cw / 2, (y0 + y1) / 2), c, font=f, fill=255, anchor='mm')
        x += cw + track * size
    mk = cv2.GaussianBlur(np.asarray(lay, np.float32) / 255, (0, 0), 0.6)
    glow = cv2.GaussianBlur(mk, (0, 0), th * 0.08) * 0.35
    out = out + (255 - out) * glow[..., None]
    out = out + (np.array([252, 252, 253], np.float32) - out) * mk[..., None]
    ok, buf = cv2.imencode('.jpg', np.clip(out, 0, 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 95])
    return buf.tobytes()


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
        if kind == 'map':
            data = make_map(gdir / rel, text)
        else:
            orig = Image.open(gdir / rel).convert('RGBA')
            out = {'title': make_title, 'inventory': make_inventory}.get(kind, make_button)(orig, text)
            buf = io.BytesIO()
            out.save(buf, 'PNG', optimize=True)
            data = buf.getvalue()
        dest = payload / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        report[rel] = f'{kind} "{text}"'
    return report


# Inventory icons that are small copies of a document page: icon -> (page in BG.zip, the
# 2x3 map from page pixels to icon pixels, measured once by matching the two pictures)
ICONS = {
    'res/cursor/Cur17.png': ('teltylr0', (0.4229, -0.0051, -17.788, 0.0007, 0.4151, -2.049)),
    'res/cursor/Cur18.png': ('pass1', (0.3124, 0.0, 6.297, -0.0003, 0.3128, 5.341)),
    'res/cursor/Cur19.png': ('clipping', (0.3365, 0.0001, 2.235, 0.0001, 0.3365, 0.421)),
    'res/cursor/Cur21.png': ('timetbcu', (0.3128, 0.0002, 6.184, 0.0002, 0.3128, 5.235)),
}


def build_icons(gdir, payload, pages, bg_zip):
    """The icon keeps its own light, frame and transparency; only what changed on the page
    (the writing) is carried over, as the difference between the translated page and the
    original one, both brought down to the icon's size."""
    import zipfile
    import cv2
    import numpy as np
    report = {}
    with zipfile.ZipFile(gdir / bg_zip) as z:
        for rel, (page, m) in ICONS.items():
            entry = f'EN/{page}.BG'
            if entry not in pages:
                continue
            icon = np.asarray(Image.open(gdir / rel).convert('RGBA')).astype(np.float32)
            mat = np.float32(m).reshape(2, 3)
            size = (icon.shape[1], icon.shape[0])
            small = [cv2.warpAffine(cv2.imdecode(np.frombuffer(d[16:], np.uint8), cv2.IMREAD_COLOR), mat, size,
                                    flags=cv2.INTER_AREA).astype(np.float32)[..., ::-1]
                     for d in (z.read(entry), pages[entry])]
            icon[..., :3] = np.clip(icon[..., :3] + small[1] - small[0], 0, 255)
            buf = io.BytesIO()
            Image.fromarray(icon.astype(np.uint8)).save(buf, 'PNG', optimize=True)
            dest = payload / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(buf.getvalue())
            report[rel] = f'icon of {page}'
    return report
