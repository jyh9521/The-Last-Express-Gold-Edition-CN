"""Chinese versions of language-specific backgrounds in roms/BG.zip.

A BG entry is a 16-byte header (x, y, width, height as uint32) followed by a JPEG image.
The 15 ending pages (EN/end*.BG) show a handwritten journal page in a spotlight; the
narrator reads the same text (END*.SND). Their Chinese text is the translation of that
narration from the voice catalog, so there is nothing extra to translate.

The English handwriting is removed by inpainting the ink strokes (dark against the local
paper brightness), then the Chinese text is laid on as ink that darkens the paper, so the
spotlight and paper grain stay the image's own.
"""

import io
import zipfile

from . import common

BG_ZIP = 'roms/BG.zip'
HAND_FONT = 'LongCang-Regular.ttf'
END_PAGES = ['end1009b', 'end1046', 'end1047', 'end1112', 'end1112a', 'end1503', 'end1505a', 'end1505b',
             'end1610', 'end1612a', 'end1612c', 'end1612d', 'endalrm1', 'endalrm2', 'endalrm3']
NO_LINE_START = '，。、；：！？”’）》」…—'


def page_text(name, voice_targets):
    parts, i = [], 1
    while f'voice:{name.upper()}:{i:02d}' in voice_targets:
        parts.append(voice_targets[f'voice:{name.upper()}:{i:02d}'])
        i += 1
    return ''.join(parts).replace('\n', '')


DOT = '\u00b7'      # the handwriting font has no middle dot; it is drawn as a small ink dot


def advance(font, ch):
    return font.size * 0.5 if ch == DOT else font.getlength(ch)


def text_width(font, text):
    return sum(advance(font, ch) for ch in text)


def draw_line(d, x, y, line, font):
    for ch in line:
        if ch == DOT:
            r = font.size * 0.07
            cx, cy = x + font.size * 0.25, y + font.size * 0.62
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
        else:
            d.text((x, y), ch, font=font, fill=255)
        x += advance(font, ch)


def wrap(text, font, width):
    lines, cur = [], ''
    for ch in text:
        if cur and text_width(font, cur + ch) > width and ch not in NO_LINE_START:
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    return lines


def journal_page(jpeg, text, font_path):
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
    img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    close = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
    illum = cv2.GaussianBlur(close, (0, 0), 6)
    ink = (illum - gray) / np.maximum(illum, 1)
    mask = ((ink > 0.15) & (illum > 18)) | (((close - gray) > 3.5) & (illum > 4) & (illum <= 18))
    mask = cv2.dilate(mask.astype(np.uint8) * 255, np.ones((3, 3), np.uint8))
    clean = cv2.inpaint(img, mask, 4, cv2.INPAINT_TELEA).astype(np.float32)
    # paper grain inside the repaired strokes (the paper has a diagonal texture)
    noise = np.random.default_rng(1).normal(0, 1, gray.shape).astype(np.float32)
    k = np.fliplr(np.eye(9, dtype=np.float32)) / 9
    grain = cv2.filter2D(noise, -1, k) * 0.05
    clean *= 1 + grain[..., None] * (mask[..., None] > 0)
    # text block: across the width of the original writing; vertically within the brightest part of
    # the spotlight when the text fits there at a readable size, else where the writing was
    ys, xs = np.where((mask > 0) & (illum > 0.35 * illum.max()))
    x0, x1 = np.percentile(xs, 1), np.percentile(xs, 99)
    boxes = [(np.percentile(ys, 1), np.percentile(ys, 99))]
    ys, _ = np.where(illum > 0.5 * illum.max())
    boxes.insert(0, (np.percentile(ys, 2), np.percentile(ys, 98)))
    width = (x1 - x0) * 0.95
    best = None
    for y0, y1 in boxes:
        for size in range(28, 13, -1):
            font = ImageFont.truetype(font_path, size)
            lines = wrap(text, font, width)
            step = size * 1.6
            if step * len(lines) <= (y1 - y0) * 0.95:
                break
        if best is None or size >= 19 and best[0] < 19 or size > best[0] + 3:
            best = (size, font, lines, step, y0, y1)
        if size >= 19:
            break
    size, font, lines, step, y0, y1 = best
    h, w = gray.shape
    layer = Image.new('L', (w, h), 0)
    d = ImageDraw.Draw(layer)
    top = (y0 + y1) / 2 - step * len(lines) / 2
    for i, line in enumerate(lines):
        draw_line(d, (x0 + x1) / 2 - width / 2, top + i * step, line, font)
    a = cv2.GaussianBlur(np.asarray(layer, np.float32) / 255, (0, 0), 0.5)
    out = clean * (1 - 0.9 * a[..., None])
    ok, enc = cv2.imencode('.jpg', np.clip(out, 0, 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 92])
    if not ok:
        raise ValueError('JPEG encoding failed')
    return enc.tobytes()


def layout_pages():
    """The document pages of locales/zh-CN/bg-layout.json: {image name: page spec}."""
    import json
    path = common.LOCALE_DIR / 'bg-layout.json'
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding='utf-8'))['pages']


def page_texts(name, spec, targets, pages):
    """The Chinese for each block of a page. A block that shows another page's document
    (`from`, seen at an angle in a wider shot) gets that page's layout and texts."""
    texts = {}
    for b in spec['blocks']:
        if b.get('from'):
            other = pages[b['from']]
            texts[b['id']] = {'layout': other,
                              'texts': {o['id']: targets.get(f'bg:{b["from"]}:{o["id"]}') for o in other['blocks']}}
        else:
            texts[b['id']] = targets.get(f'bg:{name}:{b["id"]}')
    return texts


def document_page(jpeg, spec, texts, plates=()):
    import cv2
    import numpy as np
    from . import pagetext, reportpage
    img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    refs = [cv2.imdecode(np.frombuffer(p, np.uint8), cv2.IMREAD_COLOR) for p in plates]
    quality = 92
    if spec.get('report'):
        out, quality = reportpage.render(spec['report'], img, texts, common.VENDOR_DIR / 'fonts', refs), 95
    else:
        out = pagetext.render(img, spec, texts, common.VENDOR_DIR / 'fonts', seed=spec.get('seed', 1), plates=refs)
    ok, enc = cv2.imencode('.jpg', out, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise ValueError('JPEG encoding failed')
    return enc.tobytes()


def changed_entries():
    """Every BG.zip entry the patch may replace."""
    from . import newspaper
    return ({f'EN/{n}.BG' for n in END_PAGES} | {f'EN/{n}.BG' for n in layout_pages()}
            | {f'EN/{n}.BG' for n in newspaper.images()})


def build_pages(gdir, voice_targets, bg_targets=None):
    """Returns {BG.zip entry name: new BG bytes}. bg_targets: {bg:<image>:<block>: text}."""
    font_path = str(common.VENDOR_DIR / 'fonts' / HAND_FONT)
    out = {}
    bg_targets = bg_targets or {}
    with zipfile.ZipFile(gdir / BG_ZIP) as z:
        pages = layout_pages()
        for name, spec in sorted(pages.items()):
            texts = page_texts(name, spec, bg_targets, pages)
            if not any(texts.values()):
                continue
            entry = f'EN/{name}.BG'
            data = z.read(entry)
            plates = [z.read(f'EN/{p}.BG')[16:] for p in spec.get('plate', []) if p != name]
            out[entry] = data[:16] + document_page(data[16:], spec, texts, plates)
        for name in END_PAGES:
            text = page_text(name, voice_targets)
            if not text:
                continue
            entry = f'EN/{name}.BG'
            data = z.read(entry)
            out[entry] = data[:16] + journal_page(data[16:], text, font_path)
        from . import newspaper
        out.update(newspaper.build(z, bg_targets))
    return out
