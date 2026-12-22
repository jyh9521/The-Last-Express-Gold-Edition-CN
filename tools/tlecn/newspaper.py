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
    # (a line of capitals is as tall as its letters; a Chinese character of the same size
    # looks smaller, so headings are set larger than the English line)
    'title': ('NotoSerifSC[wght].ttf', 600, 1.05, True),
    'head': ('NotoSerifSC[wght].ttf', 900, 1.4, True),
    'sub': ('NotoSerifSC[wght].ttf', 800, 1.35, True),
    'small': ('NotoSerifSC[wght].ttf', 700, 1.3, True),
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
# headings are letter-spaced a little, as lines of capitals are (in sizes)
TRACK = {'head': 0.08, 'sub': 0.06, 'title': 0.04}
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
    """Where to clear for the map labels (and the `force` items) in this image: each
    label's whole band. Only the dark strokes inside it are taken off, and the roads and
    rivers through it are drawn on again (clear_strokes), so a letter-spaced label needs
    no cutting into letters (which missed thin letters in the vignette). 2 marks the big
    letter-spaced names, 1 the other map labels, 3 the `force` items (cleared whole, as
    the rest of the print)."""
    import cv2
    import numpy as np
    h, w = img.shape[:2]
    m = np.zeros((h, w), np.uint8)
    for it in paper['items']:
        polys = label_polys({'items': [it]}, to_image)
        if not polys:
            continue
        pm = poly_mask((h, w), polys)
        big = it['kind'] == 'label' and it.get('spread')
        if big and not it.get('boxes'):
            # the big letter-spaced names follow a curve along their band: widen it by a
            # quarter of its thickness so no letter's end is left outside
            pc = np.array(polys[0], np.float32)
            th = 2 * cv2.contourArea(pc) / max(cv2.arcLength(pc, True), 1)
            r = max(1, int(round(0.12 * th)))
            pm = cv2.dilate(pm.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))) > 0
        m[pm] = np.maximum(m[pm], 3 if it['kind'] != 'label' else 2 if big else 1)
    return m


def poly_mask(shape, polys):
    import cv2
    import numpy as np
    m = np.zeros(shape, np.uint8)
    for p in polys:
        cv2.fillPoly(m, [np.round(np.array(p) * 4).astype(np.int32)], 1, lineType=cv2.LINE_8, shift=2)
    return m.astype(bool)


def body_groups(paper, texts, where=None):
    """The running text of a page as groups of paragraphs that follow one another down a
    column with nothing between them (no heading, no rule): each group is set as one
    stretch, so every paragraph on the page has the same size and a group has one line
    pitch. Returns [{'items', 'size', 'lead', 'lines': [wrapped lines per item], 'top'}];
    `fit` is the pitch (in sizes) the group would need to fill its room exactly."""
    body = paper.get('body', {'size': 15, 'min_lead': 1.2, 'max_lead': 1.75})
    S = 2
    groups, cur = [], []

    def alone(it):
        return it['kind'] != 'body' or it.get('align') or it.get('dropcap') or 'size' in it

    def size_of(it):
        # the reports set in smaller type in English (`small_below`: their line height)
        # get the page's smaller size
        if it['kind'] != 'body':
            return it.get('size', min(body['size'], it.get('line_h', 99) + 1))
        small = it.get('line_h', 99) <= body.get('small_below', 0)
        return it.get('size', body.get('small_size', body['size']) if small else body['size'])

    def ruled(a, b):
        return any(a['rect'][3] - 3 <= (r[1] + r[3]) / 2 <= b['rect'][1] + 3 and r[0] < b['rect'][2]
                   and r[2] > b['rect'][0] for r in paper.get('hrules', ()))

    for it in paper['items']:
        if it['kind'] not in ('body', 'line') or not texts.get(it['id']) or it.get('where', where) != where:
            if it['kind'] not in ('label',) and cur:
                groups.append(cur)
                cur = []
            continue
        prev = cur[-1] if cur else None
        if prev and not alone(it) and not alone(prev) and it['rect'][0] == prev['rect'][0] \
                and it['rect'][2] == prev['rect'][2] and size_of(it) == size_of(prev) and 0 <= it['rect'][1] - prev['rect'][3] < 30 \
                and not ruled(prev, it):
            cur.append(it)
        else:
            if cur:
                groups.append(cur)
            cur = [it]
    if cur:
        groups.append(cur)
    out = []
    for g in groups:
        kind = g[0]['kind']
        fname, weight = KINDS[kind][0], g[0].get('weight', KINDS[kind][1])
        # (a signature or date line keeps the size of its English line)
        size = size_of(g[0])
        size0 = size
        h = g[-1]['rect'][3] - g[0]['rect'][1]
        lo = body.get('min_lead', 1.2) if kind == 'body' else 1.0
        hi = g[0].get('max_lead', body.get('max_lead', 1.75))
        fit = None
        while True:
            font = _font(fname, size * S, weight)
            lines = []
            for it in g:
                text = texts[it['id']]
                rx0, _ry0, rx1, _ry1 = it['rect']
                indent = it.get('indent', 2 if kind == 'body' else 0) * size * S
                capw = 2.35 * size * S if it.get('dropcap') else 0
                lines.append(wrap(text[1:] if it.get('dropcap') else text, font, (rx1 - rx0) * S, indent,
                                  (capw, capw) if capw else ()))
            n = sum(len(x) for x in lines)
            need = (h - size) / (n - 1) / size if n > 1 else hi
            fit = need if fit is None else fit
            # (a pitch a few pixels short is kept: the last line then hangs that much lower)
            if n == 1 or need >= lo or (lo - need) * size * (n - 1) <= 8 or size <= 9:
                break
            size -= 0.5     # too much text for the room even at the closest pitch
        out.append({'items': g, 'size': size, 'lead': size * min(max(need, lo), hi), 'lines': lines,
                    'font': font, 'fit': fit, 'shrunk': size != size0})
    return out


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
    for grp in body_groups(paper, texts, where):
        g, size, lead, font = grp['items'], grp['size'], grp['lead'], grp['font']
        mdy = g[0].get('mast_dy', 0) if where == 'views' else 0
        top = g[0]['rect'][1] + mdy + g[0].get('dy', 0)
        row = 0
        for it, lines in zip(g, grp['lines']):
            rx0, _ry0, rx1, _ry1 = it['rect']
            if it.get('align') == 'right':
                for ln, last, ind in lines:
                    w = font.getlength(ln)
                    d.text((rx1 * S - w - x0 * S, (top + row * lead - y0) * S - font.size * 0.12), ln, font=font, fill=255)
                    row += 1
                continue
            first = row
            for ln, last, ind in lines:
                draw_justified(d, (rx0 - x0) * S + ind, (top + row * lead - y0) * S - font.size * 0.12,
                               ln, font, (rx1 - rx0) * S - ind, last or it.get('ragged', False))
                row += 1
            if it.get('dropcap'):
                # a two-line initial, like the English ads': its top on the first line's,
                # its foot on the second line's
                ch = (lead + size) * 0.96
                cfont = _font(KINDS[it['kind']][0], round(ch * S), it.get('cap_weight', 700))
                cap = texts[it['id']][0]
                bb = cfont.getbbox(cap)
                d.text(((rx0 - x0) * S - bb[0], (top + first * lead - y0) * S - bb[1] + size * S * 0.02), cap,
                       font=cfont, fill=255)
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
            continue
        # headings: lines centred on the item, each at the English line height
        lines = text.split('\n')
        lh = it.get('line_h', (ry1 - ry0) / max(1, it.get('n', 1)))
        sizes = it.get('sizes') or [it.get('size', lh * rel)] * len(lines)
        pitch = it.get('pitch', (ry1 - ry0) / max(1, it.get('n', 1)))
        if len(lines) > 1 and it.get('n', 1) == 1:
            pitch = max(sizes) * 1.3
        track = it.get('track', TRACK.get(kind, 0))
        if 'size' not in it and 'sizes' not in it and kind != 'mast':
            # as large as the kind asks, but inside the column and clear of the next line
            longest = max(len(ln) for ln in lines)
            fit_w = (rx1 - rx0) * 0.96 / max(1.0, longest * (1 + track) - track)
            sizes = [min(sizes[0], fit_w)] * len(lines)
            if len(lines) > 1:
                pitch = max(pitch, sizes[0] * 1.12)
        # vertically: the block of Chinese lines centred on the English block
        total = pitch * (len(lines) - 1)
        cy = (ry0 + ry1) / 2 - total / 2 + it.get('dy', 0)
        for i, ln in enumerate(lines):
            font = _font(fname, round(sizes[min(i, len(sizes) - 1)] * S), weight)
            gap = track * font.size
            w = font.getlength(ln) + gap * (len(ln) - 1)
            if it.get('align') == 'right':
                x = (rx1 - x0) * S - w
            elif centred and it.get('align') != 'left':
                x = ((rx0 + rx1) / 2 - x0) * S - w / 2
            else:
                x = (rx0 - x0) * S
            ty = (cy + i * pitch - y0) * S
            bb = font.getbbox('国')
            stroke = round(it.get('stroke', 0) * S)
            if gap:
                for ch in ln:
                    d.text((x, ty - (bb[1] + bb[3]) / 2), ch, font=font, fill=255, stroke_width=stroke, stroke_fill=255)
                    x += font.getlength(ch) + gap
            else:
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


def out_dir(comp, zc, end, towards):
    """The direction a line comes in at `end` (y, x), from its pixels just outside the
    label, pointing into the label (to the side of `towards`)."""
    import cv2
    import numpy as np
    H, W = comp.shape
    ey, ex = end
    y0, y1, x0, x1 = max(ey - 9, 0), min(ey + 10, H), max(ex - 9, 0), min(ex + 10, W)
    zd = cv2.dilate(zc, np.ones((3, 3), np.uint8)) > 0
    yy, xx = np.nonzero(comp[y0:y1, x0:x1] & ~zd[y0:y1, x0:x1])
    yy, xx = yy + y0, xx + x0
    sel = (yy - ey) ** 2 + (xx - ex) ** 2 <= 81
    if sel.sum() < 4:
        return None
    pts = np.stack([xx[sel], yy[sel]], 1).astype(np.float32)
    _u, sv, vt = np.linalg.svd(pts - pts.mean(0), full_matrices=False)
    if sv[0] < 2.2 * max(sv[1], 0.5):
        return None             # a blob there (an arrowhead, a town's circle), not a line
    d = vt[0]
    return d if float(d @ towards) >= 0 else -d


def _line_paths(dark, zone, big=None):
    """The roads and rivers that cross a map label: in each dark shape that leaves the
    label's area at two or more places, the cheapest paths between those places along
    the middle of the shape (joined as a minimum spanning tree), where they run roughly
    straight; a letter hanging off a line is not on them. Each path comes back as its
    points (x, y) in the image and the line's width measured outside the label."""
    import heapq
    import math
    import cv2
    import numpy as np
    h, w = dark.shape
    found = []
    z8 = zone.astype(np.uint8)
    nz, zlab = cv2.connectedComponents(cv2.dilate(z8, np.ones((3, 3), np.uint8)), connectivity=8)
    for zi in range(1, nz):
        zc = (zlab == zi).astype(np.uint8)
        ys, xs = np.nonzero(zc)
        x0, x1 = max(xs.min() - 10, 0), min(xs.max() + 11, w)
        y0, y1 = max(ys.min() - 10, 0), min(ys.max() + 11, h)
        zc = zc[y0:y1, x0:x1]
        # big letter-spaced names: the strokes of their letters are as thin as the roads,
        # and a path would follow a letter's outline; roads are only carried across them
        # as curves
        bigz = big is not None and bool(big[y0:y1, x0:x1][zc > 0].any())
        # the label's axis, when its box is long: a path that runs along it inside the
        # box is the lettering itself (small italic letters touch each other and the road
        # beside them), not a road
        zy, zx = np.nonzero(zc)
        zp = np.stack([zx, zy], 1).astype(np.float32)
        _u, zsv, zvt = np.linalg.svd(zp - zp.mean(0), full_matrices=False)
        axis = zvt[0] if zsv[0] > 2 * max(zsv[1], 1e-3) else None
        zdt = cv2.distanceTransform(zc, cv2.DIST_L2, 3)
        reg = cv2.dilate(zc, np.ones((17, 17), np.uint8)) > 0
        band = (cv2.dilate(zc, np.ones((9, 9), np.uint8)) > 0) & ~(cv2.dilate(zc, np.ones((3, 3), np.uint8)) > 0)
        d = dark[y0:y1, x0:x1] & reg
        nc, clab = cv2.connectedComponents(d.astype(np.uint8), connectivity=8)
        dt = cv2.distanceTransform(d.astype(np.uint8), cv2.DIST_L2, 3)
        H, W = d.shape
        for ci in range(1, nc):
            comp = clab == ci
            if not (comp & (zc > 0)).any():
                continue
            ne, elab = cv2.connectedComponents((comp & band).astype(np.uint8), connectivity=8)
            exits = []
            for e in range(1, ne):
                ey, ex = np.nonzero(elab == e)
                if len(ex) >= 2:
                    k = int(np.argmax(dt[ey, ex]))
                    exits.append((int(ey[k]), int(ex[k])))
            if len(exits) < 2:
                continue
            cost = 1 + 1.5 / np.maximum(dt, 0.5)
            if axis is not None:
                # through the middle of a long label lies the lettering: dear, so a road
                # along the label's edge is taken before a way along the letters
                cost = cost + 3 * (zdt > 3)

            def dijkstra(src):
                dist = {src: 0.0}
                prev = {}
                q = [(0.0, src)]
                while q:
                    c, (y, x) = heapq.heappop(q)
                    if c > dist.get((y, x), 1e18):
                        continue
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            if not dy and not dx:
                                continue
                            yy, xx = y + dy, x + dx
                            if 0 <= yy < H and 0 <= xx < W and comp[yy, xx]:
                                nc_ = c + (1.4142 if dx and dy else 1.0) * cost[yy, xx]
                                if nc_ < dist.get((yy, xx), 1e18):
                                    dist[(yy, xx)] = nc_
                                    prev[(yy, xx)] = (y, x)
                                    heapq.heappush(q, (nc_, (yy, xx)))
                return dist, prev
            runs = [dijkstra(e) for e in exits]
            # minimum spanning tree over the exits
            intree, edges = {0}, []
            while len(intree) < len(exits):
                best = None
                for i in intree:
                    for j in range(len(exits)):
                        if j in intree:
                            continue
                        c = runs[i][0].get(exits[j])
                        if c is not None and (best is None or c < best[0]):
                            best = (c, i, j)
                if best is None:
                    break
                intree.add(best[2])
                edges.append(best[1:])
            for i, j in edges:
                prev = runs[i][1]
                node, path = exits[j], [exits[j]]
                while node != exits[i]:
                    node = prev[node]
                    path.append(node)
                length = sum(math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(path, path[1:]))
                chord = math.hypot(exits[i][0] - exits[j][0], exits[i][1] - exits[j][1])
                if length > 1.8 * chord + 4:
                    continue
                # a stretch running along a long label through the middle of it is the
                # lettering: such a path is not a road (a road along the label's edge is)
                along = 0
                for k, (y, x) in enumerate(path):
                    if axis is not None and zdt[y, x] > 3:
                        a, b = path[max(k - 8, 0)], path[min(k + 8, len(path) - 1)]
                        v = np.array([b[1] - a[1], b[0] - a[0]], np.float32)
                        if abs(float(v @ axis)) > 0.8 * max(float(np.hypot(*v)), 1e-3):
                            along += 1
                outside = [dt[y, x] for y, x in path if not zc[y, x]]
                width = float(np.clip(2 * np.median(outside), 1.0, 3.5)) if outside else 1.5
                pa = np.array([exits[i][1], exits[i][0]], np.float32)
                pb = np.array([exits[j][1], exits[j][0]], np.float32)
                L = float(np.hypot(*(pb - pa)))
                if L < 2:
                    continue
                pxy = np.array([(x, y) for y, x in path[::-1]], np.float32)
                inside = [dt[y, x] for y, x in path if zc[y, x]]
                # a path as thin inside the label as the line is outside follows the line
                # (a river winding through a name); one through thicker strokes, or along
                # the lettering, follows letters
                thin = not inside or not outside or np.median(inside) <= 1.3 * np.median(outside) + 0.3
                if along <= 6 and thin and not bigz:
                    # (the printed line itself runs here: it is kept, not drawn again)
                    found.append((pxy + np.array([x0, y0], np.float32), width, True))
                    continue
                # otherwise the road is carried across as a smooth curve leaving each end in
                # its own direction, when both ends come in heading for each other (two
                # roads that only touch the same letter are not one road)
                ta, tb = out_dir(comp, zc, exits[i], pb - pa), out_dir(comp, zc, exits[j], pa - pb)
                if ta is None or tb is None:
                    continue
                u = (pb - pa) / L
                # (only a road that goes straight on across the name: two ends that meet at
                # an angle are as often two roads that end at a town under the name, and a
                # curve drawn between them is a road the map never had)
                # (a small name lying along its road: the road bends gently under it)
                lim, lim2 = (0.85, 0.75) if bigz else (0.5, 0.2)
                if float(ta @ u) < lim or float(tb @ -u) < lim or float(ta @ -tb) < lim2:
                    # under a small name roads meet at the town at an angle: where the
                    # print itself leads nearly straight from one to the other, the road
                    # goes along that way (smoothed past the letters it brushes)
                    if not bigz and along <= 6 and length <= 1.35 * chord + 3:
                        found.append((pxy + np.array([x0, y0], np.float32), width, False))
                    continue
                t = np.linspace(0, 1, max(8, int(L)))[:, None]
                p1, p2 = pa + ta * L / 3, pb + tb * L / 3
                bz = ((1 - t) ** 3) * pa + 3 * ((1 - t) ** 2) * t * p1 + 3 * (1 - t) * t * t * p2 + t ** 3 * pb
                found.append((bz + np.array([x0, y0], np.float32), width, False))
    return found


def clear_strokes(out, orig, zone, big=None, seed=5):
    """The letters inside `zone` (the map labels) taken off stroke by stroke: only the
    dark strokes and their soft edge are replaced, each by the paper right beside it with
    the paper's own grain, so the map's paper texture round them stays as printed (a
    whole label box laid with one smooth colour shows as a pale patch). Returns the image
    and the cleared pixels."""
    import cv2
    import numpy as np
    f = orig.astype(np.float32)
    g = f.mean(2)
    g8 = np.clip(g, 0, 255).astype(np.uint8)
    # the paper under the strokes: a closing a little wider than a stroke lifts them out
    lt = cv2.morphologyEx(g8, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    lt = np.maximum(cv2.GaussianBlur(lt.astype(np.float32), (0, 0), 1.5), 4)
    dk = (lt - g) / lt
    zone_d = cv2.dilate(zone.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    stroke = (dk > 0.1) & zone_d
    hole = (cv2.dilate(stroke.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))) > 0) & zone_d
    hole |= (dk > 0.06) & zone_d & (cv2.dilate(hole.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
    # the bright fringe the scan's sharpening left round the letters goes with them (left
    # behind, it shows as a pale box where the word was)
    # (the paper level to compare with: the paper well clear of any print)
    near_print = cv2.dilate((dk > 0.1).astype(np.uint8), np.ones((11, 11), np.uint8)) > 0
    # (close round: in the view's vignette the paper darkens fast, and a level from far off
    # took the lit side of a name for fringe and the repair there came out as pale blocks)
    pl = _normconv(g, (~near_print).astype(np.float32), ((20, 0), (10, 0.02), (5, 0.05)))
    fringe = ((g > pl * 1.025 + 1) & (pl > 100) & zone_d
              & (cv2.dilate(stroke.astype(np.uint8), np.ones((11, 11), np.uint8)) > 0))
    hole |= fringe
    paths = _line_paths(dk > 0.08, zone, big)
    paper = ~(cv2.dilate((dk > 0.06).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & ~hole & ~((g > pl * 1.025 + 1) & (pl > 100))
    # relative to the paper level here (the closing): in the view's vignette the paper
    # goes from dark to light within a word, and an average of the paper round it came
    # out too dark on one side and too light on the other, in blocks
    lt3 = lt[..., None]
    near = _normconv(f / lt3, paper.astype(np.float32), ((8, 0), (4, 0.1), (2, 0.3))) * lt3
    # where no clean paper lies near (a name squeezed against the map's frame), the
    # paper under the strokes: a closing of the image a little wider than a stroke
    # (the mean of what is not print, rather than a closing: a closing takes the brightest
    # grain and showed as a pale patch)
    fb = _normconv(f / lt3, (~(dk > 0.06) & ~stroke).astype(np.float32), ((16, 0), (8, 0.02), (4, 0.05))) * lt3
    sup = np.clip(cv2.GaussianBlur(paper.astype(np.float32), (0, 0), 8) / 0.05, 0, 1)[..., None]
    near = near * sup + fb * (1 - sup)
    # the grain: as strong, relative to brightness, as on the paper round the labels
    base = cv2.GaussianBlur(g, (0, 0), 1.5)
    ring = (cv2.dilate(zone.astype(np.uint8), np.ones((15, 15), np.uint8)) > 0) & paper & (base > 40)
    hp = ((g - base) / np.maximum(base, 4))[ring]
    amount = min(0.05, 1.4826 * float(np.median(np.abs(hp - np.median(hp))))) if hp.size > 50 else 0.02
    rng = np.random.default_rng(seed)
    noise = cv2.GaussianBlur(rng.normal(0, 1, g.shape).astype(np.float32), (0, 0), 0.7)
    noise /= max(float(noise.std()), 1e-6)
    est = near * (1 + noise[..., None] * amount)
    res = out.astype(np.float32).copy()
    res[hole] = est[hole]
    # the roads and rivers through the label drawn on again: along the path found through
    # the print, smoothed so the letters it brushed past fall away, ends held where the
    # line leaves the label, in the line's own width and ink
    S = 4
    h, w = g.shape
    cov = np.zeros((h * S, w * S), np.uint8)
    inks = []
    todo = []
    keep_line = np.zeros(g.shape, np.uint8)
    for pts, width, printed in paths:
        if printed:
            # the line's own print along the path, in its own width, put back as scanned
            cv2.polylines(keep_line, [np.round(pts).astype(np.int32)], False, 1,
                          thickness=max(1, int(round(width)) + 1), lineType=cv2.LINE_8)
            continue
        d = np.r_[0, np.cumsum(np.hypot(*np.diff(pts, axis=0).T))]
        if d[-1] < 3:
            continue
        t = np.arange(0, d[-1] + 0.5, 0.5)
        P = np.stack([np.interp(t, d, pts[:, 0]), np.interp(t, d, pts[:, 1])], 1)
        n = min(16, len(P) - 1)
        if n > 1:
            # odd reflection about the ends keeps each end and its direction
            pad = np.r_[2 * P[0] - P[n:0:-1], P, 2 * P[-1] - P[-2:-n - 2:-1]]
            k = cv2.getGaussianKernel(2 * n + 1, n / 2.5).ravel()
            P = np.stack([np.convolve(pad[:, 0], k, 'valid'), np.convolve(pad[:, 1], k, 'valid')], 1)
        # the line's width where it runs clear of the label: its darkness summed across it,
        # over the darkness of its middle
        xs = np.clip(np.round(pts[:, 0]).astype(int), 0, w - 1)
        ys = np.clip(np.round(pts[:, 1]).astype(int), 0, h - 1)
        outk = [k for k in range(len(pts)) if not zone_d[ys[k], xs[k]]]
        wds, cols = [], []
        for k in outk:
            a, b = pts[max(k - 3, 0)], pts[min(k + 3, len(pts) - 1)]
            tv = b - a
            if np.hypot(*tv) < 1:
                continue
            nv = np.array([-tv[1], tv[0]]) / np.hypot(*tv)
            o = np.arange(-4, 4.01, 0.5, dtype=np.float32)
            mx = (pts[k, 0] + o * nv[0]).reshape(1, -1).astype(np.float32)
            my = (pts[k, 1] + o * nv[1]).reshape(1, -1).astype(np.float32)
            prof = cv2.remap(dk.astype(np.float32), mx, my, cv2.INTER_LINEAR)[0]
            m = 8 + int(np.argmax(prof[6:11])) - 2
            top = float(prof[m])
            if top < 0.3:
                continue
            # only the line's own darkness: out from its middle until it fades
            lo = m
            while lo > 0 and prof[lo - 1] > 0.2 * top and prof[lo - 1] <= prof[lo] + 0.02:
                lo -= 1
            hi = m
            while hi < len(prof) - 1 and prof[hi + 1] > 0.2 * top and prof[hi + 1] <= prof[hi] + 0.02:
                hi += 1
            wds.append(float(prof[lo:hi + 1].sum()) * 0.5 / top)
            cols.append(f[min(max(int(round(float(my[0, m]))), 0), h - 1), min(max(int(round(float(mx[0, m]))), 0), w - 1)])
        if not wds:
            continue
        todo.append((P, float(np.median(wds))))
        inks.append(np.median(np.array(cols), 0))
    if todo:
        # a width measured where a line meets a town or another line comes out too wide:
        # no line is much wider than the map's lines in general
        cap = 1.4 * float(np.median([wd for _P, wd in todo]))
        for P, wd in todo:
            cv2.polylines(cov, [np.round((P + 0.5) * S - 0.5).astype(np.int32)], False, 255,
                          thickness=max(1, int(round(0.85 * float(np.clip(wd, 0.8, cap)) * S))), lineType=cv2.LINE_AA)
    kl = (keep_line > 0) & hole & (dk > 0.04)
    res[kl] = f[kl]
    done = cv2.dilate(kl.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
    if inks:
        # as soft as the printed lines (the scan blurred them a little)
        c = cv2.GaussianBlur(cv2.resize(cov.astype(np.float32) / 255, (w, h), interpolation=cv2.INTER_AREA), (0, 0), 0.4)
        c *= (cv2.dilate(hole.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
        ink = np.median(np.array(inks), 0)
        res = res * (1 - c[..., None]) + np.minimum(res, ink[None, None]) * c[..., None]
        done |= cv2.dilate((c > 0.3).astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
    # a line still ending at the cleared area (its way through was lost in the letters) is
    # joined to the end across from it that heads back at it
    res = reconnect_lines(np.clip(res, 0, 255), orig, hole, done=done)
    return np.clip(res, 0, 255).astype(out.dtype), hole


def reconnect_lines(out, orig, hole, max_gap=60, max_angle=35, done=None, extend=False):
    """Roads and rivers that ran through a cleared map label are drawn on again across
    the gap. Each line that reaches the edge of the cleared area is found there (its end,
    its direction from the few pixels outside, its width and ink); two ends that point at
    each other are joined by a smooth curve leaving each end in its own direction, drawn
    in that line's width and ink. Clearing a label must not cut the map's lines."""
    import math
    import cv2
    import numpy as np
    if not hole.any():
        return out
    h, w = hole.shape
    g = orig.astype(np.float32).mean(2)
    light = cv2.GaussianBlur(cv2.medianBlur(np.clip(g, 0, 255).astype(np.uint8), 15).astype(np.float32), (0, 0), 2)
    dark = ((light - g) / np.maximum(light, 4) > 0.3) & ~hole
    ring = (cv2.dilate(hole.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0) & ~hole
    n, lab, st, cen = cv2.connectedComponentsWithStats((dark & ring).astype(np.uint8), connectivity=8)
    _hn, hlab = cv2.connectedComponents(cv2.dilate(hole.astype(np.uint8), np.ones((3, 3), np.uint8)), connectivity=8)
    near = cv2.dilate(hole.astype(np.uint8), np.ones((17, 17), np.uint8)) > 0
    _dn, dlab = cv2.connectedComponents((dark & near).astype(np.uint8), connectivity=8)
    yg, xg = np.mgrid[0:h, 0:w]
    ends = []
    for i in range(1, n):
        area = st[i, cv2.CC_STAT_AREA]
        if area < 2 or area > 30:
            continue
        cx, cy = cen[i]
        if done is not None and done[min(int(cy), h - 1), min(int(cx), w - 1)]:
            continue
        ys, xs = np.nonzero(lab == i)
        comp = dlab[ys[0], xs[0]]
        x0, x1 = max(int(cx) - 9, 0), min(int(cx) + 10, w)
        y0, y1 = max(int(cy) - 9, 0), min(int(cy) + 10, h)
        sel = (dlab[y0:y1, x0:x1] == comp) & ((yg[y0:y1, x0:x1] - cy) ** 2 + (xg[y0:y1, x0:x1] - cx) ** 2 < 81)
        yy, xx = np.nonzero(sel)
        if len(xx) < 4:
            continue
        pts = np.stack([xx + x0, yy + y0], 1).astype(np.float32)
        c = pts.mean(0)
        _u, sv, vt = np.linalg.svd(pts - c, full_matrices=False)
        if sv[0] < 2.2 * max(sv[1], 0.5):      # a blob (a town's circle, an arrowhead, a letter), not a line
            continue
        d = vt[0]

        def inside(dd):
            return hole[int(np.clip(cy + 3 * dd[1], 0, h - 1)), int(np.clip(cx + 3 * dd[0], 0, w - 1))]
        if not inside(d):
            if not inside(-d):
                continue
            d = -d
        # the line's width: its dark pixels across it, a few pixels back from the end
        nrm = np.array([-d[1], d[0]])
        bx, by = cx - 4 * d[0], cy - 4 * d[1]
        prof = [g[int(np.clip(by + k * nrm[1], 0, h - 1)), int(np.clip(bx + k * nrm[0], 0, w - 1))] for k in np.arange(-4, 4.5, 0.5)]
        lt = light[int(np.clip(by, 0, h - 1)), int(np.clip(bx, 0, w - 1))]
        width = float(np.clip(sum(max(0.0, (lt - v) / max(lt, 4)) for v in prof) * 0.5 / 0.8, 0.8, 2.5))
        ink = orig[ys, xs].astype(np.float32).min(0)
        region = hlab[int(np.clip(cy + 3 * d[1], 0, h - 1)), int(np.clip(cx + 3 * d[0], 0, w - 1))]
        ends.append((np.array([cx, cy], np.float32), d.astype(np.float32), width, ink, region))
    pairs = []
    for i in range(len(ends)):
        for j in range(i + 1, len(ends)):
            pi, di, wi, _, ri = ends[i]
            pj, dj, wj, _, rj = ends[j]
            if ri != rj:            # only across the same cleared label
                continue
            v = pj - pi
            dist = float(np.hypot(*v))
            if dist < 3 or dist > max_gap:
                continue
            u = v / dist
            ang_i = math.degrees(math.acos(float(np.clip(np.dot(di, u), -1, 1))))
            ang_j = math.degrees(math.acos(float(np.clip(np.dot(dj, -u), -1, 1))))
            if ang_i > max_angle or ang_j > max_angle or abs(wi - wj) > 1.2:
                continue
            # each end's line, carried on, passes near the other end
            off = max(abs(float(di[0] * v[1] - di[1] * v[0])), abs(float(dj[0] * v[1] - dj[1] * v[0])))
            if off > 0.3 * dist + 3:
                continue
            pairs.append((ang_i + ang_j + 0.15 * dist + 2 * off, i, j))
    used = set()
    S = 4
    cov = np.zeros((h * S, w * S), np.uint8)
    inks = []
    for _c, i, j in sorted(pairs):
        if i in used or j in used:
            continue
        used |= {i, j}
        pi, di, wi, ki, _ = ends[i]
        pj, dj, wj, kj, _ = ends[j]
        dist = float(np.hypot(*(pj - pi)))
        p0, p1, p2, p3 = pi, pi + di * dist / 3, pj + dj * dist / 3, pj
        t = np.linspace(0, 1, 40)[:, None]
        curve = ((1 - t) ** 3) * p0 + 3 * ((1 - t) ** 2) * t * p1 + 3 * (1 - t) * t * t * p2 + t ** 3 * p3
        cv2.polylines(cov, [np.round((curve + 0.5) * S - 0.5).astype(np.int32)], False, 255,
                      thickness=max(1, int(round((wi + wj) / 2 * S))), lineType=cv2.LINE_AA)
        inks.append((ki + kj) / 2)
    # roads that end at a town under the name meet there at an angle: two ends whose
    # lines, carried on straight, cross a little way into the cleared name are carried to
    # that crossing; an end still left goes straight on until it meets a line (the town's
    # other road, its circle), when that is near
    rest = [k for k in range(len(ends)) if k not in used]
    segs = []
    for a_ in range(len(rest)):
        for b_ in range(a_ + 1, len(rest)):
            i, j = rest[a_], rest[b_]
            if i in used or j in used or ends[i][4] != ends[j][4]:
                continue
            pi, di = ends[i][0], ends[i][1]
            pj, dj = ends[j][0], ends[j][1]
            den = float(di[0] * dj[1] - di[1] * dj[0])
            if abs(den) < 0.35:         # nearly parallel: no crossing to meet at
                continue
            v = pj - pi
            ti = float(v[0] * dj[1] - v[1] * dj[0]) / den
            tj = float(v[0] * di[1] - v[1] * di[0]) / den
            if not (2 < ti < 22 and 2 < tj < 22):
                continue
            x = pi + di * ti
            if not hole[int(np.clip(x[1], 0, h - 1)), int(np.clip(x[0], 0, w - 1))]:
                continue
            used |= {i, j}
            segs += [(pi, x, ends[i][2], ends[i][3]), (pj, x, ends[j][2], ends[j][3])]
    cur = out.astype(np.float32).mean(2)
    for k in ([] if not extend else range(len(ends))):
        if k in used:
            continue
        pk, dk_, wk, kk, _ = ends[k]
        for t_ in np.arange(2, 26, 0.5):
            q = pk + dk_ * t_
            qx, qy = int(round(float(q[0]))), int(round(float(q[1])))
            if not (0 <= qx < w and 0 <= qy < h):
                break
            if not hole[qy, qx] and t_ > 3:
                # out of the cleared name: a line here is what it was heading for
                if (light[qy, qx] - cur[qy, qx]) / max(light[qy, qx], 4) > 0.3:
                    segs.append((pk, q, wk, kk))
                break
            if hole[qy, qx] and (light[qy, qx] - cur[qy, qx]) / max(light[qy, qx], 4) > 0.3 and t_ > 3:
                segs.append((pk, q, wk, kk))       # a line drawn back across the name
                break
    for p0, p1, wd, kk in segs:
        cv2.line(cov, tuple(np.round((p0 + 0.5) * S - 0.5).astype(int)), tuple(np.round((p1 + 0.5) * S - 0.5).astype(int)),
                 255, thickness=max(1, int(round(wd * S))), lineType=cv2.LINE_AA)
        inks.append(kk)
    if not inks:
        return out
    c = cv2.resize(cov.astype(np.float32) / 255, (w, h), interpolation=cv2.INTER_AREA)
    c *= cv2.dilate(hole.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(np.float32)
    ink = np.median(np.array(inks), 0)
    res = out.astype(np.float32) * (1 - c[..., None]) + ink[None, None] * c[..., None]
    return np.clip(res, 0, 255).astype(out.dtype)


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
    force = np.zeros(g.shape, np.uint8) if force is None else force
    big = force == 2
    plain = force == 3
    force = (force > 0) & ~plain
    inside |= plain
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
        # (the slope of the light itself: a closing wider than any block of type lifts the
        # print out, so a dense block of bold type is not taken for a shadow)
        sm = cv2.GaussianBlur(cv2.morphologyEx(g8, cv2.MORPH_CLOSE, np.ones((41, 41), np.uint8)).astype(np.float32), (0, 0), 10)
        gx = cv2.Sobel(sm, cv2.CV_32F, 1, 0, ksize=5) / 48
        gy = cv2.Sobel(sm, cv2.CV_32F, 0, 1, ksize=5) / 48
        steep = cv2.GaussianBlur(np.clip((np.hypot(gx, gy) / np.maximum(sm, 8) - 0.012) / 0.012, 0, 1), (0, 0), 4)
        wv = cv2.GaussianBlur(np.abs(gx) / (np.abs(gx) + np.abs(gy) + 1e-4), (0, 0), 6)
        light = steep * (wv * cv_ + (1 - wv) * ch_) + (1 - steep) * light
        # in a block of bold type, and beside a big initial, the print is near half of any
        # window and both come out grey (the repair showed as grey blocks): a closing a
        # little wider than a stroke lifts the type out and still follows a shadow's slope
        # (not in the steep shadows, where it would reach across into the light)
        c15 = cv2.GaussianBlur(cv2.morphologyEx(
            g8, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))).astype(np.float32), (0, 0), 3)
        light = steep * light + (1 - steep) * np.maximum(light, c15)
    light = np.maximum(cv2.GaussianBlur(light, (0, 0), 2), 4)
    rules = rule_mask(img, rule_len, rule_h) if rule_len else np.zeros(g.shape, bool)
    if vrules:
        # the column rules too, where an erased area runs along one
        rules |= rule_mask(img.transpose(1, 0, 2), rule_len * 4, rule_h).T
    ink = ((light - g) / light > thresh) & inside & ~(rules & ~(force | plain))
    paperw = ~(cv2.dilate((ink | rules).astype(np.uint8), np.ones((3, 3), np.uint8), iterations=grow + 1) > 0)
    if paper != 'median':
        # the paper to take the colour from is the paper of this area: across its rules
        # lie the next column and the shadow at the slice's edge
        paperw &= cv2.dilate(inside.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    pw = paperw.astype(np.float32)
    colour = _normconv(f / light[..., None], pw, ((40, 0), (12, 0.1)))
    # far from any clean paper of the area, the paper's colour in general
    far = cv2.GaussianBlur(pw, (0, 0), 40) < 1e-3
    if far.any() and pw.any():
        colour[far] = np.median((f / light[..., None])[pw > 0], axis=0)
    est = colour * light[..., None]
    if paper != 'median':
        # ...but at full scale, where there is paper a few pixels clear of the print, that
        # is the colour to use (the fringe right round the letters is brighter than
        # paper); inside a block of body type there is none, and the median light stays
        # (relative to the light: the paper nearby may lie in a shadow, or out of one)
        near = _normconv(f / light[..., None], pw, ((10, 0), (5, 0.15), (2.5, 0.3))) * light[..., None]
        a = np.clip(cv2.GaussianBlur(pw, (0, 0), 10) / 0.12, 0, 1)[..., None]
        est = near * a + est * (1 - a)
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
        rep &= ~(cv2.dilate(force.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0)
    if plain.any():
        rep |= (cv2.dilate((ink & plain).astype(np.uint8), np.ones((3, 3), np.uint8), iterations=max(1, grow)) > 0) & plain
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
    if force.any():
        # the map labels, stroke by stroke, and the roads and rivers that ran through them
        out, hole = clear_strokes(out, img, force, big)
        out = out.astype(np.float32)
    # deep in the view's vignette the paper is too dark to rebuild (and the print there
    # is barely visible): fade back to the untouched image
    t = np.clip((light - 6) / 10, 0, 1)[..., None]
    out = out * t + f * (1 - t)
    return np.clip(out, 0, 255).astype(np.uint8)


def erase_band(img, rects, seed=4):
    """Lines of small type in the whole-page view, each in a strip a few pixels high,
    often between two printed rules: every row of the box that is a rule (dark almost
    the whole way across) is kept; the rest is laid afresh with the paper of the strip
    and the rows next to it (the pixels clear of any print), with the paper's grain."""
    import cv2
    import numpy as np
    f = img.astype(np.float32)
    g = f.mean(2)
    H, W = g.shape
    out = f.copy()
    rng = np.random.default_rng(seed)
    for x0, y0, x1, y1 in rects:
        # (a little wider: the measured boxes cut off the last letter's edge)
        x0, x1 = max(0, int(np.floor(x0)) - 6), min(W, int(np.ceil(x1)) + 6)
        y0, y1 = max(0, int(np.floor(y0))), min(H, int(np.ceil(y1)))
        if x1 - x0 < 3 or y1 - y0 < 2:
            continue
        m = 5
        bx0, bx1, by0, by1 = max(0, x0 - 12), min(W, x1 + 12), max(0, y0 - m), min(H, y1 + m)
        sg = g[by0:by1, bx0:bx1]
        sf = f[by0:by1, bx0:bx1]
        # the paper level along the strip: a high percentile over a few columns
        top = cv2.GaussianBlur(np.percentile(sg, 90, axis=0).astype(np.float32)[None], (0, 0), 6)[0]
        dark = sg < 0.86 * top[None]
        # (a rule runs on past the box at both ends, and has no gaps; a line of bold type
        # can be dark most of the way across its box, but not beyond it)
        rule_row = dark.mean(1) > 0.92
        # (and a column rule, dark down the whole strip, the same)
        rule_col = dark.mean(0) > 0.8
        paper = ~(cv2.dilate(dark.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & ~rule_row[:, None] & ~rule_col[None]
        est = _normconv(sf, paper.astype(np.float32), ((16, 0), (8, 0.05), (4, 0.15)))
        hp = (sg - cv2.GaussianBlur(sg, (0, 0), 1.5))[paper]
        amount = min(4.0, 1.4826 * float(np.median(np.abs(hp)))) if hp.size > 20 else 2.0
        est = est + rng.normal(0, amount, sg.shape).astype(np.float32)[..., None] * 0.7
        rows = np.arange(by0, by1)
        sel = np.zeros(sg.shape, bool)
        sel[(rows >= y0) & (rows < y1)] = True
        sel[:, :max(0, x0 - bx0)] = False
        sel[:, x1 - bx0:] = False
        sel &= ~rule_row[:, None]
        sel &= ~(cv2.dilate(rule_col.astype(np.uint8)[None], np.ones((1, 3), np.uint8))[0] > 0)[None]
        o = out[by0:by1, bx0:bx1]
        o[sel] = est[sel]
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


LAMA_MODEL_URL = 'https://huggingface.co/Carve/LaMa-ONNX/resolve/main/lama_fp32.onnx'


def lama_fill(img, mask, scale=2.0):
    """The masked pixels filled by the LaMa inpainting model (tools/lama.py, run with the
    Python named by TLE_LAMA_PYTHON or build/venv-lama; the model at TLE_LAMA_MODEL or
    build/models/lama_fp32.onnx). Results are kept in build/cache/lama by the hash of the
    input, so the model runs once per picture."""
    import hashlib
    import os
    import subprocess
    import tempfile
    from pathlib import Path
    import cv2
    import numpy as np
    key = hashlib.sha1(img.tobytes() + np.packbits(mask).tobytes() + str((img.shape, scale)).encode()).hexdigest()
    cache = common.BUILD_DIR / 'cache' / 'lama' / f'{key}.png'
    if not cache.exists():
        py = os.environ.get('TLE_LAMA_PYTHON') or next(
            (str(p) for p in (common.BUILD_DIR / 'venv-lama' / 'Scripts' / 'python.exe',
                              common.BUILD_DIR / 'venv-lama' / 'bin' / 'python') if p.exists()), None)
        model = Path(os.environ.get('TLE_LAMA_MODEL') or common.BUILD_DIR / 'models' / 'lama_fp32.onnx')
        if py and not model.exists():
            import urllib.request
            model.parent.mkdir(parents=True, exist_ok=True)
            print(f'downloading the inpainting model: {LAMA_MODEL_URL}')
            urllib.request.urlretrieve(LAMA_MODEL_URL, str(model) + '.part')
            os.replace(str(model) + '.part', model)
        if not py or not model.exists():
            raise RuntimeError('the newspaper map needs the LaMa inpainting model: see docs/TECHNICAL.md '
                               f'(a Python with onnxruntime in build/venv-lama, the model from {LAMA_MODEL_URL} '
                               'in build/models)')
        cache.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as td:
            src, msk = Path(td) / 'in.png', Path(td) / 'mask.png'
            cv2.imwrite(str(src), img)
            cv2.imwrite(str(msk), mask.astype(np.uint8) * 255)
            subprocess.run([py, str(common.ROOT / 'tools' / 'lama.py'), str(model), str(src), str(msk), str(cache),
                            str(scale)], check=True)
    out = cv2.imread(str(cache), cv2.IMREAD_COLOR).astype(np.float32)
    # the model draws the lines it carries on a little grey and leaves a faint haze where
    # letters were: inside the filled area, dark strokes are brought to the print's depth
    # and the haze lifted to the paper (relative to the paper level round them)
    g = out.mean(2)
    lt = cv2.GaussianBlur(cv2.morphologyEx(np.clip(g, 0, 255).astype(np.uint8), cv2.MORPH_CLOSE,
                                           cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))).astype(np.float32), (0, 0), 1.5)
    r = np.clip(g / np.maximum(lt, 4), 0, 1.2)
    t = np.clip((r - 0.72) / (0.9 - 0.72), 0, 1)
    t = t * t * (3 - 2 * t)
    nr = np.clip(1 - (1 - r) * (1.7 * (1 - t) + 0.35 * t), 0.12, 1.05)
    k = 1 + (nr / np.maximum(r, 1e-3) - 1) * cv2.GaussianBlur(mask.astype(np.float32), (0, 0), 1)
    return np.clip(out * k[..., None], 0, 255).astype(np.uint8)


def _view_clean(name, img, paper):
    """A view of the page with its print taken off (the map's things kept)."""
    import cv2
    import numpy as np
    h, w = img.shape[:2]
    M = np.array(paper['views'][name], np.float64)
    vp = {'rules': [M[0, 0] * r + M[0, 2] for r in paper.get('rules', [])]}
    keep = []
    for k in paper.get('keep', []):
        p0 = M @ np.array([k[0], k[1], 1.0])
        p1 = M @ np.array([k[2], k[3], 1.0])
        keep.append([p0[0], p0[1], p1[0], p1[1]])
    vkeep = paper.get('view_keep', {}).get(name, [])
    force = force_mask(img, paper, lambda x, y: tuple(M @ np.array([x, y, 1.0])))
    if name in paper.get('lama', []):
        # a map: its names taken off by an inpainting model, which carries the roads,
        # rivers and borders on through where the letters were and keeps the paper's grain
        # (made by hand, stroke by stroke, the repair always left traces or broke lines)
        g = img.astype(np.float32).mean(2)
        lt = cv2.GaussianBlur(cv2.morphologyEx(np.clip(g, 0, 255).astype(np.uint8), cv2.MORPH_CLOSE,
                                               cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))).astype(np.float32), (0, 0), 1.5)
        dk = (lt - g) / np.maximum(lt, 4)
        zone = cv2.dilate((force > 0).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        for x0, y0, x1, y1 in paper.get('lama_add', {}).get(name, []):
            # print left out of the labels (a place name not translated)
            zone[y0:y1, x0:x1] = True
        mask = cv2.dilate(((dk > 0.06) & zone).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))) > 0
        # the map's frame and the page's rules: long straight dark runs, never letters
        d8 = (dk > 0.25).astype(np.uint8)
        runs = (cv2.morphologyEx(d8, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (41, 1)))
                | cv2.morphologyEx(d8, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 41))))
        mask &= ~(cv2.dilate(runs, np.ones((3, 3), np.uint8)) > 0)
        # the thick borders and rivers (beaded lines the model cannot draw again) where a
        # name lies on them: the thick strokes that carry on outside the names' area
        thick = cv2.morphologyEx((dk > 0.3).astype(np.uint8), cv2.MORPH_OPEN,
                                 cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (4, 4)))
        n_, lab_, st_, _ = cv2.connectedComponentsWithStats(thick)
        out_ = np.bincount(lab_[~mask], minlength=n_)
        ids = [i for i in range(1, n_) if st_[i, 4] >= 40 and out_[i] >= 25 and max(st_[i, 2], st_[i, 3]) >= 25]
        mask &= ~(cv2.dilate(np.isin(lab_, ids).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
        img = lama_fill(img, mask)
        # what the model drew as loose bits (a stroke of a road it could not carry on,
        # the stub of a letter): small dark pieces lying mostly inside the filled area,
        # joined to no line outside it, are filled once more
        g2 = img.astype(np.float32).mean(2)
        lt2 = cv2.GaussianBlur(cv2.morphologyEx(np.clip(g2, 0, 255).astype(np.uint8), cv2.MORPH_CLOSE,
                                                cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))).astype(np.float32), (0, 0), 1.5)
        d2 = ((lt2 - g2) / np.maximum(lt2, 4) > 0.15).astype(np.uint8)
        n_, lab_, st_, _ = cv2.connectedComponentsWithStats(d2)
        out_ = np.bincount(lab_[~(cv2.dilate(mask.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)], minlength=n_)
        loose = np.isin(lab_, [i for i in range(1, n_) if out_[i] <= 0.35 * st_[i, 4] and st_[i, 4] < 150])
        if loose.any():
            img = lama_fill(img, cv2.dilate(loose.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))) > 0)
        force = None
        # (the map's frame lies on the edge of its kept area: kept with it)
        keep = [[k[0] - 4, k[1] - 4, k[2] + 4, k[3] + 4] for k in keep]
    return erase(img, column_rects(vp, 0, w, h, pad=2), keep + vkeep, thresh=paper.get('view_thresh', 0.1), kernel=21,
                 rule_len=0, paper='median', grow=2, force=force, whole=paper.get('view_whole', True))


def render_image(name, img, paper, cov, origin, cov_heads=None, cov_labels=None, src_img=None):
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
        # (a line of small type between two rules: laid afresh from the paper rows of its
        # own strip, the rules kept; patched letter by letter it left a grey mottled band)
        clean = erase_band(img, rects)
        if solid:
            clean = erase_solid(clean, solid)
        return lay_ink(clean, part, ink, 0, paper.get('strength', 0.95), paper.get('mast_gamma', 0.7))
    # the far views lose their printed rules with the type: draw them back from the page
    src = cov.copy()
    for x0, y0, x1, y1 in paper.get('hrules', []):
        src[max(0, y0 - origin[1]):y1 - origin[1], max(0, x0 - origin[0]):x1 - origin[0]] = 1
    src = cv2.GaussianBlur(src, (0, 0), max(0.3, 0.45 / s)) if s < 1 else src
    part = cv2.warpAffine(src, T, (w, h), flags=cv2.INTER_LINEAR, borderValue=0)
    clean = _view_clean(name, img, paper)
    src = paper.get('map_from', {}).get(name)
    if src and src_img is not None:
        # a smaller view of a map that another view shows close up: the map's labels are
        # 2 or 3 pixels high here, too small to take off stroke by stroke without losing
        # the roads (carrying the close-up's changes over as a ratio left the letters'
        # blurred outlines): the close-up's repaired map is laid in, made as soft as this
        # view, under this view's own light
        Ms = np.array(paper['views'][src], np.float64)
        Tm = np.vstack([M, [0, 0, 1]]) @ np.linalg.inv(np.vstack([Ms, [0, 0, 1]]))
        sc = float(np.sqrt(abs(np.linalg.det(Tm[:2, :2]))))

        def down(a):
            a = cv2.GaussianBlur(a, (0, 0), 0.45 / sc) if sc < 1 else a
            return cv2.warpAffine(a, Tm[:2], (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        so = down(src_img.astype(np.float32))
        # the close-up's repaired map as print over its own paper (its light, vignette
        # and all, divided out at its own size), to be laid on this view's paper
        cl = _view_clean(src, src_img, paper).astype(np.float32)
        gcl = cl.mean(2)
        lcl = cv2.GaussianBlur(cv2.morphologyEx(np.clip(gcl, 0, 255).astype(np.uint8), cv2.MORPH_CLOSE,
                                                cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))).astype(np.float32),
                               (0, 0), 1.5)
        rel = down(np.clip(gcl / np.maximum(lcl, 4), 0, 1.15))
        f0 = img.astype(np.float32)
        # the softness: the blur that brings the close-up's print nearest to this view's
        best = None
        for sg in (0, 0.3, 0.5, 0.7, 0.9, 1.1):
            t = cv2.GaussianBlur(so, (0, 0), sg) if sg else so
            d = float(np.mean(np.abs(t[h // 4:3 * h // 4, w // 8:w // 2] - f0[h // 4:3 * h // 4, w // 8:w // 2])))
            if best is None or d < best[0]:
                best = (d, sg)
        if best[1]:
            rel = cv2.GaussianBlur(rel, (0, 0), best[1])
        # this view's own paper: what is not print here, spread under its labels
        g0 = f0.mean(2)
        pap = (cv2.medianBlur(np.clip(g0, 0, 255).astype(np.uint8), 9).astype(np.float32) - g0) < 8
        pap = cv2.erode(pap.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        lv = _normconv(f0, pap.astype(np.float32), ((12, 0), (6, 0.05)))
        moved = np.clip(lv * rel[..., None], 0, 255)
        area = np.zeros(src_img.shape[:2], np.float32)
        for k in paper.get('keep', []):
            p0 = Ms @ np.array([k[0], k[1], 1.0])
            p1 = Ms @ np.array([k[2], k[3], 1.0])
            area[max(0, int(p0[1])):int(p1[1]), max(0, int(p0[0])):int(p1[0])] = 1
        aw = cv2.warpAffine(area, Tm[:2], (w, h), flags=cv2.INTER_LINEAR, borderValue=0)
        aw = cv2.GaussianBlur(cv2.erode(aw, np.ones((5, 5), np.uint8)), (0, 0), 1.5)[..., None]
        clean = (clean.astype(np.float32) * (1 - aw) + moved * aw).astype(clean.dtype)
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
            src = paper.get('map_from', {}).get(name)
            src_img = cv2.imdecode(np.frombuffer(z.read(f'EN/{src}.BG')[16:], np.uint8), cv2.IMREAD_COLOR) if src else None
            res = render_image(name, img, paper, cov, origin, cov_heads, cov_labels, src_img)
            ok, enc = cv2.imencode('.jpg', res, [cv2.IMWRITE_JPEG_QUALITY, 92])
            if not ok:
                raise ValueError('JPEG encoding failed')
            out[entry] = data[:16] + enc.tobytes()
    return out
