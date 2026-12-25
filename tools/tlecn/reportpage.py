"""The two conductor's report pages with the passenger lists (BG.zip EN/pass1, EN/pass2).

They are a printed form filled in by stamp, typewriter and pen, and lie half in shadow, so
they are set here instead of by pagetext:

1. only strokes inside the areas listed in PAGES are taken out. Each hole is filled as a
   membrane (every pixel the mean of its neighbours) stretched from the clean paper round
   it, so the light runs on without steps, and gets the grain of a blank part of the sheet;
2. where a Chinese label is shorter than the French one, the dotted rule after it is carried
   on with a stretch of the original rule;
3. the type is drawn at SCALE times the size and brought down to the page, then lightly
   sharpened like the scan: printed headings and slanted labels in a sans serif, stamp and
   typing slightly uneven, the last remark by hand;
4. stamps, numbers, row letters and signatures of the original are left alone.

Coordinates are image pixels. Both sheets carry the same printed form, moved by `shift`.
"""

SCALE = 8
SERIF, SANS = 'NotoSerifSC[wght].ttf', 'NotoSansSC[wght].ttf'
# (Long Cang, the hand of the other pages, writes some characters in their traditional form)
HAND = 'MaShanZheng-Regular.ttf'

HEAD = {'font': SANS, 'weight': 900, 'ink': .95}
LABEL = {'font': SANS, 'weight': 500, 'ink': .95, 'slant': .18}
STAMP = {'font': SANS, 'weight': 700, 'ink': .85, 'jitter': .35, 'uneven': .25}
TYPED = {'font': SERIF, 'weight': 680, 'size': 11.5, 'jitter': .22, 'uneven': .14}
PEN = {'font': HAND, 'ink': .95, 'jitter': .4}

# the printed form, on the pass1 sheet: [x0, y0, x1, y1] to clear
FORM_ERASE = [
    [70, 8, 406, 49], [84, 58, 216, 71], [216, 60, 322, 74],
    [66, 78, 106, 91], [66, 93, 111, 105], [66, 107, 148, 120],
    [217, 78, 296, 92], [217, 93, 266, 105], [217, 108, 275, 119],
    [150, 125, 328, 139], [70, 150, 410, 163],
]
# block: (x, centre y, style); 'align' says what x is, 'width' spreads the text to that width
FORM_TEXT = {
    'h1': (239, 14.9, dict(HEAD, size=14.5, track=18.125, align='center')),
    'h2': (239, 27.4, dict(HEAD, size=8.8, weight=700, track=4.5, align='center')),
    'h3': (239, 41, dict(HEAD, size=13, track=7, align='center')),
    'f1': (200, 65, dict(LABEL, size=11.5, track=5, align='right')),
    'f2': (222, 67, dict(STAMP, size=13, track=9)),
    'f3': (66.5, 84.5, dict(LABEL, size=10.5, width=41.5)),
    'f5': (66.5, 99, dict(LABEL, size=10.5, width=41.5)),
    'f7': (66.5, 113.8, dict(LABEL, size=10.5, width=41.5)),
    'f4': (219, 84.5, dict(LABEL, size=11, width=36)),
    'f6': (219, 99, dict(LABEL, size=11, width=36)),
    'f8': (219, 113.8, dict(LABEL, size=11, width=36)),
    'f9': (239, 132.5, dict(HEAD, size=13.5, track=8, align='center')),
    'c1': (77, 156.3, dict(HEAD, size=11.5, weight=600, track=3)),
    'c2': (228, 156.3, dict(HEAD, size=11.5, weight=600, track=3)),
    'c3': (354, 156.3, dict(HEAD, size=11.5, weight=600, track=3)),
}
REMARKS = dict(HEAD, size=13.5, track=12, align='center')
PAGES = {
    'pass1': {
        'shift': 0,
        'sheet': [28, 9, 441],              # inside the printed border: left, top, right
        'corner': [408, 56],                # the turned corner: from this x, down to this y
        'erase': [[50, 163, 170, 241], [222, 163, 295, 241], [333, 163, 441, 241],
                  [50, 339, 170, 354], [222, 339, 295, 354], [333, 339, 441, 354],
                  [180, 408, 300, 423], [50, 423, 115, 438], [333, 423, 436, 438], [48, 437, 340, 452]],
        # dotted rules: rows y0..y1, copied from x0..x1 to x2..x3
        'rules': [[99, 103, 116, 210, 113, 118], [100, 103, 120, 200, 114, 121], [114, 118, 360, 398, 115, 151],
                  [85, 88, 370, 398, 257, 296], [100, 103, 280, 390, 257, 268], [114, 118, 360, 398, 257, 278],
                  [432, 436, 120, 330, 52, 121], [432, 436, 120, 330, 332, 434], [447, 451, 345, 428, 48, 346]],
        'columns': {'n1': 52, 'a1': 226, 't1': 336},
        'rows': [170.3, 189.7, 211.3, 234.3],
        'text': {'n2': (52, 346.8, TYPED), 'a2': (226, 346.8, TYPED), 't2': (336, 346.8, TYPED),
                 'o0': (239, 415, REMARKS), 'o1': (55, 428, TYPED), 'o2': (336, 428, TYPED), 'o3': (50, 443, TYPED)},
    },
    'pass2': {
        'shift': -3,
        'sheet': [31, 4, 443],
        'corner': [419, 56],
        'erase': [[46, 160, 222, 375], [222, 160, 312, 375], [331, 160, 444, 375], [46, 384, 425, 398],
                  [178, 405, 300, 420], [46, 420, 428, 436], [46, 436, 428, 450], [46, 450, 428, 471]],
        'rules': [[97, 100, 117, 195, 111, 118], [112, 115, 360, 395, 112, 146],
                  [82, 86, 150, 208, 254, 293], [97, 100, 277, 385, 254, 264], [112, 115, 360, 395, 254, 276],
                  [429, 433, 310, 425, 49, 427], [444, 448, 285, 425, 49, 427], [459, 463, 325, 425, 54, 427]],
        'columns': {'n1': 48.5, 'a1': 226, 't1': 333},
        'rows': [166.4, 185.2, 206.3, 227.3, 240.5, 261.4, 274.6, 296.4, 318.2, 331.2, 354.2, 367.4],
        'text': {'i1': (48.5, 390, TYPED), 'i2': (226, 390, TYPED), 'i3': (333, 390, TYPED),
                 'o0': (236, 412, REMARKS), 'o1': (49, 425, TYPED), 'o2': (49, 440, TYPED),
                 'o3': (76, 455.5, dict(PEN, size=16, track=.8))},
        # the ruled pen stroke through the last passenger, on the original's path
        'stroke': {'points': [[49, 390.1], [160, 390.4], [290, 390.6], [424, 391.1]], 'width': 1.35},
    },
}
GRAIN_FROM = [40, 362, 330, 402]            # blank paper on pass1


def _lib():
    import cv2
    import numpy as np
    return cv2, np


def paper_grain(pass1):
    """Fine texture of the blank part of the sheet, mirrored out to a whole page."""
    cv2, np = _lib()
    x0, y0, x1, y1 = GRAIN_FROM
    p = pass1.astype(np.float32)[y0:y1, x0:x1].mean(2)
    r = (p / cv2.GaussianBlur(p, (0, 0), 2.5) - 1)[3:-3, 3:-3]
    h, w = pass1.shape[:2]
    r = np.vstack([r, r[::-1]] * (h // (2 * r.shape[0]) + 1))
    r = np.hstack([r, r[:, ::-1]] * (w // (2 * r.shape[1]) + 1))
    return r[:h, :w]


def find_ink(img):
    """Pixels darker than the paper round them. In the shadow the scan's noise is as strong as
    faint ink, so what counts is how far a pixel lies below the usual level of its area."""
    cv2, np = _lib()
    g = cv2.GaussianBlur(img.mean(2), (0, 0), .7)
    paper = cv2.GaussianBlur(cv2.morphologyEx(g, cv2.MORPH_CLOSE, np.ones((9, 9))), (0, 0), 2)
    dark = (paper - g) / np.maximum(paper, 1)
    usual = cv2.medianBlur((np.clip(dark, 0, 1) * 255).astype(np.uint8), 41).astype(np.float32) / 255
    return (dark - np.minimum(usual, .12) > .085) & (paper - g > 2.5)


def clear(img, areas, spec, grain):
    """Returns (page without the writing in `areas`, the paper's light and colour alone)."""
    cv2, np = _lib()

    def grow(m, n):
        return cv2.dilate(m.astype(np.uint8), np.ones((n, n), np.uint8)) > 0

    def average(src, weight, sigma):
        w = cv2.GaussianBlur(weight, (0, 0), sigma)
        return cv2.GaussianBlur(src * weight[..., None], (0, 0), sigma) / np.maximum(w, 1e-4)[..., None], w

    ink = find_ink(img)
    region = np.zeros(ink.shape, bool)
    for x0, y0, x1, y1 in areas:
        region[y0:y1, x0:x1] = True
    hole = grow(region & ink, 7) & region
    dirty = grow(ink, 5) | grow(hole, 3)
    sheet = np.zeros(ink.shape, bool)
    left, top, right = spec['sheet']
    sheet[top:, left:right] = True
    sheet[:spec['corner'][1], spec['corner'][0]:] = False
    known = sheet & ~dirty
    ok = known.astype(np.float32)
    paper = None
    for sigma in (14, 8, 5):
        est, w = average(img, ok, sigma)
        q = np.clip((w - .06) / .2, 0, 1)[..., None]
        paper = est if paper is None else paper * (1 - q) + est * q
    paper = np.where(known[..., None], average(img, ok, 2.2)[0], paper)
    # the membrane, coarse steps first so the light crosses wide holes quickly
    unknown = (hole | (dirty & sheet))[..., None]
    for step in (8, 4, 2, 1) * 2:
        for _ in range(250):
            mean = (np.roll(paper, step, 0) + np.roll(paper, -step, 0)
                    + np.roll(paper, step, 1) + np.roll(paper, -step, 1)) / 4
            paper = np.where(unknown, mean, paper)
    fill = paper * (1 + .75 * grain[..., None])
    edge = cv2.GaussianBlur(hole.astype(np.float32), (0, 0), .6) * region
    a = np.where(hole, 1, edge)[..., None]
    return img * (1 - a) + fill * a, paper


def carry_rule(out, img, paper, rule):
    """Continue a dotted rule: its darkness over x0..x1, back and forth, laid on x2..x3."""
    _, np = _lib()
    y0, y1, x0, x1, x2, x3 = rule
    dark = np.clip(img[y0:y1, x0:x1] / np.maximum(paper[y0:y1, x0:x1], 1), 0, 1).min(2)
    n = x1 - x0
    idx = [i % (2 * n) for i in range(x3 - x2)]
    idx = [i if i < n else 2 * n - 1 - i for i in idx]
    out[y0:y1, x2:x3] = np.minimum(out[y0:y1, x2:x3], paper[y0:y1, x2:x3] * dark[:, idx][..., None])


def reduce(im):
    """A drawing at SCALE times the size -> coverage 0..1 per page pixel."""
    _, np = _lib()
    w, h = im.width // SCALE, im.height // SCALE
    return np.asarray(im, np.float32).reshape(h, SCALE, w, SCALE).mean((1, 3)) / 255


def set_text(cover, text, x, cy, fonts_dir, rng, font, size, weight=None, track=0, align='left', width=None,
             ink=1.0, slant=0, jitter=0, uneven=0):
    """Add a line of text to the coverage map. jitter: pixels a character may sit off the
    line; uneven: how much weaker a strike may be; slant: sideways shift per pixel of height."""
    cv2, np = _lib()
    from PIL import Image, ImageDraw
    from .pagetext import covered, load_font
    path = str(fonts_dir / font)
    lacking = [c for c in text if c not in '·—' and c not in covered(path)]
    if lacking:
        raise ValueError(f'{font} has no {"".join(lacking)}')
    f = load_font(path, round(size * SCALE), weight)
    adv = [size * .42 if c == '·' else f.getlength(c) / SCALE for c in text]
    if width is not None:
        track = (width - sum(adv)) / max(len(text) - 1, 1)
    total = sum(adv) + track * (len(text) - 1)
    x -= {'left': 0, 'center': total / 2, 'right': total}[align]
    x0, y0 = int(x) - 8, max(0, int(cy - size) - 4)
    w, h = int(total) + 20, int(size * 2) + 8
    line = np.zeros((h, w), np.float32)
    box = f.getbbox('国', anchor='ls')         # Chinese is centred on the line by its square
    for c, a in zip(text, adv):
        im = Image.new('L', (w * SCALE, h * SCALE), 0)
        d = ImageDraw.Draw(im)
        dx, dy = (rng.normal(0, jitter * .5), rng.normal(0, jitter)) if jitter else (0, 0)
        px, py, pw = (x - x0 + dx) * SCALE, (cy - y0 + dy) * SCALE, a * SCALE
        if c == '·':
            r = size * .075 * SCALE
            d.ellipse((px + pw / 2 - r, py - r, px + pw / 2 + r, py + r), fill=255)
        elif c == '—':
            t = max(1, size * .075 * SCALE)
            d.rectangle((px + pw * .17, py - t / 2, px + pw * .83, py + t / 2), fill=255)
        elif ord(c) < 128:
            d.text((px, py), c, font=f, fill=255, anchor='lm')
        else:
            d.text((px, py - (box[1] + box[3]) / 2), c, font=f, fill=255, anchor='ls')
        if slant:
            im = im.transform(im.size, Image.AFFINE, (1, slant, -slant * py, 0, 1, 0), Image.BICUBIC)
        line = np.maximum(line, reduce(im) * (rng.uniform(1 - uneven, 1) if uneven else 1))
        x += a + track
    line = np.clip(line + .55 * (line - cv2.GaussianBlur(line, (0, 0), .9)), 0, 1) ** .82 * ink
    part = cover[y0:y0 + h, x0:x0 + w]
    np.maximum(part, line[:part.shape[0], :part.shape[1]], out=part)


def render(name, img, texts, fonts_dir, plates=()):
    """img: BGR uint8 page. texts: {block id: Chinese}. plates: [the pass1 page] for pass2."""
    _, np = _lib()
    from PIL import Image, ImageDraw
    spec, s = PAGES[name], PAGES[name]['shift']
    grain = paper_grain(plates[0] if plates else img)
    src = img.astype(np.float32)
    areas = [[v + s for v in r] for r in FORM_ERASE] + spec['erase']
    page, paper = clear(src, areas, spec, grain)
    for rule in spec['rules']:
        carry_rule(page, src, paper, rule)
    lines = [(texts[b], x + s, y + s, st) for b, (x, y, st) in FORM_TEXT.items()]
    columns = {b: texts[b].split('\n') for b in spec['columns']}
    for b, col in columns.items():
        if len(col) != len(spec['rows']):
            raise ValueError(f'{name}:{b}: {len(col)} lines for {len(spec["rows"])} rows')
    for i, y in enumerate(spec['rows']):
        lines += [(columns[b][i], x, y, TYPED) for b, x in spec['columns'].items()]
    lines += [(texts[b], x, y, st) for b, (x, y, st) in spec['text'].items()]
    rng = np.random.default_rng(3)
    cover = np.zeros(img.shape[:2], np.float32)
    for text, x, y, st in lines:
        set_text(cover, text, x, y, fonts_dir, rng, **st)
    if spec.get('stroke'):
        im = Image.new('L', (img.shape[1] * SCALE, img.shape[0] * SCALE), 0)
        ImageDraw.Draw(im).line([((x + .5) * SCALE, (y + .5) * SCALE) for x, y in spec['stroke']['points']],
                                fill=255, width=round(spec['stroke']['width'] * SCALE), joint='curve')
        cover = np.maximum(cover, reduce(im) * .95)
    ink = paper * np.array([.05, .05, .07], np.float32)
    out = page * (1 - cover[..., None]) + ink * cover[..., None]
    return np.clip(out, 0, 255).astype(np.uint8)
