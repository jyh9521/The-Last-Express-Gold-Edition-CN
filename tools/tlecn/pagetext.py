"""Replace the writing on a document image (letter, telegram, newspaper, diary page) with
Chinese, keeping the paper, its lighting and texture.

Per page, locales/zh-CN/bg-layout.json lists text blocks as rectangles in image pixels.
For each block:

1. ink is found as pixels clearly darker than the local paper (grey closing estimates
   the paper under the strokes), only inside the block;
2. the strokes are repainted with the paper colour around them: a colour closing (which
   lifts thin dark strokes to the paper level) smoothed a little, plus grain so the patch
   does not look flat. Unlike inpainting this never pulls in colour from beyond the sheet's
   edge. `fill: "telea"` uses inpainting instead (wide strokes on even paper);
3. the original text lines inside the block are measured (row profile of the ink), and the
   Chinese text is flowed into the same line positions, with a size taken from the
   original line height, so the page keeps its layout;
4. the Chinese is laid on as ink: the paper is darkened by the glyph coverage towards the
   ink colour sampled from the original strokes, so paper texture and light show through.

Styles: 'hand' (handwriting font, slight per-character wobble), 'type' (typewriter: fixed
pitch, uneven ink), 'print' (newspaper type), 'plain' (no wobble).
"""

import json
import math

STYLE_DEFAULTS = {
    # typed and printed text: the game's images are sharpened, letters solid and crisp, so
    # the Chinese is not blurred but deepened (gamma) and given the same unsharp mask
    'hand': {'wobble': 0.6, 'lead': 1.0, 'blur': 0.25, 'strength': 0.95, 'gamma': 0.85, 'sharpen': 0.5},
    'type': {'wobble': 0.25, 'lead': 1.0, 'blur': 0.0, 'strength': 1.0, 'gamma': 0.8, 'sharpen': 0.7},
    'print': {'wobble': 0.0, 'lead': 1.0, 'blur': 0.0, 'strength': 1.0, 'gamma': 0.8, 'sharpen': 0.7},
    'plain': {'wobble': 0.0, 'lead': 1.0, 'blur': 0.0, 'strength': 1.0, 'gamma': 0.8, 'sharpen': 0.7},
}
NO_LINE_START = '，。、；：！？”’）》」』…—·'
NO_LINE_END = '“‘（《「『'


def _np():
    import cv2
    import numpy as np
    return cv2, np


def paper_region(gray, level, kernel=5, inset=2):
    """Pixels on the paper sheet: brighter than `level` once thin strokes are closed over
    (small kernel, so the gaps between two strips of paper stay open), pulled in by `inset`
    pixels from the sheet's edge so the edge and its shadow are never taken for ink."""
    cv2, np = _np()
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel, kernel))
    close = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, k)
    region = (close > level).astype(np.uint8)
    if inset:
        region = cv2.erode(region, np.ones((3, 3), np.uint8), iterations=inset)
    return region > 0


def ink_mask(gray, rect, thresh=0.16, kernel=11, paper_min=0, max_comp_w=None, ink_max=255, grow_back=3, weak=None,
             bg='close'):
    """Strokes inside rect: darker than the local paper by `thresh` (relative). With
    `paper_min`, only on the paper sheet (see paper_region). Connected pieces wider than
    `max_comp_w` (a fraction of the rect width: ruled lines) are left alone."""
    cv2, np = _np()
    x0, y0, x1, y1 = rect = [int(round(v)) for v in rect]
    if bg == 'median':
        # a textured ground (marbling with bright veins): its median, not its brightest
        # parts, is what the letters are darker than
        paper = cv2.medianBlur(np.clip(gray, 0, 255).astype(np.uint8), kernel | 1).astype(np.float32)
    else:
        close = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel, kernel)))
        paper = cv2.GaussianBlur(close, (0, 0), 3)
    dark = (paper - gray) / np.maximum(paper, 1)
    m = np.zeros(gray.shape, bool)
    m[y0:y1, x0:x1] = (dark[y0:y1, x0:x1] > thresh) & (gray[y0:y1, x0:x1] <= ink_max)
    if weak is not None:
        # soft stroke edges on a busy background: take the clearly dark strokes, then
        # grow them into fainter dark pixels next to them (not into the background's own
        # dark patches further away)
        soft = np.zeros_like(m)
        soft[y0:y1, x0:x1] = dark[y0:y1, x0:x1] > weak
        for _ in range(grow_back):
            m |= (cv2.dilate(m.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & soft
    if paper_min:
        weak = m.copy()
        m &= paper_region(gray, paper_min)
        # strokes cut off where the sheet is folded or shadowed: grow back a few pixels
        # into dark pixels that touch the strokes already found
        for _ in range(grow_back):
            m |= cv2.dilate(m.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
            m &= weak
    if max_comp_w:
        n, lab, stats, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), 8)
        wide = np.where(stats[:, 2] > max_comp_w * (x1 - x0))[0]
        for i in wide:
            if i:
                m[lab == i] = False
    return m, paper


def line_slots(mask, rect, min_gap=2):
    """Text lines inside rect from the row profile of the ink: [(y0, y1, x0, x1), ...]."""
    _, np = _np()
    x0, y0, x1, y1 = rect
    sub = mask[y0:y1, x0:x1]
    rows = sub.sum(1)
    on = rows > max(2, 0.02 * (x1 - x0))
    slots, start, gap = [], None, 0
    for i, v in enumerate(list(on) + [False] * (min_gap + 1)):
        if v:
            if start is None:
                start = i
            gap = 0
            end = i
        elif start is not None:
            gap += 1
            if gap > min_gap:
                if end - start >= 3:
                    cols = np.where(sub[start:end + 1].any(0))[0]
                    slots.append((y0 + start, y0 + end + 1, x0 + int(cols[0]), x0 + int(cols[-1]) + 1))
                start, gap = None, 0
    return slots


def merge_thin(slots, typical):
    """Join slices of one handwritten line split by the row profile (ascenders, descenders)."""
    out = []
    for s in slots:
        if out and (s[1] - s[0] < 0.45 * typical or out[-1][1] - out[-1][0] < 0.45 * typical) \
                and s[0] - out[-1][1] < 0.35 * typical:
            p = out.pop()
            s = (p[0], s[1], min(p[2], s[2]), max(p[3], s[3]))
        out.append(s)
    return out


_COVERED = {}


def load_font(path, size, weight=None):
    """A font at a pixel size; for a variable font, `weight` sets the wght axis."""
    from PIL import ImageFont
    font = ImageFont.truetype(path, size)
    if weight and '[wght]' in str(path):
        font.set_variation_by_axes([weight])
    return font


def covered(font_path):
    """The characters a font file has glyphs for."""
    if font_path not in _COVERED:
        from fontTools.ttLib import TTFont
        f = TTFont(font_path, lazy=True)
        _COVERED[font_path] = {chr(c) for c in f.getBestCmap()}
        f.close()
    return _COVERED[font_path]


def wrap_into(text, font, widths):
    """Fill lines of the given widths; returns list of lines (may be more than widths)."""
    lines, cur, i = [], '', 0
    for ch in text:
        if ch == '\n':
            lines.append(cur)
            cur = ''
            continue
        w = widths[min(len(lines), len(widths) - 1)]
        if cur and font.getlength(cur + ch) > w and ch not in NO_LINE_START and cur[-1] not in NO_LINE_END:
            lines.append(cur)
            cur = ch
        elif (cur and len(cur) > 2 and font.getlength(cur + ch) > w and ch in NO_LINE_START
              and cur[-1] not in NO_LINE_START and cur[-2] not in NO_LINE_END):
            # a mark that may not start a line, with no room for it: the character before
            # it goes down with it (squeezing the line instead ran the characters together)
            lines.append(cur[:-1])
            cur = cur[-1] + ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    return lines


def render(img, layout, texts, fonts_dir, seed=1, plates=None):
    """img: BGR uint8 array. layout: page spec. texts: {block id: Chinese text}.
    plates: the other images named by the page's `plate` key (same paper, other writing)."""
    cv2, np = _np()
    from PIL import Image, ImageDraw, ImageFont
    rng = np.random.default_rng(seed)
    out = img.astype(np.float32)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    h, w = gray.shape
    total = np.zeros((h, w), bool)
    plans = []
    fills = []          # (pixels to repaint, image to take the paper from)
    no_relight = np.zeros(gray.shape, bool)
    k = layout.get('kernel', 11)
    for blk in layout['blocks']:
        region = None
        if blk.get('warp') and not blk.get('poly') and not blk.get('rect'):
            # erase a little beyond the curves (they run along the ink's own edges)
            m_ = blk['warp'].get('margin', 4)
            mt = blk['warp'].get('margin_top', m_)    # (more where the page's top curls)
            tp, bt = blk['warp']['top'], blk['warp']['bottom']
            blk['poly'] = ([[tp[0][0] - m_, tp[0][1] - mt]] + [[x, y - mt] for x, y in tp[1:-1]] + [[tp[-1][0] + m_, tp[-1][1] - mt]]
                           + [[bt[-1][0] + m_, bt[-1][1] + m_ + 2]] + [[x, y + m_ + 2] for x, y in bt[-2:0:-1]]
                           + [[bt[0][0] - m_, bt[0][1] + m_ + 2]])   # descenders hang lower
        if blk.get('poly'):
            # a paper strip or card: everything darker than its own paper is ink; what lies
            # outside the polygon (table, other strips) never takes part
            pts = np.array(blk['poly'], np.int32)
            region = np.zeros(gray.shape, np.uint8)
            cv2.fillPoly(region, [pts], 1)
            region = cv2.erode(region, np.ones((3, 3), np.uint8), iterations=blk.get('inset', 1)) > 0
            xs, ys = pts[:, 0], pts[:, 1]
            blk.setdefault('rect', [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1])
            med = np.median(img[region], 0)
            src = img.copy()
            src[~region] = med.astype(np.uint8)
            g = cv2.cvtColor(src, cv2.COLOR_BGR2GRAY).astype(np.float32)
        else:
            src, g = img, gray
        rect = blk['rect'] = [int(round(v)) for v in blk['rect']]
        m, _ = ink_mask(g, rect, blk.get('thresh', layout.get('thresh', 0.16)),
                        blk.get('kernel', k),
                        blk.get('paper_min', layout.get('paper_min', 0)),
                        blk.get('max_comp_w', layout.get('max_comp_w')),
                        blk.get('ink_max', layout.get('ink_max', 255)),
                        blk.get('grow_back', layout.get('grow_back', 3)),
                        blk.get('weak', layout.get('weak')),
                        blk.get('bg', layout.get('bg', 'close')))
        if region is not None:
            m &= region
        keep = blk.get('keep_lines', layout.get('keep_lines'))
        if keep:
            # long straight dark runs are paper edges, gaps between strips or ruled lines,
            # not writing: leave them as they are
            hk = cv2.getStructuringElement(cv2.MORPH_RECT, (keep, 1))
            runs = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, hk)
            runs = cv2.dilate(runs, np.ones((3, 1), np.uint8)) > 0
            m &= ~runs
        slots = line_slots(m, rect)
        if slots:
            typical = float(np.median([s[1] - s[0] for s in slots]))
            slots = merge_thin(slots, typical)
        sel = m[rect[1]:rect[3], rect[0]:rect[2]]
        ink = img[rect[1]:rect[3], rect[0]:rect[2]][sel] if sel.any() else None
        if ink is not None and len(ink):
            gi = ink.mean(1)
            ink = ink[gi <= np.percentile(gi, 12)].mean(0)
        fit = None
        if blk.get('fit'):
            # one typed or written line: its slope and centre from the strokes themselves
            ys, xs = np.nonzero(m)
            if len(xs) > 20:
                vx, vy, px, py = cv2.fitLine(np.column_stack([xs, ys]).astype(np.float32),
                                             cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
                if vx < 0:
                    vx, vy = -vx, -vy
                cx = (rect[0] + rect[2]) / 2
                fit = (cx, float(py + (cx - px) * vy / vx), math.degrees(math.atan2(vy, vx)))
        plans.append((blk, slots, ink, fit))
        rep = cv2.dilate(m.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=layout.get('grow', 1)) > 0
        if region is not None:
            rep &= region
            pm = blk.get('paper_min', layout.get('paper_min', 0))
            if pm:
                # (the polygon may take in the dark edge of the page, which painted over
                # came out as a white tab past the page: what is dark and joined to the
                # dark round the book is never ink)
                n_, lab_ = cv2.connectedComponents((gray < pm).astype(np.uint8), connectivity=8)
                edge = np.unique(np.r_[lab_[0], lab_[-1], lab_[:, 0], lab_[:, -1]])
                outside = np.isin(lab_, edge[edge > 0])
                rep &= ~(cv2.dilate(outside.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
        if blk.get('warp', {}).get('fit'):
            # an open book: the shaded edges of the pages beside the type are long upright
            # dark bands, never letters (painted over, the page's edge went soft)
            gc = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8)).astype(np.float32)
            dk_ = ((gc - gray.astype(np.float32)) / np.maximum(gc, 1) > 0.12) | (gray < 160)
            band = cv2.morphologyEx(dk_.astype(np.uint8), cv2.MORPH_OPEN, np.ones((41, 1), np.uint8))
            rep &= ~(cv2.dilate(band, np.ones((3, blk['warp'].get('band', 7)), np.uint8)) > 0)
        # hand-placed touch-ups: small rects where every darker mark is ink (a stroke that
        # sits on a fold or shadow and so escaped the paper test above)
        for ex in blk.get('erase', []):
            em, _ = ink_mask(gray, ex, blk.get('erase_thresh', 0.08), blk.get('kernel', k))
            rep |= cv2.dilate(em.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        fills.append((rep, src, blk.get('fill'), blk.get('close_shape')))
        if not blk.get('relight', True):
            no_relight |= rep
        total |= rep
    for rect in layout.get('clear', []):
        # page areas where every mark goes (stray strokes outside the text blocks:
        # crossing-out lines, flourishes)
        cm, _ = ink_mask(gray, rect, layout.get('thresh', 0.16), k, layout.get('paper_min', 0),
                         grow_back=layout.get('grow_back', 3))
        rep = cv2.dilate(cm.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=layout.get('grow', 1)) > 0
        if layout.get('paper_min'):
            rep &= paper_region(gray, layout['paper_min'], inset=0)
        fills.append((rep, img, layout.get('clear_fill'), None))
        total |= rep
    dil = total.astype(np.uint8) * 255
    sel = total
    # fill 'telea' inpaints from the edge of the hole; the default closes the strokes with
    # the surrounding paper colour (better where a hole touches other ink: a block may
    # choose 'close' on a telea page)
    telea = layout.get('fill') == 'telea'
    lama = layout.get('fill') == 'lama'
    if telea:
        clean = cv2.inpaint(img, dil, 4, cv2.INPAINT_TELEA).astype(np.float32)
    elif lama:
        # a folded letter: creases and their shading run under the writing, and lifting
        # the strokes to the paper beside them left the creases patchy; the inpainting
        # model carries them on through the holes
        from .newspaper import lama_fill
        clean = lama_fill(img, cv2.dilate(dil, np.ones((3, 3), np.uint8)) > 0).astype(np.float32)
    else:
        clean = img.astype(np.float32)
    if layout.get('fill') == 'patch':
        # textured surfaces (a marbled book cover): grow the texture into the holes patch
        # by patch from the best-matching clean spot inside `patch_from` (exemplar-based
        # inpainting), so the marbling carries on instead of being smeared
        allow = np.ones(gray.shape, np.uint8)
        if layout.get('patch_from'):
            allow = np.zeros(gray.shape, np.uint8)
            cv2.fillPoly(allow, [np.array(layout['patch_from'], np.int32)], 1)
        halo = cv2.dilate(dil, np.ones((5, 5), np.uint8)) > 0     # the strokes' soft edges too
        clean = exemplar_fill(img, halo, allow > 0, layout.get('patch', 9)).astype(np.float32)
    kk = k + 2
    for rep, src, how, shape in fills:
        if (not telea and not lama and layout.get('fill') != 'patch') or how == 'close':
                # close_shape [w, h]: a flat element for a line of writing on paper whose
                # light changes fast across the line (a strip in shadow): the strokes are
                # lifted to the paper beside them on the same row, not above or below
                se = (cv2.getStructuringElement(cv2.MORPH_RECT, tuple(shape)) if shape
                      else cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kk, kk)))
                closed = cv2.morphologyEx(src, cv2.MORPH_CLOSE, se)
                closed = cv2.GaussianBlur(closed.astype(np.float32), (0, 0), layout.get('smooth', 1.2))
                clean[rep] = closed[rep]
    # the fill above can come out lighter or darker than the paper round it (closing picks
    # the brighter neighbours, telea drags in nearby ink and JPEG ringing gives it a green
    # or blue cast), leaving ghosts of the old letters. Rebuild each hole from clean paper
    # only (other ink and its halo left out): split the page into smooth lighting and
    # paper colour, average the paper colour round the hole (finest scale with enough
    # paper), relight it, and keep only the fill's fine detail on top.
    g32 = img.astype(np.float32).mean(2)
    keep = ((~sel) & (g32 > 25) & (g32 > 0.65 * cv2.GaussianBlur(g32, (0, 0), 6))).astype(np.float32)

    def normconv(src, sigmas, need=0.12):
        out = np.zeros_like(src)
        for sg in sigmas:      # coarse first, finer scales overwrite where they have paper
            w = cv2.GaussianBlur(keep, (0, 0), sg)
            est = cv2.GaussianBlur(src * keep[..., None], (0, 0), sg) / np.maximum(w, 1e-3)[..., None]
            out[w > need] = est[w > need]
        return out
    f32 = img.astype(np.float32)
    light = np.maximum(normconv(f32.mean(2, keepdims=True).repeat(3, 2), (40, 14)), 1)
    refl = normconv(f32 / light, (40, 14, 6, 2.5))
    detail = clean - cv2.GaussianBlur(clean, (0, 0), 2.5)
    if layout.get('relight', layout.get('fill') not in ('patch', 'lama')):
        est = refl * light
        # the paper right next to the old strokes is often a little darker than the clean
        # paper the estimate comes from (the ink's blur); match the fill to that rim so
        # filled lines don't show up as lighter bands
        rim = (cv2.dilate(sel.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0) & ~sel & (keep > 0)
        ratio = np.clip(f32 / np.maximum(est, 1), 0.7, 1.3)
        wr = cv2.GaussianBlur(rim.astype(np.float32), (0, 0), 5)
        corr = cv2.GaussianBlur(ratio * rim[..., None], (0, 0), 5) / np.maximum(wr, 1e-3)[..., None]
        corr = np.where((wr > 0.02)[..., None], corr, 1.0) if layout.get('rim') else 1.0
        clean = np.where((sel & ~no_relight)[..., None], est * corr + detail * 0.5, clean)
    # the repaired strokes get the paper's own grain back: noise with the same fine-detail
    # strength (relative to brightness) as the untouched paper next to them
    noise = cv2.GaussianBlur(rng.normal(0, 1, gray.shape).astype(np.float32), (0, 0), 0.7)
    noise /= max(float(noise.std()), 1e-6)
    if 'grain' in layout:
        amount = layout['grain']
    else:
        near = (cv2.dilate(dil, np.ones((9, 9), np.uint8)) > 0) & ~sel
        base = cv2.GaussianBlur(gray, (0, 0), 1.5)
        hp = (gray - base) / np.maximum(base, 1)
        if near.any():
            # only bright paper (not edges, shadows or ink halos), and robust to outliers
            v = hp[near & (base >= np.percentile(base[near], 40))]
            amount = 1.4826 * float(np.median(np.abs(v - np.median(v)))) if v.size else 0.03
        else:
            amount = 0.03
        amount = min(amount, 0.04)
    if plates:
        # other renders of the same page (Rebecca's journal: one paper texture, a different
        # entry on each): where they have no writing they show the very paper under this
        # page's strokes, embossed weave and all, so that paper is put back as it was
        plate, ok = clean_plate(img, plates)
        use = sel & ok
        if use.any():
            kp = keep * ok
            num = cv2.GaussianBlur(f32 * kp[..., None], (0, 0), 6)
            den = cv2.GaussianBlur(plate * kp[..., None], (0, 0), 6)
            ratio = np.clip(num / np.maximum(den, 1), 0.6, 1.6)
            clean = np.where(use[..., None], plate * ratio, clean)
            sel = sel & ~use
    clean *= 1 + noise[..., None] * amount * sel[..., None]
    if layout.get('solid') is not None:
        # light lettering on a flat, single-colour ground (the title card's pure black):
        # the ground itself is what lies under the letters (no other repair is needed)
        clean = img.astype(np.float32)
        for blk in layout['blocks']:
            if blk.get('rect'):
                bx0, by0, bx1, by1 = [int(round(v)) for v in blk.get('erase_rect', blk['rect'])]
                clean[by0:by1, bx0:bx1] = np.array(layout['solid'][::-1], np.float32)
    out = clean
    style = dict(STYLE_DEFAULTS[layout.get('style', 'hand')])
    style.update({k: layout[k] for k in ('blur', 'strength', 'sharpen', 'gamma') if k in layout})
    for blk, slots, ink_bgr, fit in plans:
        text = texts.get(blk['id'])
        if not text:
            continue
        font_path = str(fonts_dir / blk.get('font', layout['font']))
        colour = blk.get('ink') or layout.get('ink')
        colour = np.array(colour[::-1], np.float32) if colour else (ink_bgr if ink_bgr is not None else np.array([30, 30, 30], np.float32))
        if blk.get('from'):
            cov = sheet_text(blk, text, fonts_dir, (h, w), seed)
            colour = np.array((blk.get('ink') or text['layout'].get('ink') or [30, 30, 30])[::-1], np.float32)
            out = out * (1 - cov[..., None]) + colour[None, None, :] * cov[..., None]
            continue
        if blk.get('warp'):
            cov = warped_text(layout, blk, text, fonts_dir, (h, w), seed, img=img)
            if blk['warp'].get('fit') and style.get('sharpen'):
                # resampled onto the bent page, the type comes out softer than the
                # sharpened original; give it the same treatment as flat text
                cov = np.clip(cov + style['sharpen'] * (cov - cv2.GaussianBlur(cov, (0, 0), 1.0)), 0, 1)
                cov = cov ** style.get('gamma', 1.0)
            out = out * (1 - cov[..., None]) + colour[None, None, :] * cov[..., None]
            continue
        x0, y0, x1, y1 = blk['rect']
        if fit:
            hh = blk.get('size', 12)
            slots_use = [(fit[1] - hh / 2, fit[1] + hh / 2, x0, x1)]
        elif 'step' in blk:
            # lines at a fixed pitch from the top of the block (text set more loosely than
            # the original lines, e.g. typed text where Chinese needs a larger size)
            hh = blk.get('size', 12)
            first = blk.get('first', y0 + hh / 2)
            n = int((y1 - first - hh / 2) // blk['step']) + 1
            slots_use = [(first + i * blk['step'] - hh / 2, first + i * blk['step'] + hh / 2,
                          x0 + (blk.get('indent', 0) if i == 0 else 0), x1) for i in range(n)]
        elif 'lines' in blk:
            # centre y of each written line, as measured on the original; a line may also be
            # [y, x_start] or [y, x_start, x_end]
            hh = blk.get('size', 12)
            slots_use = []
            for ln in blk['lines']:
                ln = ln if isinstance(ln, list) else [ln]
                slots_use.append((ln[0] - hh / 2, ln[0] + hh / 2, ln[1] if len(ln) > 1 else x0,
                                  ln[2] if len(ln) > 2 else x1))
        elif 'y' in blk:
            hh = blk.get('size', 12)
            slots_use = [(blk['y'] - hh / 2, blk['y'] + hh / 2, x0, x1)]
        elif blk.get('single') and blk.get('poly'):
            pts = np.array(blk['poly'], np.float32)
            cy = float(pts[:, 1].mean())
            hh = blk.get('size', 12)
            slots_use = [(cy - hh / 2, cy + hh / 2, float(pts[:, 0].min()) + 4, float(pts[:, 0].max()) - 4)]
        elif blk.get('single') and slots:
            slots_use = [(min(a for a, *_ in slots), max(b for _a, b, *_ in slots), x0, x1)]
        elif not slots:
            slots_use = [(y0, y1, x0, x1)]
        else:
            slots_use = slots
            if blk.get('full_width', True):
                slots_use = [(a, b, x0 + blk.get('indent', 0) if i == 0 else x0, x1) for i, (a, b, _c, _d) in enumerate(slots)]
                if blk.get('keep_x'):
                    slots_use = slots
        xs = blk.get('xscale', layout.get('xscale', 1.0))
        if xs != 1.0:
            # condensed (or wide) lettering: set on a canvas stretched across, squeezed back after
            slots_use = [(a, b_, c / xs, d_ / xs) for a, b_, c, d_ in slots_use]
        heights = [b - a for a, b, _c, _d in slots_use]
        lh = float(np.median(heights))
        step = (float(np.median(np.diff([s[0] for s in slots_use]))) if len(slots_use) > 1 else lh * 1.4)
        size = blk.get('size') or max(8, round(min(lh * blk.get('scale', layout.get('scale', 0.92)), step * 0.82)))
        align = blk.get('align', 'left')
        struck = set()
        plain = ''
        on = False
        for part in text.split('~~'):
            if on:
                struck.update(range(len(plain), len(plain) + len(part)))
            plain += part
            on = not on
        text = plain
        if blk.get('flow'):
            # a whole page or column of running text: paragraphs (split at '\n') set from
            # the block top at a pitch of size * lead, each starting with `indent` pixels,
            # with `para_gap` empty lines between them; the largest size from `size` down
            # that fits the block is used
            size = blk.get('size', 14)
            pitch_set = None
            while True:
                font = load_font(font_path, size, blk.get('weight', layout.get('weight')))
                pitch = pitch_set or size * blk.get('lead', 1.35)
                lines, slots_use = [], []
                yc = y0 + size / 2 + blk.get('top', 0)
                paras = blk.get('paras', [])    # per paragraph [indent px, empty lines before]
                for pi, para in enumerate(text.split('\n')):
                    if pi < len(paras):
                        yc += pitch * paras[pi][1]
                        ind = paras[pi][0]
                    else:
                        if pi and blk.get('para_gap'):
                            yc += pitch * blk['para_gap']
                        ind = blk.get('indent', 0) if pi == 0 else blk.get('para_indent', blk.get('indent', 0))
                    tw = blk.get('wrap_w', x1 - x0)     # text width, when the rect reaches wider to erase
                    if blk.get('margins'):
                        # [left, right] for each row of the block: each line takes those
                        # at its own height
                        mg = blk['margins']

                        def at(y):
                            return mg[int(min(max(round(y), 0), len(mg) - 1))]
                        ext = [at(yc + k * pitch) for k in range(80)]
                        widths = [r - l_ - (ind if k == 0 else 0) for k, (l_, r) in enumerate(ext)]
                    else:
                        ext = None
                        widths = [tw - ind, tw]
                    for j, ln in enumerate(wrap_into(para, font, widths) or ['']):
                        lines.append(ln)
                        if ext:
                            l_, r = ext[min(j, len(ext) - 1)]
                            slots_use.append((yc - size / 2, yc + size / 2, l_ + (ind if j == 0 else 0), r))
                        else:
                            sx = x0 + (ind if j == 0 else 0)
                            slots_use.append((yc - size / 2, yc + size / 2, sx, x1))
                        yc += pitch
                yb = y1 - blk.get('bottom', 0)     # the foot of the text (the rect also
                if yc - pitch + size / 2 <= yb or size <= 8:    # covers descenders to erase)
                    if blk.get('vfill') and pitch_set is None and len(lines) > 1:
                        # a book page: open the line pitch so the last line sits on the
                        # bottom of the block, as the original page is filled to the foot
                        used = (yc - pitch) - (y0 + size / 2 + blk.get('top', 0))
                        pitch_set = pitch * (yb - size / 2 - (y0 + size / 2 + blk.get('top', 0))) / max(used, 1)
                        continue
                    break
                size -= 1
        else:
            while True:
                font = load_font(font_path, size, blk.get('weight', layout.get('weight')))
                widths = [c1 - c0 for _a, _b, c0, c1 in slots_use]
                lines = wrap_into(text, font, widths)
                if len(lines) <= len(slots_use) or size <= 8:
                    break
                size -= 1
        if len(lines) > len(slots_use):
            raise ValueError(f'{blk["id"]}: text does not fit ({len(lines)} lines for {len(slots_use)})')
        # spread a short text over the block's lines from the top
        layer = Image.new('L', (int(round(w / xs)), h), 0)
        d = ImageDraw.Draw(layer)
        asc, desc = font.getmetrics()
        spread = blk.get('spread', layout.get('spread', 0))
        pos = 0
        strokes = []
        for i, line in enumerate(lines):
            while pos < len(text) and text[pos] == '\n':
                pos += 1
            a, b, c0, c1 = slots_use[i]
            cy = (a + b) / 2 + blk.get('dy', 0)
            lw = font.getlength(line)
            if align == 'center':
                x = (c0 + c1) / 2 - lw / 2
            elif align == 'right':
                x = c1 - lw
            elif align == 'justify' and i < len(lines) - 1 and len(line) > 1 and lw > 0.8 * (c1 - c0):
                x = c0
            else:
                x = c0
            extra = ((c1 - c0) - lw) / (len(line) - 1) if align == 'justify' and i < len(lines) - 1 \
                and len(line) > 1 and lw > 0.8 * (c1 - c0) else 0
            end = blk['ends'][i] / xs if i < len(blk.get('ends', ())) else c1
            if spread and len(line) > 1 and lw < end - c0:
                # a line shorter than the one it replaces is opened out towards that line's
                # length (`ends`: where each original line stops, when the slot is wider),
                # by at most `spread` of the size between characters
                extra = min(((end - c0) - lw) / (len(line) - 1), spread * size)
                if align == 'center':
                    x -= extra * (len(line) - 1) / 2
                elif align == 'right':
                    x -= extra * (len(line) - 1)
            top = cy - (asc + desc) / 2 + (desc - asc * 0.12) * 0.5
            run = None
            for ch in line:
                if pos in struck:
                    run = run or [x]
                    run_end = x + font.getlength(ch)
                elif run:
                    strokes.append((run[0], run_end, cy))
                    run = None
                pos += 1
                wob = style['wobble'] * size * 0.06
                dx = rng.normal(0, wob * 0.3) if wob else 0
                dy = rng.normal(0, wob) if wob else 0
                fill = 255 if layout.get('style', 'hand') != 'type' else int(255 * rng.uniform(0.78, 1.0))
                if ch in ' \u3000' or ch in covered(font_path):
                    d.text((x + dx, top + dy), ch, font=font, fill=fill)
                elif ch == '\u00b7':
                    # middle dot missing from the font (Long Cang): a small round dot
                    r = max(1.0, size * 0.07)
                    cx_, cy_ = x + font.getlength(ch) / 2 + dx, cy + dy
                    d.ellipse((cx_ - r, cy_ - r, cx_ + r, cy_ + r), fill=fill)
                else:
                    raise ValueError(f'{blk["id"]}: {font_path} has no glyph for {ch!r}')
                x += font.getlength(ch) + extra
            if run:
                strokes.append((run[0], run_end, cy))
            lead = blk.get('leader')
            if lead:
                # dot leaders from the end of the text to a column, on the original dot grid
                k0 = math.ceil((x + lead.get('gap', 4) - lead['origin']) / lead['step'])
                r = lead.get('r', 0.8)
                xd = lead['origin'] + k0 * lead['step']
                while xd <= lead['to']:
                    yd = cy + lead.get('dy', size * 0.3)
                    d.ellipse((xd - r, yd - r, xd + r, yd + r), fill=255)
                    xd += lead['step']
            if blk.get('strike'):
                strokes.append((x - lw, x, cy))
        for sx0, sx1, sy in strokes:
            # a quick pen line through the struck words: slightly slanted and uneven
            pts = [(sx0 - 2, sy + rng.normal(0, 0.8))]
            n = max(2, int((sx1 - sx0) / 25))
            for j in range(1, n + 1):
                pts.append((sx0 - 2 + (sx1 - sx0 + 4) * j / n, sy + rng.normal(0, 1.0) - 0.6 * j / n))
            d.line(pts, fill=255, width=max(1, round(size / 11)), joint='curve')
        if xs != 1.0:
            layer = layer.resize((w, h), Image.LANCZOS)
        bold = blk.get('bold', layout.get('bold', 0))
        if bold and style.get('sharpen'):
            # typed and printed text: a fake bold as in typesetting, the glyph overprinted
            # one pixel to the right (a 3x3 dilation fills in the counters of small Chinese)
            cov = np.asarray(layer, np.float32) / 255
            cov = np.maximum(cov, np.roll(cov, 1, axis=1) * min(1.0, bold * 2))
        elif bold:
            from PIL import ImageFilter
            layer = Image.blend(layer, layer.filter(ImageFilter.MaxFilter(3)), bold)
            cov = np.asarray(layer, np.float32) / 255
        else:
            cov = np.asarray(layer, np.float32) / 255
        angle = fit[2] if fit else blk.get('angle')
        if angle:
            cx, cy = (fit[0], fit[1]) if fit else ((x0 + x1) / 2, (y0 + y1) / 2)
            M = cv2.getRotationMatrix2D((cx, cy), -angle, 1.0)
            cov = cv2.warpAffine(cov, M, (w, h), flags=cv2.INTER_LINEAR)
        if style['blur']:
            cov = cv2.GaussianBlur(cov, (0, 0), style['blur'])
        if style.get('sharpen'):
            cov = np.clip(cov + style['sharpen'] * (cov - cv2.GaussianBlur(cov, (0, 0), 1.0)), 0, 1)
        cov = cov ** style.get('gamma', 1.0) * style['strength']
        out = out * (1 - cov[..., None]) + colour[None, None, :] * cov[..., None]
    for mark in layout.get('marks', []):
        out = draw_mark(out, mark)
    return np.clip(out, 0, 255).astype(np.uint8)


def exemplar_fill(img, hole, allow, patch=9, seed=1):
    """Fill `hole` by copying patches of the image from where `allow` is true: the hole
    edge with the most known neighbours first, each time the best match (masked squared
    difference) among fully known patches."""
    cv2, np = _np()
    rng = np.random.default_rng(seed)
    img = img.copy()
    hole = hole.copy()
    h, w = hole.shape
    r = patch // 2
    ys, xs = np.nonzero(allow)
    sy0, sy1, sx0, sx1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    src_ok0 = allow & ~hole
    # candidate centres: the whole patch inside the allowed, known area
    cand = cv2.erode(src_ok0.astype(np.uint8), np.ones((patch, patch), np.uint8))[sy0:sy1, sx0:sx1]
    big = np.float32(1e12)
    kernel = np.ones((patch, patch), np.float32)
    while hole.any():
        known = (~hole).astype(np.float32)
        conf = cv2.filter2D(known, -1, kernel / kernel.size, borderType=cv2.BORDER_CONSTANT)
        front = hole & (cv2.dilate((~hole).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
        fy, fx = np.nonzero(front)
        if not len(fy):
            break
        k = int(np.argmax(conf[fy, fx]))
        cy, cx = int(np.clip(fy[k], r, h - r - 1)), int(np.clip(fx[k], r, w - r - 1))
        tpl = img[cy - r:cy + r + 1, cx - r:cx + r + 1].astype(np.float32)
        msk = np.repeat(known[cy - r:cy + r + 1, cx - r:cx + r + 1, None], 3, 2)
        area = img[sy0:sy1, sx0:sx1].astype(np.float32)
        ssd = cv2.matchTemplate(area, tpl, cv2.TM_SQDIFF, mask=msk)
        ok = cand[r:r + ssd.shape[0], r:r + ssd.shape[1]] > 0
        ssd = np.where(ok, ssd, big)
        # pick at random among the near-best matches: always taking the single best
        # one keeps choosing the smoothest patch and the texture goes flat
        flat = ssd.ravel()
        best = np.argpartition(flat, 8)[:8]
        best = best[flat[best] <= flat[best].min() * 1.6 + 1]
        by, bx = np.unravel_index(int(rng.choice(best)), ssd.shape)
        src = img[sy0 + by:sy0 + by + patch, sx0 + bx:sx0 + bx + patch]
        tgt_hole = hole[cy - r:cy + r + 1, cx - r:cx + r + 1]
        img[cy - r:cy + r + 1, cx - r:cx + r + 1][tgt_hole] = src[tgt_hole]
        hole[cy - r:cy + r + 1, cx - r:cx + r + 1] = False
    return img


def _resample(poly, n):
    """n + 1 points spaced evenly along a polyline."""
    import numpy as np
    p = np.asarray(poly, np.float64)
    seg = np.hypot(*np.diff(p, axis=0).T)
    t = np.concatenate([[0], np.cumsum(seg)])
    want = np.linspace(0, t[-1], n + 1)
    return np.column_stack([np.interp(want, t, p[:, 0]), np.interp(want, t, p[:, 1])]), t[-1]


WARP_SCALE = 2
WARP_KEYS = ('size', 'indent', 'para_indent', 'top', 'bottom', 'dy', 'wrap_w')  # lengths scaled with the sheet


def _bilinear_base(warp, W, H, pad, padx):
    """Flat (u, v) -> image (x, y) between the `top` and `bottom` polylines, carried on
    `pad` rows beyond each and `padx` columns beyond each end."""
    _cv2, np = _np()
    top = np.array(warp['top'], float)
    bot = np.array(warp['bottom'], float)
    s = (np.arange(W + 2 * padx) - padx) / max(W - 1, 1)

    def along(poly):
        # position along the polyline, straight on past its ends
        seg = np.hypot(*np.diff(poly, axis=0).T)
        d = np.concatenate([[0], np.cumsum(seg)]) / seg.sum()
        x = np.interp(s, d, poly[:, 0])
        y = np.interp(s, d, poly[:, 1])
        for end, (i, j) in ((s < 0, (0, 1)), (s > 1, (-1, -2))):
            k = (poly[i] - poly[j]) / max(abs(d[i] - d[j]), 1e-6)
            t = np.where(s < 0, -s, s - 1)
            x = np.where(end, poly[i, 0] + k[0] * t, x)
            y = np.where(end, poly[i, 1] + k[1] * t, y)
        return x, y
    tx, ty = along(top)
    bx, by = along(bot)
    t = ((np.arange(H + 2 * pad) - pad) / max(H - 1, 1))[:, None]
    X = tx[None] * (1 - t) + bx[None] * t
    Y = ty[None] * (1 - t) + by[None] * t
    return X.astype(np.float32), Y.astype(np.float32)


def fit_page(img, warp, pad=22, padx=14, strip=8):
    """The bend of a printed page, measured from its own lines of type. The page between
    the `warp` curves is unrolled roughly, then cut into narrow vertical strips. Going out
    from the middle strip, each strip's row profile of ink is matched to the strips already
    aligned beside it by a smooth vertical offset (a quadratic down the page): neighbouring
    strips differ by much less than a line, so no part of the page can slip a whole line.
    A book's pages bulge and curl near the spine, so two curves cannot follow them; the type
    itself shows how. Returns the maps from the flat page to the image and the text block's
    rectangle in flat pixels."""
    cv2, np = _np()
    f = img.astype(np.float32)
    g = f.mean(2)
    paper = cv2.morphologyEx(g, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    sheet = cv2.morphologyEx((g > 110).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    sheet = cv2.erode(sheet, np.ones((9, 9), np.uint8))
    red = cv2.dilate(((f[..., 2] - f[..., 1]) > 35).astype(np.uint8), np.ones((5, 5), np.uint8))   # a bookmark
    ink = (((paper - g) / np.maximum(paper, 1)).clip(0, 1) * (paper > 90) * sheet * (1 - red)).astype(np.float32)
    # the edges of the pages and the leaves under them: long upright dark lines, not type
    edge = cv2.morphologyEx((ink > 0.15).astype(np.uint8), cv2.MORPH_OPEN, np.ones((41, 1), np.uint8))
    ink *= 1 - cv2.dilate(edge, np.ones((3, 3), np.uint8)).astype(np.float32)
    top = np.array(warp['top'], float)
    bot = np.array(warp['bottom'], float)
    W = int(round(max(top[-1, 0] - top[0, 0], bot[-1, 0] - bot[0, 0])))
    H = int(round(np.mean(bot[:, 1] - top[:, 1])))
    X, Y = _bilinear_base(warp, W, H, pad, padx)
    fh, fw = X.shape
    flat = cv2.remap(ink, X, Y, cv2.INTER_LINEAR)
    cols = flat.sum(0)
    live = np.nonzero(np.convolve(cols, np.ones(strip), 'same') > 0.2 * np.median(cols[cols > 0]))[0]
    centres = np.arange(live[0] + strip // 2, live[-1] - strip // 2 + 1, strip)
    vv = np.arange(fh, dtype=np.float32)
    kern = np.exp(-np.arange(-4, 5) ** 2 / (2 * 1.2 ** 2))

    def profile(c):
        return np.convolve(flat[:, c - strip // 2:c + strip // 2].sum(1), kern, 'same')
    profs = {c: profile(c) for c in centres}
    vn = (vv - fh / 2) / fh
    cand = [(a, b, q) for a in np.arange(-3, 3.01, 0.25) for b in np.arange(-6, 6.01, 0.5) for q in (-3, -1.5, 0, 1.5, 3)]
    cand = np.array(cand, np.float32)
    shifts = cand[:, 0:1] + cand[:, 1:2] * vn[None] + cand[:, 2:3] * (vn[None] ** 2 - 1 / 12)
    mid = len(centres) // 2
    disp = {centres[mid]: np.zeros(fh, np.float32)}
    aligned = {centres[mid]: profs[centres[mid]]}
    for order in (range(mid + 1, len(centres)), range(mid - 1, -1, -1)):
        done = [centres[mid]]
        for k in order:
            c = centres[k]
            ref = np.mean([aligned[d] for d in done[-3:]], axis=0)
            base = disp[done[-1]]
            pos = vv[None] + base[None] + shifts          # where to read this strip's profile
            samp = np.stack([np.interp(p, vv, profs[c], left=0, right=0) for p in pos])
            sc = (samp * ref[None]).sum(1) / (np.linalg.norm(samp, axis=1) * np.linalg.norm(ref) + 1e-9)
            best = int(np.argmax(sc))
            disp[c] = base + shifts[best]
            aligned[c] = samp[best]
            done.append(c)
    # offsets between the strip centres, smoothed across, held flat past the outer strips
    D = np.stack([disp[c] for c in centres], 1)
    D = cv2.GaussianBlur(D, (0, 0), sigmaX=0.8, sigmaY=2)
    uu = np.arange(fw)
    dy = np.stack([np.interp(uu, centres, D[r]) for r in range(fh)]).astype(np.float32)
    # the offsets were read in the flat page: carry them back as image positions
    Xs = cv2.remap(X, uu[None].repeat(fh, 0).astype(np.float32), (vv[:, None] + dy).astype(np.float32), cv2.INTER_LINEAR,
                   borderMode=cv2.BORDER_REPLICATE)
    Ys = cv2.remap(Y, uu[None].repeat(fh, 0).astype(np.float32), (vv[:, None] + dy).astype(np.float32), cv2.INTER_LINEAR,
                   borderMode=cv2.BORDER_REPLICATE)
    # extrapolate rows read beyond the map linearly (remap only replicates the edge)
    lo = vv[:, None] + dy
    step = Y[1:2] - Y[0:1]
    Ys = np.where(lo < 0, Y[0:1] + lo * step, np.where(lo > fh - 1, Y[-1:] + (lo - fh + 1) * step, Ys))
    flat = cv2.remap(ink, Xs, Ys, cv2.INTER_LINEAR)
    # the text block: from the top of the first line of type to the foot of the last, and
    # between the margins of the justified lines
    rows = np.convolve(flat.sum(1), kern / kern.sum(), 'same')
    hi = np.percentile(rows[rows > 0], 90)
    peaks = []
    for r in range(1, fh - 1):
        if rows[r] >= rows[r - 1] and rows[r] > rows[r + 1] and rows[r] > 0.3 * hi:
            if peaks and r - peaks[-1] < 7:
                if rows[r] > rows[peaks[-1]]:
                    peaks[-1] = r
            else:
                peaks.append(r)
    pitch = float(np.median(np.diff(peaks)))
    height = np.median([rows[p] for p in peaks])
    # a page number under the text (or a running head over it) is a weak line set apart
    while len(peaks) > 2 and rows[peaks[-1]] < 0.55 * height and peaks[-1] - peaks[-2] > 1.25 * pitch:
        peaks.pop()
    while len(peaks) > 2 and rows[peaks[0]] < 0.55 * height and peaks[1] - peaks[0] > 1.25 * pitch:
        peaks.pop(0)
    lo = 0.12 * hi
    v0 = peaks[0]
    while v0 > 0 and rows[v0 - 1] > lo and peaks[0] - v0 < pitch * 0.75:
        v0 -= 1
    v1 = peaks[-1]
    while v1 < fh - 1 and rows[v1 + 1] > lo and v1 - peaks[-1] < pitch * 0.5:
        v1 += 1
    v1 += 1
    # the margins: each line runs out from the middle of the page until a gap wider than a
    # word space (the spine, the next page's type); most lines are justified to both margins
    ends = []
    mid_u = fw // 2
    for p in peaks:
        band = flat[max(p - int(pitch / 3), 0):p + int(pitch / 3) + 1].max(0) > 0.2
        lo_u = hi_u = mid_u
        while lo_u > 0 and band[max(lo_u - 16, 0):lo_u].any():
            lo_u -= 1
        while hi_u < fw - 1 and band[hi_u + 1:hi_u + 17].any():
            hi_u += 1
        ends.append((lo_u, hi_u))
    ends = np.array(ends)
    # the paper on each line: out from the middle of the page to its edge
    sheet_f = cv2.remap(cv2.morphologyEx((g > 110).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)),
                        Xs, Ys, cv2.INTER_NEAREST, borderValue=0) > 0
    edges = []
    for p in peaks:
        band = sheet_f[max(p - int(pitch / 3), 0):p + int(pitch / 3) + 1].all(0)
        lo_u = hi_u = mid_u
        while lo_u > 0 and band[lo_u - 1]:
            lo_u -= 1
        while hi_u < fw - 1 and band[hi_u + 1]:
            hi_u += 1
        edges.append((lo_u, hi_u))
    edges = np.array(edges)
    pk = np.array(peaks, np.float64)

    def margin(vals):
        # the margin the full lines keep, as a straight line down the page fitted to the
        # line ends that agree with it: a paragraph's short last line, an indent, a drop
        # capital or the dark edge of a leaf next to the type all fall outside it
        best = None
        for i in range(len(pk)):
            for j in range(i + 1, len(pk)):
                k = (vals[j] - vals[i]) / (pk[j] - pk[i])
                inl = np.abs(vals - (vals[i] + k * (pk - pk[i]))) <= 3
                if best is None or inl.sum() > best.sum():
                    best = inl
        a1, a0 = np.polyfit(pk[best], vals[best], 1)
        return a0, a1
    vv_ = np.arange(fh, dtype=np.float64)
    r0, r1 = margin(ends[:, 1].astype(np.float64))
    l0, l1 = margin(ends[:, 0].astype(np.float64))
    right = r0 + r1 * vv_
    left = l0 + l1 * vv_
    # and never nearer the paper's edge than the type keeps on the page (a Chinese line
    # ends in a full square where English often ends in a narrow letter)
    er = np.interp(vv_, pk, edges[:, 1].astype(np.float64))
    el = np.interp(vv_, pk, edges[:, 0].astype(np.float64))
    right = np.minimum(right - 1, er - 6)
    left = np.maximum(left + 1, el + 6)
    fit_page.margins = np.stack([left, right], 1)
    fit_page.lines = (pk, ends, edges, pitch)
    # kept a few pixels inside: by the spine the page curls away and the edge of the paper
    # cuts the first letters off, which a wide Chinese character shows plainly
    u0 = int(np.percentile(ends[:, 0], 30)) + 4
    u1 = int(np.percentile(ends[:, 1], 70)) + 1 - 4
    return Xs.astype(np.float32), Ys.astype(np.float32), (u0, v0, u1, v1)


def _splat(cov_flat, X, Y, shape, scale):
    """Carry a flat coverage, `scale` pixels to each flat pixel of the maps, onto the image
    by forward splatting (bilinear weights, oversampled), so it stays smooth where the page
    is foreshortened."""
    cv2, np = _np()
    h, w = shape
    fh, fw = cov_flat.shape
    up = 2
    src = cv2.resize(cov_flat, (fw * up, fh * up), interpolation=cv2.INTER_LINEAR)
    # map coordinates at the centres of the oversampled flat pixels
    gx = (np.arange(fw * up) + 0.5) / (scale * up) - 0.5
    gy = (np.arange(fh * up) + 0.5) / (scale * up) - 0.5
    mx, my = np.meshgrid(gx.astype(np.float32), gy.astype(np.float32))
    xs = cv2.remap(X, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).ravel()
    ys = cv2.remap(Y, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).ravel()
    v = src.ravel()
    acc = np.zeros(h * w, np.float64)
    wsum = np.zeros(h * w, np.float64)
    x0 = np.floor(xs).astype(np.int64)
    y0 = np.floor(ys).astype(np.int64)
    fx = xs - x0
    fy = ys - y0
    for dx, dy, wt in ((0, 0, (1 - fx) * (1 - fy)), (1, 0, fx * (1 - fy)), (0, 1, (1 - fx) * fy), (1, 1, fx * fy)):
        xx, yy = x0 + dx, y0 + dy
        ok = (xx >= 0) & (xx < w) & (yy >= 0) & (yy < h)
        idx = yy[ok] * w + xx[ok]
        np.add.at(acc, idx, v[ok] * wt[ok])
        np.add.at(wsum, idx, wt[ok])
    return (acc / np.maximum(wsum, 1e-6)).reshape(h, w).astype(np.float32)


def warped_text(layout, blk, text, fonts_dir, shape, seed, strips=32, img=None):
    """Text on a curved or slanted page (an open book): set flat on a blank sheet at twice
    the size, then bend onto the page between the `warp` curves: `top` and `bottom` are
    polylines left to right along the top of the first line and the bottom of the last;
    the sides are the straight lines joining their ends. Returns the ink coverage (0..1)."""
    cv2, np = _np()
    top, ltop = _resample(blk['warp']['top'], strips)
    bot, lbot = _resample(blk['warp']['bottom'], strips)
    fw = int(round((ltop + lbot) / 2 * WARP_SCALE))
    fh = int(round((np.hypot(*(bot[0] - top[0])) + np.hypot(*(bot[-1] - top[-1]))) / 2 * WARP_SCALE))
    if blk['warp'].get('sheet'):
        # a sheet of another shape is stretched to fit: tall condensed lettering on a cover
        fw, fh = (int(round(v * WARP_SCALE)) for v in blk['warp']['sheet'])
    fit = None
    if blk['warp'].get('fit') and img is not None:
        # an open book: the bend is measured from the original lines of type
        X, Y, (u0, v0, u1, v1) = fit_page(img, blk['warp'])
        # each line between the margins the original lines keep at its height (the page is
        # not straightened across, so the margins slant and step where the paper curls);
        # `inset`: [left, right] pixels more inside
        il, ir = blk['warp'].get('inset', (0, 0))
        mg = fit_page.margins[v0:v1] + [il, -ir]
        u0, u1 = int(np.floor(mg[:, 0].min())), int(np.ceil(mg[:, 1].max()))
        fw, fh = (u1 - u0) * WARP_SCALE, (v1 - v0) * WARP_SCALE
        fit = (X, Y, u0, v0)
    sub = {k: v for k, v in blk.items() if k not in ('warp', 'poly', 'rect', 'erase', 'id')}
    for key in WARP_KEYS:
        if key in sub:
            sub[key] = sub[key] * WARP_SCALE
    if 'lines' in sub:
        sub['lines'] = [[v * WARP_SCALE for v in ln] for ln in sub['lines']]
    sub.update(id='t', rect=[0, 0, fw, fh])
    if fit:
        sub['margins'] = np.repeat((mg - u0) * WARP_SCALE, WARP_SCALE, axis=0).tolist()
    flat_layout = {k: v for k, v in layout.items() if k not in ('blocks', 'clear', 'marks', 'paper_min', 'fill')}
    flat_layout.update(blocks=[sub], ink=[0, 0, 0], grain=0)
    flat = render(np.full((fh, fw, 3), 255, np.uint8), flat_layout, {'t': text}, fonts_dir, seed)
    cov_flat = cv2.GaussianBlur(1 - flat.astype(np.float32).mean(2) / 255, (0, 0), 0.6 * WARP_SCALE / 2)
    h, w = shape
    if fit:
        X, Y, u0, v0 = fit
        full = np.zeros((X.shape[0] * WARP_SCALE, X.shape[1] * WARP_SCALE), np.float32)
        full[v0 * WARP_SCALE:v0 * WARP_SCALE + fh, u0 * WARP_SCALE:u0 * WARP_SCALE + fw] = cov_flat
        return _splat(full, X, Y, shape, WARP_SCALE)
    cov = np.zeros((h, w), np.float32)
    us = np.linspace(0, fw, strips + 1)
    for i in range(strips):
        src = np.float32([[us[i], 0], [us[i + 1], 0], [us[i + 1], fh], [us[i], fh]])
        dst = np.float32([top[i], top[i + 1], bot[i + 1], bot[i]])
        M = cv2.getPerspectiveTransform(src, dst)
        piece = cv2.warpPerspective(cov_flat, M, (w, h), flags=cv2.INTER_LINEAR)
        mask = np.zeros((h, w), np.uint8)
        cv2.fillConvexPoly(mask, np.round(dst + [[-.5, 0], [.5, 0], [.5, 0], [-.5, 0]]).astype(np.int32), 1)
        cov = np.where(mask > 0, np.maximum(cov, piece), cov)
    return cov


def clean_plate(img, refs):
    """The paper of `img` without writing, from other images of the same paper: each is
    aligned to `img` (phase correlation of the paper's fine texture, writing left out),
    its writing is masked, and the per-pixel median of what is left is taken. Returns the
    plate (float BGR) and where it is known."""
    cv2, np = _np()

    def ink(g):
        bg = cv2.morphologyEx(g, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
        return cv2.dilate((g < bg * 0.6).astype(np.uint8), np.ones((7, 7), np.uint8)) > 0

    def texture(g, m):
        t = g - cv2.GaussianBlur(g, (0, 0), 2)
        t[m] = 0
        return t
    g0 = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    t0 = texture(g0, ink(g0))
    h, w = g0.shape
    R = 16
    tpl = t0[h // 4:3 * h // 4, w // 4:3 * w // 4]
    stack = []
    for ref in refs:
        g = cv2.cvtColor(ref, cv2.COLOR_BGR2GRAY).astype(np.float32)
        m = ink(g)
        # the offset (whole pixels) of this render's page against ours: best match of the
        # middle of our paper texture within +-R pixels
        area = texture(g, m)[h // 4 - R:3 * h // 4 + R, w // 4 - R:3 * w // 4 + R]
        res = cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED)
        _, best, _, (bx, by) = cv2.minMaxLoc(res)
        if best < 0.5:
            continue        # not the same paper texture (rendered another way)
        dx, dy = bx - R, by - R
        M = np.float32([[1, 0, -dx], [0, 1, -dy]])
        r = cv2.warpAffine(ref.astype(np.float32), M, g0.shape[::-1], borderValue=(-1, -1, -1))
        mm = cv2.warpAffine(m.astype(np.uint8), M, g0.shape[::-1], borderValue=1) > 0
        r[mm | (r[..., 0] < 0)] = np.nan
        stack.append(r)
    if not stack:
        return None, np.zeros((h, w), bool)
    stack = np.stack(stack)
    with np.errstate(all='ignore'):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            plate = np.nanmedian(stack, 0)
    ok = ~np.isnan(plate).any(2)
    return np.nan_to_num(plate), ok


def sheet_text(blk, other, fonts_dir, shape, seed):
    """Another page's document seen in this picture (lying in a box, at an angle): its
    Chinese is set exactly as on that page, on a blank sheet of that page's size, and
    mapped here by the 3x3 homography `H` (that page's pixels to this picture's); `clip`
    keeps only the part of the sheet that is visible. Returns the ink coverage."""
    cv2, np = _np()
    lay = other['layout']
    size = blk.get('sheet', [476, 476])
    s = WARP_SCALE
    flat_layout = {k: v for k, v in lay.items() if k not in ('clear', 'marks', 'paper_min', 'fill', 'plate')}
    blocks = []
    for b in lay['blocks']:
        if blk.get('only') and b['id'] not in blk['only']:
            continue
        b = json.loads(json.dumps(b))
        for key in WARP_KEYS:
            if key in b:
                b[key] = b[key] * s
        for key in ('rect',):
            if key in b:
                b[key] = [v * s for v in b[key]]
        if 'lines' in b:
            b['lines'] = [[v * s for v in ln] for ln in b['lines']]
        if 'paras' in b:
            b['paras'] = [[ind * s, gap] for ind, gap in b['paras']]
        blocks.append(b)
    flat_layout.update(blocks=blocks, ink=[0, 0, 0], grain=0)
    flat = render(np.full((size[1] * s, size[0] * s, 3), 255, np.uint8), flat_layout, other['texts'], fonts_dir, seed)
    cov_flat = 1 - flat.astype(np.float32).mean(2) / 255
    if blk.get('thicken'):      # small far-off type reads bolder than the close-up's
        n = int(blk['thicken'])
        cov_flat = cv2.dilate(cov_flat, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (n, n)))
    H = np.array(blk['H'], np.float64).reshape(3, 3) @ np.diag([1 / s, 1 / s, 1])
    h, w = shape
    # strong minification: blur first so thin strokes don't break up
    scale = float(np.sqrt(abs(np.linalg.det(H[:2, :2]))))
    if scale < 1:
        cov_flat = cv2.GaussianBlur(cov_flat, (0, 0), 0.45 / scale)
    if blk.get('pts'):
        # a curved sheet (a book falling open): the homography plus a smooth correction
        # from matched points [x, y on that page, x, y here], spread by Gaussian weights
        Hp = np.array(blk['H'], np.float64).reshape(3, 3)
        Hi = np.linalg.inv(Hp)
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        grid = cv2.perspectiveTransform(np.dstack([xx, yy]).reshape(-1, 1, 2), Hi).reshape(h, w, 2)
        pts = np.array(blk['pts'], np.float32)
        base = cv2.perspectiveTransform(pts[:, None, 2:4], Hi).reshape(-1, 2)
        resid = pts[:, :2] - base
        sg = blk.get('pts_sigma', 30)
        num = np.zeros((h, w, 2), np.float32)
        den = np.zeros((h, w), np.float32)
        for (px, py), r in zip(pts[:, 2:4], resid):
            wgt = np.exp(-((xx - px) ** 2 + (yy - py) ** 2) / (2 * sg * sg))
            num += wgt[..., None] * r
            den += wgt
        grid += num / (den[..., None] + 1e-3)
        cov = cv2.remap(cov_flat, grid[..., 0] * s, grid[..., 1] * s, cv2.INTER_LINEAR, borderValue=0)
    else:
        cov = cv2.warpPerspective(cov_flat, H, (w, h), flags=cv2.INTER_LINEAR)
    if blk.get('crisp'):
        # shrunk far below the size it was set at, the hand blurs into grey strokes while
        # the original small hand stays black and sharp: strokes are brought up to full
        # ink (the coverage a stroke's middle reaches, scaled to 1) and the edges steepened
        sharp = cov + 0.8 * (cov - cv2.GaussianBlur(cov, (0, 0), 0.8))
        top = float(np.percentile(cov[cov > 0.05], 90)) if (cov > 0.05).any() else 1.0
        cov = np.clip(sharp / max(top * blk['crisp'], 1e-3), 0, 1) ** 0.8
    cov *= blk.get('strength', 1.0)
    if blk.get('clip'):
        m = np.zeros((h, w), np.uint8)
        cv2.fillPoly(m, [np.array(blk['clip'], np.int32)], 1)
        cov *= m
    return cov


def smooth(points, steps=12):
    """Catmull-Rom curve through the points."""
    pts = [points[0]] + list(points) + [points[-1]]
    out = []
    for i in range(1, len(pts) - 2):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[i + 1], pts[i + 2]
        for t in [k / steps for k in range(steps)]:
            t2, t3 = t * t, t * t * t
            out.append(tuple(0.5 * (2 * p1[c] + (-p0[c] + p2[c]) * t + (2 * p0[c] - 5 * p1[c] + 4 * p2[c] - p3[c]) * t2
                                    + (-p0[c] + 3 * p1[c] - 3 * p2[c] + p3[c]) * t3) for c in (0, 1)))
    out.append(tuple(points[-1]))
    return out


def draw_mark(out, mark):
    """A pen or pencil stroke drawn over the page again after the writing under it was
    cleaned away (a crossing-out line, a scribble): {"pts": [[x, y], ...], "width": 1.4,
    "ink": [r, g, b], "alpha": 0.8}."""
    cv2, np = _np()
    from PIL import Image, ImageDraw
    h, w = out.shape[:2]
    scale = 4
    layer = Image.new('L', (w * scale, h * scale), 0)
    d = ImageDraw.Draw(layer)
    pts = [(x * scale, y * scale) for x, y in smooth(mark['pts'])]
    d.line(pts, fill=255, width=max(1, round(mark.get('width', 1.4) * scale)), joint='curve')
    cov = np.asarray(layer.resize((w, h), Image.LANCZOS), np.float32) / 255 * mark.get('alpha', 0.85)
    cov = cv2.GaussianBlur(cov, (0, 0), 0.4)
    ink = np.array(mark.get('ink', [30, 25, 20])[::-1], np.float32)
    return out * (1 - cov[..., None]) + ink[None, None, :] * cov[..., None]
