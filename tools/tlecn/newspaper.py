"""Newspaper pages in roms/BG.zip: one printed page is shown as many images (a column read
from top to bottom in 476-pixel slices, a half-page view, a whole-page view).

locales/zh-CN/news-layout.json describes each page once, in page pixels (the scale of the
column slices):

* `slices`: image name -> [x, y], where that image's top-left corner lies on the page;
* `views`: image name -> 2x3 affine matrix from page pixels to that image (the half and
  whole page views, a close-up of a map);
* `rules`: page x of the vertical rules between columns (left untouched when erasing);
* `keep`: page rectangles that are not text (a map, an engraving): never erased;
* `items`: the text, as headings and paragraphs with their page rectangles.

The Chinese for the whole page is typeset once onto a page-sized coverage canvas; every
image then gets its English erased (pagetext's ink detection and paper repair) and its
own part of the canvas laid on as ink, so a line cut by the bottom of one slice continues
exactly at the top of the next, and the far views show the same text, only smaller.
"""

import json
import re

from . import common

LAYOUT = common.LOCALE_DIR / 'news-layout.json'
SCHEMA = 'tle-news-layout-1'

KINDS = {
    # kind: (font file, weight, size relative to the English line height, centred)
    'title': ('NotoSerifSC[wght].ttf', 500, 0.9, True),
    'head': ('NotoSerifSC[wght].ttf', 800, 1.12, True),
    'sub': ('NotoSerifSC[wght].ttf', 700, 1.12, True),
    'small': ('NotoSerifSC[wght].ttf', 700, 1.12, True),
    'body': ('NotoSerifSC[wght].ttf', 500, None, False),
    'line': ('NotoSerifSC[wght].ttf', 500, None, False),
    # the column headings of the front page are set in a bold grotesque
    'sans': ('NotoSansSC[wght].ttf', 700, 1.12, True),
    # the masthead: blackletter in English, a brush script here (thickened by `stroke`)
    'mast': ('MaShanZheng-Regular.ttf', 400, 1.0, True),
    # a place name on a map, along its own baseline (`line`), upright stacked when
    # `vertical`, letter-spaced along the line when `spread`
    'label': ('NotoSansSC[wght].ttf', 500, None, True),
}
SERIF = 'NotoSerifSC[wght].ttf'
TOKEN = re.compile(r'[A-Za-z0-9][A-Za-z0-9.,:%/\'’-]*|\s|.', re.S)
NO_START = '，。、；：！？”’）》」』…—·%'
NO_END = '“‘（《「『'


def load():
    if not LAYOUT.exists():
        return {}
    data = json.loads(LAYOUT.read_text(encoding='utf-8'))
    if data.get('schema') != SCHEMA:
        raise SystemExit(f'{LAYOUT.name}: unexpected schema')
    return data['papers']


def images(papers=None):
    """Every image the newspaper layout redraws."""
    papers = load() if papers is None else papers
    return {n for p in papers.values() for n in list(p['slices']) + list(p.get('views', {}))}


def _font(name, size, weight):
    from .pagetext import load_font
    return load_font(str(common.VENDOR_DIR / 'fonts' / name), size, weight)


def wrap(text, font, width, indent=0, lead_indents=()):
    """Chinese line breaking: Latin words and numbers stay whole, no closing punctuation
    at a line start or opening punctuation at a line end. Returns [(line, is_last)]."""
    out = []

    def lead(w):
        # `lead_indents`: extra room kept at the start of the first lines (a drop cap)
        n = len(out)
        return w + (lead_indents[n] if n < len(lead_indents) else 0)

    for para in text.split('\n'):
        toks = TOKEN.findall(para)
        cur, w0 = '', lead(indent)
        for t in toks:
            if cur == '' and t == ' ':
                continue
            if cur and font.getlength(cur + t) > width - w0 and t[0] not in NO_START and cur[-1] not in NO_END:
                out.append((cur.rstrip(), False, w0))
                cur, w0 = t.lstrip(), lead(0)
            else:
                cur += t
        out.append((cur.rstrip(), True, w0))
    return out


def draw_justified(d, x0, y, line, font, width, last):
    """One line, spread to `width` unless it ends a paragraph."""
    toks = [t for t in TOKEN.findall(line) if t]
    if last or len(toks) < 2:
        d.text((x0, y), line, font=font, fill=255)
        return
    widths = [font.getlength(t) for t in toks]
    gap = (width - sum(widths)) / (len(toks) - 1)
    if gap > font.size * 0.6:
        d.text((x0, y), line, font=font, fill=255)
        return
    x = x0
    for t, w in zip(toks, widths):
        if t.strip():
            d.text((x, y), t, font=font, fill=255)
        x += w + gap


def _draw_label(canvas, it, text, origin, S):
    """A map label: its characters along the baseline it['line'] (page pixels)."""
    import math
    from PIL import Image, ImageChops, ImageDraw
    fname = SERIF if it.get('serif') else KINDS['label'][0]
    font = _font(fname, round(it['size'] * S), it.get('weight', 500))
    x0, y0, x1, y1 = it['line']
    chars = [c for c in text if c != ' ']
    n = len(chars)
    ang = math.degrees(math.atan2(-(y1 - y0), x1 - x0))

    def paste(t, cx, cy, rot):
        w = int(font.getlength(t)) + 8
        hgt = int(font.size * 1.4) + 8
        im = Image.new('L', (w, hgt), 0)
        bb = font.getbbox('国')
        ImageDraw.Draw(im).text((4, hgt / 2 - (bb[1] + bb[3]) / 2), t, font=font, fill=255)
        if rot:
            im = im.rotate(rot, resample=Image.BICUBIC, expand=True)
        px = int(round((cx - origin[0]) * S - im.width / 2))
        py = int(round((cy - origin[1]) * S - im.height / 2))
        box = (px, py, px + im.width, py + im.height)
        canvas.paste(ImageChops.lighter(canvas.crop(box), im), box)

    if it.get('vertical'):
        # stacked upright from the line's top end to its bottom end
        ya, yb = sorted((y0, y1))
        xm = (x0 + x1) / 2
        step = (yb - ya) / max(1, n - 1) if it.get('spread') else it['size'] * 1.05
        top = ya if it.get('spread') else (ya + yb) / 2 - step * (n - 1) / 2
        for i, c in enumerate(chars):
            paste(c, xm, top + i * step, 0)
    elif it.get('spread') and n > 1:
        for i, c in enumerate(chars):
            t = i / (n - 1)
            paste(c, x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, ang)
    else:
        paste(''.join(chars), (x0 + x1) / 2, (y0 + y1) / 2, ang)


def label_polys(paper, to_image):
    """The places to clear for the map labels and the `force` items, as polygons in image
    pixels; to_image maps page (x, y) to image (x, y)."""
    import math
    polys = []
    for it in paper['items']:
        if it['kind'] == 'label' and it.get('boxes'):
            for x0, y0, x1, y1 in it['boxes']:
                polys.append([to_image(x, y) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))])
            continue
        if it['kind'] == 'label':
            x0, y0, x1, y1 = it.get('band', it['line'])
            L = math.hypot(x1 - x0, y1 - y0) or 1
            ux, uy = (x1 - x0) / L, (y1 - y0) / L
            hh = it['h'] / 2 + 1.5
            pad = it.get('pad', 2)
            ax, ay = x0 - ux * pad, y0 - uy * pad
            bx, by = x1 + ux * pad, y1 + uy * pad
            pts = [(ax - uy * hh, ay + ux * hh), (bx - uy * hh, by + ux * hh),
                   (bx + uy * hh, by - ux * hh), (ax + uy * hh, ay - ux * hh)]
        elif it.get('force'):
            x0, y0, x1, y1 = it['rect']
            pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        else:
            continue
        polys.append([to_image(x, y) for x, y in pts])
    return polys


def force_mask(img, paper, to_image):
    """Where to clear for the map labels (and the `force` items) in this image. A
    letter-spaced label is cleared letter by letter: the roads and rivers that run
    between its letters stay."""
    import math
    import cv2
    import numpy as np
    h, w = img.shape[:2]
    g = img.astype(np.float32).mean(2)
    light = cv2.GaussianBlur(cv2.medianBlur(g.astype(np.uint8), 15).astype(np.float32), (0, 0), 2)
    dark = (light - g) / np.maximum(light, 4) > 0.2
    m = np.zeros((h, w), bool)
    for it in paper['items']:
        polys = label_polys({'items': [it]}, to_image)
        if not polys:
            continue
        pm = poly_mask((h, w), polys)
        if it['kind'] != 'label' or not it.get('spread') or it.get('boxes'):
            m |= pm
            continue
        # the band's axis in the image
        x0, y0, x1, y1 = it.get('band', it['line'])
        a = np.array(to_image(x0, y0), float)
        b = np.array(to_image(x1, y1), float)
        L = float(np.hypot(*(b - a))) or 1.0
        u = (b - a) / L
        ys, xs = np.nonzero(pm & dark)
        if not len(xs):
            continue
        t = ((xs - a[0]) * u[0] + (ys - a[1]) * u[1])
        lo = int(math.floor(t.min())) - 2
        hist = np.bincount((t - lo).astype(int))
        on = hist >= 2
        # close small gaps inside a letter, then keep runs a letter wide
        on = cv2.morphologyEx(on.astype(np.uint8)[None, :], cv2.MORPH_CLOSE, np.ones((1, 4), np.uint8))[0] > 0
        runs, start = [], None
        for i, v in enumerate(list(on) + [False]):
            if v and start is None:
                start = i
            elif not v and start is not None:
                if i - start >= 4:
                    runs.append((start + lo - 2, i + lo + 2))
                start = None
        ty = ((xs - a[0]) * -u[1] + (ys - a[1]) * u[0])
        sel = np.zeros(len(xs), bool)
        for r0, r1 in runs:
            sel |= (t >= r0) & (t < r1)
        yy, xx = np.mgrid[0:h, 0:w]
        T = (xx - a[0]) * u[0] + (yy - a[1]) * u[1]
        keep_band = np.zeros((h, w), bool)
        for r0, r1 in runs:
            keep_band |= (T >= r0) & (T < r1)
        m |= pm & keep_band
    return m


def poly_mask(shape, polys):
    import cv2
    import numpy as np
    m = np.zeros(shape, np.uint8)
    for p in polys:
        cv2.fillPoly(m, [np.round(np.array(p) * 4).astype(np.int32)], 1, lineType=cv2.LINE_8, shift=2)
    return m.astype(bool)


def page_canvas(paper, texts, where=None):
    """Coverage (0..1) of the Chinese for the whole page, page pixels, plus its origin.
    An item with `where` ('slices' or 'views') is drawn only on the canvas for those images
    (the front page's views do not quite agree with its close-ups above the columns)."""
    import numpy as np
    from PIL import Image, ImageDraw
    x0, y0, x1, y1 = paper['extent']
    S = 2         # typeset at twice the page scale, then reduce (smoother small type)
    canvas = Image.new('L', ((x1 - x0) * S, (y1 - y0) * S), 0)
    d = ImageDraw.Draw(canvas)
    body = paper.get('body', {'size': 15, 'min_lead': 1.2, 'max_lead': 1.75})
    for it in paper['items']:
        text = texts.get(it['id'])
        if not text or it.get('where', where) != where:
            continue
        kind = it['kind']
        fname, weight, rel, centred = KINDS[kind]
        weight = it.get('weight', weight)
        # `mast_dy`: the whole-page view puts a few things at the top of the page a little
        # higher or lower than the close-ups do (page pixels)
        mdy = it.get('mast_dy', 0) if where == 'views' else 0
        if kind == 'label':
            if mdy:
                it = dict(it, line=[it['line'][0], it['line'][1] + mdy, it['line'][2], it['line'][3] + mdy])
            _draw_label(canvas, it, text, (x0, y0), S)
            continue
        rx0, ry0, rx1, ry1 = it['rect']
        ry0, ry1 = ry0 + mdy, ry1 + mdy
        if kind in ('body', 'line'):
            size = it.get('size', body['size'])
            cap, body_text = (text[0], text[1:]) if it.get('dropcap') else (None, text)
            while True:
                font = _font(fname, size * S, weight)
                indent = it.get('indent', 2 if kind == 'body' else 0) * size * S
                capw = 2.35 * size * S if cap else 0
                lines = wrap(body_text, font, (rx1 - rx0) * S, indent, (capw, capw) if cap else ())
                n = len(lines)
                h = ry1 - ry0
                lead = (h - size) / (n - 1) if n > 1 else size
                if n == 1 or lead >= size * body.get('min_lead', 1.2) or size <= 9:
                    break
                size -= 0.5
            lead = min(lead, size * it.get('max_lead', body.get('max_lead', 1.75)))
            top = ry0 + it.get('dy', 0)
            if it.get('align') == 'right':
                for i, (ln, last, ind) in enumerate(lines):
                    w = font.getlength(ln)
                    d.text((rx1 * S - w - x0 * S, (top + i * lead - y0) * S - font.size * 0.12), ln, font=font, fill=255)
                continue
            for i, (ln, last, ind) in enumerate(lines):
                draw_justified(d, (rx0 - x0) * S + ind, (top + i * lead - y0) * S - font.size * 0.12,
                               ln, font, (rx1 - rx0) * S - ind, last or it.get('ragged', False))
            if cap:
                # a two-line initial, like the English ads': its top on the first line's,
                # its foot on the second line's
                ch = (lead + size) * 0.96
                cfont = _font(fname, round(ch * S), it.get('cap_weight', 700))
                bb = cfont.getbbox(cap)
                d.text(((rx0 - x0) * S - bb[0], (top - y0) * S - bb[1] + size * S * 0.02), cap, font=cfont, fill=255)
            continue
        # headings: lines centred on the item, each at the English line height
        lines = text.split('\n')
        lh = it.get('line_h', (ry1 - ry0) / max(1, it.get('n', 1)))
        sizes = it.get('sizes') or [it.get('size', lh * rel)] * len(lines)
        pitch = it.get('pitch', (ry1 - ry0) / max(1, it.get('n', 1)))
        if len(lines) > 1 and it.get('n', 1) == 1:
            pitch = max(sizes) * 1.3
        # vertically: the block of Chinese lines centred on the English block
        total = pitch * (len(lines) - 1)
        cy = (ry0 + ry1) / 2 - total / 2 + it.get('dy', 0)
        for i, ln in enumerate(lines):
            font = _font(fname, round(sizes[min(i, len(sizes) - 1)] * S), weight)
            w = font.getlength(ln)
            if it.get('align') == 'right':
                x = (rx1 - x0) * S - w
            elif centred and it.get('align') != 'left':
                x = ((rx0 + rx1) / 2 - x0) * S - w / 2
            else:
                x = (rx0 - x0) * S
            ty = (cy + i * pitch - y0) * S
            bb = font.getbbox('国')
            stroke = round(it.get('stroke', 0) * S)
            d.text((x, ty - (bb[1] + bb[3]) / 2), ln, font=font, fill=255, stroke_width=stroke, stroke_fill=255)
    a = np.asarray(canvas, np.float32) / 255
    import cv2
    a = cv2.resize(a, ((x1 - x0), (y1 - y0)), interpolation=cv2.INTER_AREA)
    return a, (x0, y0)


def rule_mask(img, min_len=28, max_h=5, level=0.3):
    """Printed rules: long horizontal runs of solid black, a few pixels tall, with clear
    paper just above and below (a line of type also makes long dark runs, but not
    solid black ones with paper on both sides)."""
    import cv2
    import numpy as np
    g = img.astype(np.float32).mean(2)
    close = cv2.morphologyEx(g, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    rel = (close - g) / np.maximum(close, 1)
    dark = (rel > level).astype(np.uint8)
    soft = (rel > 0.12).astype(np.uint8)
    runs = cv2.morphologyEx(dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (min_len, 1)))
    n, lab, st, _ = cv2.connectedComponentsWithStats(runs, 8)
    keep = np.zeros(g.shape, bool)
    H = g.shape[0]
    for i in range(1, n):
        x, y, w, h = st[i, :4]
        if h > max_h:
            continue
        above = soft[max(0, y - 3):max(0, y - 1), x:x + w]
        below = soft[min(H, y + h + 1):min(H, y + h + 3), x:x + w]
        side = np.concatenate([above.ravel(), below.ravel()]) if above.size + below.size else np.zeros(1)
        if side.mean() < 0.1:
            keep[lab == i] = True
    return cv2.dilate(keep.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=2) > 0


def _normconv(src, w, steps):
    """Gaussian average of `src` over the pixels where w is 1, coarse to fine: each finer
    scale overwrites where it has enough support."""
    import cv2
    import numpy as np
    out = None
    for sg, need in steps:
        ww = cv2.GaussianBlur(w, (0, 0), sg)
        if src.ndim == 3:
            e = cv2.GaussianBlur(src * w[..., None], (0, 0), sg) / np.maximum(ww, 1e-5)[..., None]
            sel = np.broadcast_to((ww > max(need, 1e-4))[..., None], e.shape)
        else:
            e = cv2.GaussianBlur(src * w, (0, 0), sg) / np.maximum(ww, 1e-5)
            sel = ww > max(need, 1e-4)
        if out is None:
            out = e.copy()
        else:
            out[sel] = e[sel]
    return out


def _paper_level(f, inside, win=12, step=4, q=80):
    """The paper under dense small type: in any window a little wider than a line of it
    most pixels are paper, so a high percentile of the brightness is the paper's (the
    colour is that of the pixels near it), interpolated smoothly between windows."""
    import cv2
    import numpy as np
    h, w = f.shape[:2]
    g = f.mean(2)
    ys = list(range(0, max(h - win, 0) + 1, step))
    xs = list(range(0, max(w - win, 0) + 1, step))
    grid = np.zeros((len(ys), len(xs), 3), np.float32)
    for i, y in enumerate(ys):
        for j, x in enumerate(xs):
            pg = g[y:y + win, x:x + win].ravel()
            pf = f[y:y + win, x:x + win].reshape(-1, 3)
            t = np.percentile(pg, q)
            sel = np.abs(pg - t) <= max(4.0, 0.04 * t)
            grid[i, j] = pf[sel].mean(0) if sel.any() else pf.mean(0)
    up = cv2.resize(grid, (len(xs) * step, len(ys) * step), interpolation=cv2.INTER_LINEAR)
    out = np.zeros_like(f)
    off = win // 2 - step // 2
    out[off:off + up.shape[0], off:off + up.shape[1]] = up[:h - off, :w - off]
    # fill the borders by edge replication and smooth the steps of the grid
    out = cv2.copyMakeBorder(out[off:off + up.shape[0], off:off + up.shape[1]], off, max(h - off - up.shape[0], 0),
                             off, max(w - off - up.shape[1], 0), cv2.BORDER_REPLICATE)[:h, :w]
    return cv2.GaussianBlur(out, (0, 0), 3)


def erase(img, rects, keep_rects=(), thresh=0.14, kernel=9, rule_len=28, rule_h=5, seed=1, paper='close', grow=5,
          force=None, vrules=False, whole=False):
    """The image with every printed mark inside `rects` replaced by paper (ruled lines kept).
    Newsprint is plain paper under smooth light (the view's vignette, a fold's shadow):
    the light is averaged from the clean paper round the print (twice: the first guess
    of what is print is fooled by steep shadows), and the print, with the bright fringe
    the image's sharpening left round every letter, is replaced by the paper colour
    under that light, plus the paper's grain."""
    import cv2
    import numpy as np
    f = img.astype(np.float32)
    g = f.mean(2)
    inside = np.zeros(g.shape, bool)
    for x0, y0, x1, y1 in rects:
        inside[max(0, int(y0)):int(y1), max(0, int(x0)):int(x1)] = True
    # `force`: cleared even inside the kept areas and across the column rules
    force = np.zeros(g.shape, bool) if force is None else force
    inside |= force
    # the light: the median of a window is the paper (print covers well under half of
    # it), follows a vignette's slope, and includes the slight brightening the image's
    # sharpening gave the paper round the print, so the repair matches what surrounds it
    g8 = np.clip(g, 0, 255).astype(np.uint8)
    k = kernel if paper == 'median' else 31
    light = cv2.medianBlur(g8, k).astype(np.float32)
    steep = np.zeros(g.shape, np.float32)
    if paper != 'median':
        # the shadow at a slice's edge is steep across and even along it, and there the
        # median spreads bright paper into the shadow (the repair came out as pale
        # blotches): a closing along the shadow lifts the print out and keeps the shadow
        # where it is
        cv_ = cv2.morphologyEx(g8, cv2.MORPH_CLOSE, np.ones((41, 1), np.uint8)).astype(np.float32)
        ch_ = cv2.morphologyEx(g8, cv2.MORPH_CLOSE, np.ones((1, 41), np.uint8)).astype(np.float32)
        sm = cv2.GaussianBlur(light, (0, 0), 10)
        gx = cv2.Sobel(sm, cv2.CV_32F, 1, 0, ksize=5) / 48
        gy = cv2.Sobel(sm, cv2.CV_32F, 0, 1, ksize=5) / 48
        steep = cv2.GaussianBlur(np.clip((np.hypot(gx, gy) / np.maximum(sm, 8) - 0.012) / 0.012, 0, 1), (0, 0), 4)
        wv = cv2.GaussianBlur(np.abs(gx) / (np.abs(gx) + np.abs(gy) + 1e-4), (0, 0), 6)
        light = steep * (wv * cv_ + (1 - wv) * ch_) + (1 - steep) * light
    light = np.maximum(cv2.GaussianBlur(light, (0, 0), 2), 4)
    rules = rule_mask(img, rule_len, rule_h) if rule_len else np.zeros(g.shape, bool)
    if vrules:
        # the column rules too, where an erased area runs along one
        rules |= rule_mask(img.transpose(1, 0, 2), rule_len * 4, rule_h).T
    ink = ((light - g) / light > thresh) & inside & ~(rules & ~force)
    paperw = ~(cv2.dilate((ink | rules).astype(np.uint8), np.ones((3, 3), np.uint8), iterations=grow + 1) > 0)
    pw = paperw.astype(np.float32)
    colour = _normconv(f / light[..., None], pw, ((40, 0), (12, 0.1)))
    est = colour * light[..., None]
    if paper != 'median':
        # ...but at full scale, where there is paper a few pixels clear of the print, that
        # is the colour to use (the fringe right round the letters is brighter than
        # paper); inside a block of body type there is none, and the median light stays
        near = _normconv(f, pw, ((10, 0), (5, 0.15), (2.5, 0.3)))
        if steep.any():
            # across a steep shadow the paper nearby is brighter or darker than here
            nr = _normconv(f / light[..., None], pw, ((10, 0), (5, 0.15), (2.5, 0.3))) * light[..., None]
            near = steep[..., None] * nr + (1 - steep[..., None]) * near
        a = np.clip(cv2.GaussianBlur(pw, (0, 0), 10) / 0.12, 0, 1)[..., None]
        est = near * a + est * (1 - a)
    elif force.any():
        # a cleared map label in a view: the paper just clear of it, as on the close-ups
        near = _normconv(f, pw, ((10, 0), (5, 0.15), (2.5, 0.3)))
        fz = cv2.GaussianBlur(force.astype(np.float32), (0, 0), 2)[..., None]
        est = near * fz + est * (1 - fz)
    if whole:
        # a far view: the type is small and dense, and patching letter by letter leaves a
        # mosaic of repaired and untouched paper that shows as blotches; the whole column
        # is laid afresh from its own paper (the pixels clear of the print), smoothly
        est = _paper_level(f, inside)
    # grown round the print step by step, never through a rule: grown across a column rule
    # the repair spills the shadowed paper of the next column onto this one as grey smudges
    rep = ink.astype(np.uint8)
    wall = (~rules).astype(np.uint8)
    for _ in range(grow):
        rep = cv2.dilate(rep, np.ones((3, 3), np.uint8)) & wall
    rep = (rep > 0) & inside & ~rules
    if whole:
        rep = inside & ~(cv2.dilate(rules.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
    for x0, y0, x1, y1 in keep_rects:
        rep[max(0, int(y0)):max(0, int(y1)), max(0, int(x0)):max(0, int(x1))] = False
    if force.any():
        rep |= (cv2.dilate((ink & force).astype(np.uint8), np.ones((3, 3), np.uint8), iterations=max(1, grow)) > 0) & force
    # the paper's own grain, as strong (relative to brightness) as on the clean paper
    rng = np.random.default_rng(seed)
    noise = cv2.GaussianBlur(rng.normal(0, 1, g.shape).astype(np.float32), (0, 0), 0.7)
    noise /= max(float(noise.std()), 1e-6)
    base = cv2.GaussianBlur(g, (0, 0), 1.5)
    hp = ((g - base) / np.maximum(base, 4))[paperw & (base > 60)]
    amount = min(0.04, 1.4826 * float(np.median(np.abs(hp - np.median(hp))))) if hp.size else 0.02
    est *= 1 + noise[..., None] * amount
    out = f.copy()
    out[rep] = est[rep]
    # deep in the view's vignette the paper is too dark to rebuild (and the print there
    # is barely visible): fade back to the untouched image
    t = np.clip((light - 6) / 10, 0, 1)[..., None]
    out = out * t + f * (1 - t)
    return np.clip(out, 0, 255).astype(np.uint8)


def erase_solid(img, rects, thresh=0.15, grow=2, seed=3, keep_rules=False):
    """For big, heavy letters (the masthead): the paper round them, averaged inwards.
    The light is a wide closing of the image (the strokes are thicker than erase() expects),
    and only paper well clear of any trace of the letters is averaged."""
    import cv2
    import numpy as np
    f = img.astype(np.float32)
    g = f.mean(2)
    inside = np.zeros(g.shape, bool)
    for x0, y0, x1, y1 in rects:
        inside[max(0, int(y0)):max(0, int(y1)), max(0, int(x0)):max(0, int(x1))] = True
    close = cv2.GaussianBlur(cv2.morphologyEx(g, cv2.MORPH_CLOSE, np.ones((31, 31), np.uint8)), (0, 0), 4)
    rel = (close - g) / np.maximum(close, 1)
    ink = (rel > thresh) & inside
    rep = (cv2.dilate(ink.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=grow) > 0) & inside
    clear = ~(cv2.dilate((rel > 0.04).astype(np.uint8), np.ones((3, 3), np.uint8), iterations=2) > 0)
    if keep_rules:
        rules = rule_mask(img)
        rep &= ~rules
        clear &= ~(cv2.dilate(rules.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=2) > 0)
    # the paper's colour relative to the light, carried in, times the light (a vignette
    # darkens one end of a long word)
    light = np.maximum(close, 4)[..., None]
    est = _normconv(f / light, clear.astype(np.float32), ((16, 0), (8, 0.1), (4, 0.25))) * light
    rng = np.random.default_rng(seed)
    noise = cv2.GaussianBlur(rng.normal(0, 1, g.shape).astype(np.float32), (0, 0), 0.7)
    est *= 1 + noise[..., None] / max(float(noise.std()), 1e-6) * 0.015
    out = f.copy()
    out[rep] = est[rep]
    return np.clip(out, 0, 255).astype(np.uint8)


def lay_ink(clean, cov, ink, blur=0.35, strength=0.95, gamma=1.0, sharpen=0.0):
    """Darken the repaired image by the coverage, towards the ink colour, scaled by the
    paper's own light (the vignette of the view darkens the ink too). `sharpen`: the game's
    images were sharpened (solid black letters with crisp edges); the same unsharp mask on
    the coverage keeps the Chinese from looking soft beside them."""
    import cv2
    import numpy as np
    if blur:
        cov = cv2.GaussianBlur(cov, (0, 0), blur)
    if sharpen:
        cov = cov + sharpen * (cov - cv2.GaussianBlur(cov, (0, 0), 1.0))
    cov = np.clip(cov, 0, 1) ** gamma
    cov = np.clip(cov * strength, 0, 1)
    g = clean.astype(np.float32).mean(2)
    light = cv2.GaussianBlur(cv2.morphologyEx(g, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8)), (0, 0), 6)
    lit = np.clip(light / 225.0, 0.15, 1.1)
    colour = np.array(ink[::-1], np.float32)[None, None, :] * lit[..., None]
    out = clean.astype(np.float32) * (1 - cov[..., None]) + colour * cov[..., None]
    return np.clip(out, 0, 255).astype(np.uint8)


def column_rects(paper, ox, w=476, h=476, pad=3):
    """Slice rectangles between the vertical rules (slice pixels)."""
    xs = sorted(r - ox for r in paper.get('rules', []) if -pad < r - ox < w + pad)
    edges = [0] + [v for x in xs for v in (x - pad, x + pad + 1)] + [w]
    return [[max(0, edges[i]), 0, min(w, edges[i + 1]), h] for i in range(0, len(edges), 2)
            if edges[i + 1] - edges[i] > 4]


def _window(cov, ox, oy, h, w):
    import numpy as np
    part = np.zeros((h, w), np.float32)
    sx0, sy0 = max(0, -ox), max(0, -oy)
    ex, ey = min(w, cov.shape[1] - ox), min(h, cov.shape[0] - oy)
    if ex > sx0 and ey > sy0:
        part[sy0:ey, sx0:ex] = cov[oy + sy0:oy + ey, ox + sx0:ox + ex]
    return part


def render_image(name, img, paper, cov, origin, cov_heads=None, cov_labels=None):
    import cv2
    import numpy as np
    ink = paper.get('ink', [12, 10, 8])
    h, w = img.shape[:2]
    if name in paper['slices']:
        ox, oy = paper['slices'][name]
        # `map_shift`: where a close-up shows the edge of a map that the views place a
        # little differently, the map's own things (kept area, labels) move with it
        sx, sy = paper.get('map_shift', {}).get(name, (0, 0))
        mx, my = ox - sx, oy - sy
        keep = [[k[0] - mx, k[1] - my, k[2] - mx, k[3] - my] for k in paper.get('keep', [])]
        force = force_mask(img, paper, lambda x, y: (x - mx, y - my))
        if 'erase' in paper:
            # only these page areas (the front page: one column of it, and its date line)
            rects = [[r[0] - ox, r[1] - oy, r[2] - ox, r[3] - oy] for r in paper['erase']]
        else:
            rects = column_rects(paper, ox, w, h)
        clean = erase(img, rects, keep, force=force, vrules=paper.get('vrules', True))
        if 'erase_solid' in paper:
            # big type across a vignette (the front page's date line)
            clean = erase_solid(clean, [[r[0] - ox, r[1] - oy, r[2] - ox, r[3] - oy] for r in paper['erase_solid']],
                                keep_rules=True)
        # the slice's window on the page canvas
        part = _window(cov, ox - origin[0], oy - origin[1], h, w)
        if (sx or sy) and cov_labels is not None:
            part = np.maximum(part, _window(cov_labels, mx - origin[0], my - origin[1], h, w))
        return lay_ink(clean, part, ink, paper.get('blur', 0), paper.get('strength', 1.0), paper.get('gamma', 0.8),
                       paper.get('sharpen', 0.8))
    M = np.array(paper['views'][name], np.float64)
    # page -> view, with the canvas origin folded in
    T = M @ np.array([[1, 0, origin[0]], [0, 1, origin[1]], [0, 0, 1]], np.float64)
    s = float(np.sqrt(abs(np.linalg.det(M[:, :2]))))
    if s < 0.3 and cov_heads is not None:
        # the whole-page view: body type is a grey texture of 2-pixel letters there, so
        # only the headings (still legible) are replaced
        rects, solid = [], []
        for it in paper['items']:
            if (it['kind'] in ('body', 'line', 'label') and not it.get('mast')) or it.get('where') == 'slices':
                continue
            if it['kind'] == 'label':
                lx0, ly0, lx1, ly1 = it['line']
                x0, y0, x1, y1 = min(lx0, lx1), min(ly0, ly1) - it['h'] * 0.7, max(lx0, lx1), max(ly0, ly1) + it['h'] * 0.7
            else:
                x0, y0, x1, y1 = it['rect']
            y0, y1 = y0 + it.get('mast_dy', 0), y1 + it.get('mast_dy', 0)
            p0 = M @ np.array([x0, y0, 1.0])
            p1 = M @ np.array([x1, y1, 1.0])
            (solid if it['kind'] == 'mast' else rects).append([p0[0] - 1, p0[1] - 1, p1[0] + 1, p1[1] + 1.5])
        if abs(M[0, 1]) < 1e-9 and abs(M[1, 0]) < 1e-9:
            # a plain reduction: average the page pixels down, then place
            src = cv2.resize(cov_heads, None, fx=float(M[0, 0]), fy=float(M[1, 1]), interpolation=cv2.INTER_AREA)
            sx, sy = src.shape[1] / cov_heads.shape[1], src.shape[0] / cov_heads.shape[0]
            Tr = np.array([[1, 0, T[0, 2] * 1.0], [0, 1, T[1, 2] * 1.0]], np.float64)
            Tr[0, 0], Tr[1, 1] = M[0, 0] / sx, M[1, 1] / sy
            part = cv2.warpAffine(src, Tr, (w, h), flags=cv2.INTER_LINEAR, borderValue=0)
        else:
            src = cv2.GaussianBlur(cov_heads, (0, 0), 0.45 / s)
            part = cv2.warpAffine(src, T, (w, h), flags=cv2.INTER_LINEAR, borderValue=0)
        clean = erase(img, rects, thresh=0.1, kernel=5, rule_len=0, grow=1)
        if solid:
            clean = erase_solid(clean, solid)
        return lay_ink(clean, part, ink, 0, paper.get('strength', 0.95), paper.get('mast_gamma', 0.7))
    # the far views lose their printed rules with the type: draw them back from the page
    src = cov.copy()
    for x0, y0, x1, y1 in paper.get('hrules', []):
        src[max(0, y0 - origin[1]):y1 - origin[1], max(0, x0 - origin[0]):x1 - origin[0]] = 1
    src = cv2.GaussianBlur(src, (0, 0), max(0.3, 0.45 / s)) if s < 1 else src
    part = cv2.warpAffine(src, T, (w, h), flags=cv2.INTER_LINEAR, borderValue=0)
    rules_v = []
    for r in paper.get('rules', []):
        x = M[0, 0] * r + M[0, 2]
        rules_v.append(x)
    vp = {'rules': [x for x in rules_v]}
    keep = []
    for k in paper.get('keep', []):
        p0 = M @ np.array([k[0], k[1], 1.0])
        p1 = M @ np.array([k[2], k[3], 1.0])
        keep.append([p0[0], p0[1], p1[0], p1[1]])
    vkeep = paper.get('view_keep', {}).get(name, [])
    force = force_mask(img, paper, lambda x, y: tuple(M @ np.array([x, y, 1.0])))
    clean = erase(img, column_rects(vp, 0, w, h, pad=2), keep + vkeep, thresh=paper.get('view_thresh', 0.1), kernel=21,
                  rule_len=0, paper='median', grow=2, force=force, whole=paper.get('view_whole', True))
    return lay_ink(clean, part, ink, paper.get('view_blur', 0.25), paper.get('strength', 1.0), paper.get('view_gamma', 0.7),
                   paper.get('view_sharpen', 0.5))


def build(z, targets):
    """{BG.zip entry: new bytes} for every newspaper image. targets: {catalog id: text}."""
    import cv2
    import numpy as np
    out = {}
    for pname, paper in sorted(load().items()):
        texts = {it['id']: targets.get(f'bg:news-{pname}:{it["id"]}') for it in paper['items']}
        if not any(texts.values()):
            continue
        kind = {i['id']: i['kind'] for i in paper['items']}
        cov, origin = page_canvas(paper, texts, 'slices')
        # the whole-page view: headings only (and the items placed for the views)
        mast = {i['id'] for i in paper['items'] if i.get('mast')}
        cov_heads, _ = page_canvas(paper, {k: v for k, v in texts.items()
                                           if kind[k] not in ('body', 'line', 'label') or k in mast}, 'views')
        cov_labels = None
        if paper.get('map_shift'):
            cov_labels, _ = page_canvas(paper, {k: v for k, v in texts.items() if kind[k] == 'label'}, 'slices')
        for name in sorted(list(paper['slices']) + list(paper.get('views', {}))):
            entry = f'EN/{name}.BG'
            data = z.read(entry)
            img = cv2.imdecode(np.frombuffer(data[16:], np.uint8), cv2.IMREAD_COLOR)
            res = render_image(name, img, paper, cov, origin, cov_heads, cov_labels)
            ok, enc = cv2.imencode('.jpg', res, [cv2.IMWRITE_JPEG_QUALITY, 92])
            if not ok:
                raise ValueError('JPEG encoding failed')
            out[entry] = data[:16] + enc.tobytes()
    return out
