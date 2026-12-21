"""Extend the game's BMFont (AngelCode text format) files with Chinese glyphs.

The original glyph bitmaps and metrics are kept for every character the original font
has (unless listed in OVERRIDE); new characters are rasterized from an OFL font and
styled like the original atlas (fill colour plus a thin dark outline). The output is a
single atlas page, because cocos2d-x 2.1.5 CCLabelBMFont reads page 0 only.
"""

import re
from collections import Counter

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

# Characters drawn from the Chinese font even though the original font has them,
# so that Chinese punctuation looks full-width and consistent.
OVERRIDE = set('·')
ZERO_WIDTH_BREAK = '\u200a'  # treated as whitespace by cocos2d-x isspace_unicode()

KV = re.compile(r'(\w+)=("[^"]*"|\S+)')


def parse_fnt(text):
    font = {'info': None, 'common': None, 'page': None, 'chars': {}, 'kernings': []}
    for line in text.splitlines():
        if not line.strip():
            continue
        tag, _, rest = line.partition(' ')
        fields = dict(KV.findall(rest))
        if tag == 'info':
            font['info'] = rest
        elif tag == 'common':
            font['common'] = {k: int(v) for k, v in fields.items()}
        elif tag == 'page':
            font['page'] = fields
        elif tag == 'char':
            c = {k: int(v) for k, v in fields.items()}
            font['chars'][c['id']] = c
        elif tag == 'kerning':
            font['kernings'].append({k: int(v) for k, v in fields.items()})
    if font['common'] is None or font['common'].get('pages') != 1:
        raise ValueError('expected a single-page BMFont')
    return font


def detect_style(atlas):
    """Most common opaque colour of the original atlas = glyph fill colour."""
    counts = Counter()
    px = atlas.load()
    w, h = atlas.size
    for y in range(0, h):
        for x in range(0, w):
            r, g, b, a = px[x, y]
            if a > 240 and (r + g + b) > 300:
                counts[(r, g, b)] += 1
    return counts.most_common(1)[0][0] if counts else (255, 255, 255)


def render_glyph(font, ch, fill, outline=1):
    """Return (image, xoffset_from_origin, top_from_baseline, xadvance)."""
    left, top, right, bottom = font.getbbox(ch, anchor='ls')
    adv = font.getlength(ch)
    if right <= left or bottom <= top:
        return None, 0, 0, round(adv)
    pad = outline + 1
    w, h = right - left + 2 * pad, bottom - top + 2 * pad
    mask = Image.new('L', (w, h), 0)
    ImageDraw.Draw(mask).text((pad - left, pad - top), ch, font=font, fill=255, anchor='ls')
    # the original atlases have a fully opaque black ring round every letter; a softer one
    # lets light backgrounds show through and the subtitles become hard to read
    shadow = mask.filter(ImageFilter.MaxFilter(2 * outline + 1)).filter(ImageFilter.GaussianBlur(0.5))
    shadow = shadow.point(lambda v: min(255, int(v * 1.6)))
    img = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    img.putalpha(shadow)
    face = Image.new('RGBA', (w, h), fill + (255,))
    face.putalpha(mask)
    img.alpha_composite(face)
    return img, left - pad, top - pad, round(adv)


class ShelfPacker:
    def __init__(self, width, spacing=1):
        self.width, self.spacing = width, spacing
        self.x = self.y = self.row_h = 0

    def place(self, w, h):
        if self.x + w > self.width:
            self.x, self.y, self.row_h = 0, self.y + self.row_h + self.spacing, 0
        pos = (self.x, self.y)
        self.x += w + self.spacing
        self.row_h = max(self.row_h, h)
        return pos

    @property
    def height(self):
        return self.y + self.row_h


def build_font(fnt_text, atlas, ttf_path, variation, size, chars, png_name, width=2048, outline=1):
    """Return (fnt_text, atlas_image, missing_chars)."""
    src = parse_fnt(fnt_text)
    atlas = atlas.convert('RGBA')
    fill = detect_style(atlas)
    base = src['common']['base']
    cjk = ImageFont.truetype(str(ttf_path), size)
    if variation:
        cjk.set_variation_by_axes([variation])

    glyphs = {}  # id -> (image or None, xoffset, yoffset, xadvance)
    for cid, c in src['chars'].items():
        if chr(cid) in OVERRIDE:
            continue
        img = None
        if c['width'] and c['height']:
            img = atlas.crop((c['x'], c['y'], c['x'] + c['width'], c['y'] + c['height']))
        glyphs[cid] = (img, c['xoffset'], c['yoffset'], c['xadvance'])

    missing = []
    cmap = set()
    try:
        from fontTools.ttLib import TTFont
        cmap = set(TTFont(str(ttf_path), lazy=True).getBestCmap())
    except Exception:  # pragma: no cover - fontTools is listed as a dependency
        cmap = None
    for ch in sorted(set(chars) | {ZERO_WIDTH_BREAK}):
        cid = ord(ch)
        if cid in glyphs or cid < 32:
            continue
        if ch == ZERO_WIDTH_BREAK:
            glyphs[cid] = (None, 0, base, 0)
            continue
        if cmap is not None and cid not in cmap:
            missing.append(ch)
            continue
        img, xo, top, adv = render_glyph(cjk, ch, fill, outline)
        glyphs[cid] = (img, xo, base + top, adv)

    # Pack tallest first for a compact shelf layout; output order stays by code point.
    order = sorted((g for g in glyphs.items() if g[1][0] is not None),
                   key=lambda g: (-g[1][0].height, g[0]))
    packer = ShelfPacker(width)
    placed = {}
    for cid, (img, *_rest) in order:
        placed[cid] = packer.place(img.width, img.height)
    height = 64
    while height < packer.height:
        height *= 2
    if height > 4096:
        raise ValueError(f'atlas would need {width}x{packer.height}; too many glyphs')
    out = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    for cid, (img, *_rest) in order:
        out.paste(img, placed[cid])

    common = dict(src['common'])
    common.update(scaleW=width, scaleH=height, pages=1)
    lines = [f"info {src['info']}",
             'common ' + ' '.join(f'{k}={v}' for k, v in common.items()),
             f'page id=0 file="{png_name}"',
             f'chars count={len(glyphs)}']
    for cid in sorted(glyphs):
        img, xo, yo, adv = glyphs[cid]
        x, y = placed.get(cid, (0, 0))
        w, h = (img.width, img.height) if img is not None else (0, 0)
        lines.append(f'char id={cid} x={x} y={y} width={w} height={h} '
                     f'xoffset={xo} yoffset={yo} xadvance={adv} page=0 chnl=0')
    kern = [k for k in src['kernings'] if k['first'] in glyphs and k['second'] in glyphs]
    if kern:
        lines.append(f'kernings count={len(kern)}')
        for k in kern:
            lines.append(f"kerning first={k['first']} second={k['second']} amount={k['amount']}")
    return '\n'.join(lines) + '\n', out, missing
