#!/usr/bin/env python3
"""Render sample lines with a built BMFont, to inspect glyph metrics offline.

This is a simple left-to-right renderer (no wrapping); it is not the game's renderer.
"""

import argparse
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tlecn.bmfont import parse_fnt  # noqa: E402


def render(fnt_path, lines, bg=(30, 30, 50, 255), scale=1):
    fnt_path = Path(fnt_path)
    font = parse_fnt(fnt_path.read_text(encoding='utf-8'))
    atlas = Image.open(fnt_path.with_name(font['page']['file'].strip('"'))).convert('RGBA')
    lh = font['common']['lineHeight']
    kern = {(k['first'], k['second']): k['amount'] for k in font['kernings']}
    width = 40 + max(sum(font['chars'].get(ord(c), {'xadvance': 0})['xadvance'] for c in l) for l in lines)
    img = Image.new('RGBA', (width, lh * len(lines) + 20), bg)
    missing = set()
    for row, line in enumerate(lines):
        x, y, prev = 20, 10 + row * lh, None
        for ch in line:
            c = font['chars'].get(ord(ch))
            if c is None:
                missing.add(ch)
                continue
            if prev is not None:
                x += kern.get((prev, ord(ch)), 0)
            if c['width']:
                g = atlas.crop((c['x'], c['y'], c['x'] + c['width'], c['y'] + c['height']))
                img.alpha_composite(g, (x + c['xoffset'], y + c['yoffset']))
            x += c['xadvance']
            prev = ord(ch)
    if scale != 1:
        img = img.resize((img.width * scale, img.height * scale), Image.NEAREST)
    return img, missing


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('fnt')
    ap.add_argument('out')
    ap.add_argument('lines', nargs='+')
    ap.add_argument('--scale', type=int, default=1)
    a = ap.parse_args(argv)
    img, missing = render(a.fnt, a.lines, scale=a.scale)
    img.save(a.out)
    if missing:
        print('missing glyphs:', ''.join(sorted(missing)))
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
