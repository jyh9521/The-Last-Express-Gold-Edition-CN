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
}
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


def wrap(text, font, width, indent=0):
    """Chinese line breaking: Latin words and numbers stay whole, no closing punctuation
    at a line start or opening punctuation at a line end. Returns [(line, is_last)]."""
    out = []
    for para in text.split('\n'):
        toks = TOKEN.findall(para)
        cur, w0 = '', indent
        for t in toks:
            if cur == '' and t == ' ':
                continue
            if cur and font.getlength(cur + t) > width - w0 and t[0] not in NO_START and cur[-1] not in NO_END:
                out.append((cur.rstrip(), False, w0))
                cur, w0 = t.lstrip(), 0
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


def page_canvas(paper, texts):
    """Coverage (0..1) of the Chinese for the whole page, page pixels, plus its origin."""
    import numpy as np
    from PIL import Image, ImageDraw
    x0, y0, x1, y1 = paper['extent']
    S = 2         # typeset at twice the page scale, then reduce (smoother small type)
    canvas = Image.new('L', ((x1 - x0) * S, (y1 - y0) * S), 0)
    d = ImageDraw.Draw(canvas)
    body = paper.get('body', {'size': 15, 'min_lead': 1.2, 'max_lead': 1.75})
    for it in paper['items']:
        text = texts.get(it['id'])
        if not text:
            continue
        kind = it['kind']
        fname, weight, rel, centred = KINDS[kind]
        weight = it.get('weight', weight)
        rx0, ry0, rx1, ry1 = it['rect']
        if kind in ('body', 'line'):
            size = it.get('size', body['size'])
            while True:
                font = _font(fname, size * S, weight)
                indent = it.get('indent', 2 if kind == 'body' else 0) * size * S
                lines = wrap(text, font, (rx1 - rx0) * S, indent)
                n = len(lines)
                h = ry1 - ry0
                lead = (h - size) / (n - 1) if n > 1 else size
                if lead >= size * body.get('min_lead', 1.2) or size <= 9:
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
            if centred and it.get('align') != 'left':
                x = ((rx0 + rx1) / 2 - x0) * S - w / 2
            else:
                x = (rx0 - x0) * S
            ty = (cy + i * pitch - y0) * S
            bb = font.getbbox('国')
            d.text((x, ty - (bb[1] + bb[3]) / 2), ln, font=font, fill=255)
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


def erase(img, rects, keep_rects=(), thresh=0.14, kernel=9, rule_len=28, rule_h=5, seed=1, paper='close', grow=5):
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
    # the light: the median of a window is the paper (print covers well under half of
    # it), follows a vignette's slope, and includes the slight brightening the image's
    # sharpening gave the paper round the print, so the repair matches what surrounds it
    k = kernel if paper == 'median' else 31
    light = cv2.medianBlur(np.clip(g, 0, 255).astype(np.uint8), k).astype(np.float32)
    light = np.maximum(cv2.GaussianBlur(light, (0, 0), 2), 4)
    rules = rule_mask(img, rule_len, rule_h) if rule_len else np.zeros(g.shape, bool)
    ink = ((light - g) / light > thresh) & inside & ~rules
    paperw = ~(cv2.dilate((ink | rules).astype(np.uint8), np.ones((3, 3), np.uint8), iterations=grow + 1) > 0)
    pw = paperw.astype(np.float32)
    colour = _normconv(f / light[..., None], pw, ((40, 0), (12, 0.1)))
    est = colour * light[..., None]
    if paper != 'median':
        # ...but at full scale, where there is paper a few pixels clear of the print, that
        # is the colour to use (the fringe right round the letters is brighter than
        # paper); inside a block of body type there is none, and the median light stays
        near = _normconv(f, pw, ((10, 0), (5, 0.15), (2.5, 0.3)))
        a = np.clip(cv2.GaussianBlur(pw, (0, 0), 10) / 0.12, 0, 1)[..., None]
        est = near * a + est * (1 - a)
    rep = (cv2.dilate(ink.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=grow) > 0) & inside & ~rules
    for x0, y0, x1, y1 in keep_rects:
        rep[max(0, int(y0)):int(y1), max(0, int(x0)):int(x1)] = False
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


def lay_ink(clean, cov, ink, blur=0.35, strength=0.95, gamma=1.0):
    """Darken the repaired image by the coverage, towards the ink colour, scaled by the
    paper's own light (the vignette of the view darkens the ink too)."""
    import cv2
    import numpy as np
    if blur:
        cov = cv2.GaussianBlur(cov, (0, 0), blur)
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


def render_image(name, img, paper, cov, origin, cov_heads=None):
    import cv2
    import numpy as np
    ink = paper.get('ink', [34, 30, 26])
    h, w = img.shape[:2]
    if name in paper['slices']:
        ox, oy = paper['slices'][name]
        keep = [[k[0] - ox, k[1] - oy, k[2] - ox, k[3] - oy] for k in paper.get('keep', [])]
        clean = erase(img, column_rects(paper, ox, w, h), keep)
        # the slice's window on the page canvas
        part = np.zeros((h, w), np.float32)
        cx0, cy0 = ox - origin[0], oy - origin[1]
        sx0, sy0 = max(0, -cx0), max(0, -cy0)
        ex, ey = min(w, cov.shape[1] - cx0), min(h, cov.shape[0] - cy0)
        if ex > sx0 and ey > sy0:
            part[sy0:ey, sx0:ex] = cov[cy0 + sy0:cy0 + ey, cx0 + sx0:cx0 + ex]
        for k in keep:
            x0, y0 = max(0, int(k[0])), max(0, int(k[1]))
            part[y0:int(k[3]), x0:int(k[2])] = 0
        return lay_ink(clean, part, ink, paper.get('blur', 0.35), paper.get('strength', 0.95))
    M = np.array(paper['views'][name], np.float64)
    # page -> view, with the canvas origin folded in
    T = M @ np.array([[1, 0, origin[0]], [0, 1, origin[1]], [0, 0, 1]], np.float64)
    s = float(np.sqrt(abs(np.linalg.det(M[:, :2]))))
    if s < 0.3 and cov_heads is not None:
        # the whole-page view: body type is a grey texture of 2-pixel letters there, so
        # only the headings (still legible) are replaced
        rects = []
        for it in paper['items']:
            if it['kind'] in ('body', 'line'):
                continue
            x0, y0, x1, y1 = it['rect']
            p0 = M @ np.array([x0, y0, 1.0])
            p1 = M @ np.array([x1, y1, 1.0])
            rects.append([p0[0] - 1, p0[1] - 1, p1[0] + 1, p1[1] + 1.5])
        src = cv2.GaussianBlur(cov_heads, (0, 0), 0.45 / s)
        part = cv2.warpAffine(src, T, (w, h), flags=cv2.INTER_LINEAR, borderValue=0)
        clean = erase(img, rects, thresh=0.1, kernel=5, rule_len=0, grow=1)
        return lay_ink(clean, part, ink, 0, paper.get('strength', 0.95), paper.get('view_gamma', 0.7))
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
    clean = erase(img, column_rects(vp, 0, w, h, pad=2), keep + vkeep, thresh=paper.get('view_thresh', 0.1), kernel=21, rule_len=0, paper='median', grow=2)
    for k in keep + vkeep:
        x0, y0 = max(0, int(k[0])), max(0, int(k[1]))
        part[y0:int(k[3]), x0:int(k[2])] = 0
    return lay_ink(clean, part, ink, paper.get('view_blur', 0.25), paper.get('strength', 0.95), paper.get('view_gamma', 0.7))


def build(z, targets):
    """{BG.zip entry: new bytes} for every newspaper image. targets: {catalog id: text}."""
    import cv2
    import numpy as np
    out = {}
    for pname, paper in sorted(load().items()):
        texts = {it['id']: targets.get(f'bg:news-{pname}:{it["id"]}') for it in paper['items']}
        if not any(texts.values()):
            continue
        cov, origin = page_canvas(paper, texts)
        cov_heads, _ = page_canvas(paper, {k: v for k, v in texts.items()
                                           if next(i for i in paper['items'] if i['id'] == k)['kind'] not in ('body', 'line')})
        for name in sorted(list(paper['slices']) + list(paper.get('views', {}))):
            entry = f'EN/{name}.BG'
            data = z.read(entry)
            img = cv2.imdecode(np.frombuffer(data[16:], np.uint8), cv2.IMREAD_COLOR)
            res = render_image(name, img, paper, cov, origin, cov_heads)
            ok, enc = cv2.imencode('.jpg', res, [cv2.IMWRITE_JPEG_QUALITY, 92])
            if not ok:
                raise ValueError('JPEG encoding failed')
            out[entry] = data[:16] + enc.tobytes()
    return out
