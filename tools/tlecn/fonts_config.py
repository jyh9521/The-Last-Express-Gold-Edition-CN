"""Font choices for the Chinese build. Font files are fetched by tools/fetch_fonts.py."""

import io
import string

from . import common

VENDOR_FONTS = {
    # file name -> (URL, SHA-256); both fonts are SIL Open Font License 1.1.
    'NotoSansSC[wght].ttf': (
        'https://github.com/google/fonts/raw/main/ofl/notosanssc/NotoSansSC%5Bwght%5D.ttf',
        'a3041811a78c361b1de50f953c805e0244951c21c5bd412f7232ef0d899af0da'),
    'NotoSerifSC[wght].ttf': (
        'https://github.com/google/fonts/raw/main/ofl/notoserifsc/NotoSerifSC%5Bwght%5D.ttf',
        '050080d9255a86808f2945bffac582b31ef32bc36411ce29563b4961670c66f9'),
    'OFL.txt': (
        'https://github.com/google/fonts/raw/main/ofl/notosanssc/OFL.txt',
        '1c05c68c34f9708415aada51f17e1b0092d2cea709bf4a94cd38114f9e73d7d9'),
}

# Original BMFont -> Chinese source font, weight and pixel size of the added glyphs.
SANS, SERIF = 'NotoSansSC[wght].ttf', 'NotoSerifSC[wght].ttf'
BMFONTS = {
    'BMFonts/CentGothicBMFont21.fnt': {'ttf': SANS, 'wght': 500, 'size': 20},
    'BMFonts/CentGothicBMFont27.fnt': {'ttf': SANS, 'wght': 500, 'size': 26},
    'BMFonts/RingbearerBMFont21.fnt': {'ttf': SERIF, 'wght': 600, 'size': 20},
    'BMFonts/RingbearerBMFont27.fnt': {'ttf': SERIF, 'wght': 600, 'size': 25},
    'BMFonts/RingbearerBMFont29.fnt': {'ttf': SERIF, 'wght': 600, 'size': 27},
    'BMFonts/RingbearerBMFont33.fnt': {'ttf': SERIF, 'wght': 600, 'size': 31},
    'BMFonts/RingbearerBMFont38.fnt': {'ttf': SERIF, 'wght': 600, 'size': 36},
}

# Always present: ASCII, digits and the Chinese punctuation set used by the style guide.
BASE_CHARS = (string.printable.strip() + ' ' + '，。、；：？！“”‘’（）《》「」『』—…·～')

TTF_TARGET = 'res/Ringbearer.ttf'
TTF_FAMILY = 'Ringbearer'  # cocos2d-x on Windows selects the GDI face by file stem


def check_vendor():
    missing = []
    for name, (_url, digest) in VENDOR_FONTS.items():
        p = common.VENDOR_DIR / 'fonts' / name
        if not p.is_file() or common.sha256_file(p) != digest:
            missing.append(name)
    if missing:
        raise SystemExit(f'missing or changed vendor fonts: {missing}; run python tools/fetch_fonts.py')


def build_ttf(chars):
    """Static Noto Serif SC instance, subset to the used characters, renamed to Ringbearer."""
    from fontTools.ttLib import TTFont
    from fontTools.varLib import instancer
    from fontTools import subset

    font = TTFont(str(common.VENDOR_DIR / 'fonts' / SERIF))
    font = instancer.instantiateVariableFont(font, {'wght': 600})
    opts = subset.Options()
    opts.name_IDs = ['*']
    opts.name_languages = ['*']
    opts.layout_features = ['*']
    opts.notdef_outline = True
    sub = subset.Subsetter(opts)
    sub.populate(text=''.join(sorted(chars)))
    sub.subset(font)
    names = font['name']
    for rec in list(names.names):
        if rec.nameID in (1, 4, 16):
            names.setName(TTF_FAMILY, rec.nameID, rec.platformID, rec.platEncID, rec.langID)
        elif rec.nameID == 6:
            names.setName(TTF_FAMILY, rec.nameID, rec.platformID, rec.platEncID, rec.langID)
        elif rec.nameID == 2:
            names.setName('Regular', rec.nameID, rec.platformID, rec.platEncID, rec.langID)
        elif rec.nameID == 17:
            names.removeNames(nameID=17)
    font['OS/2'].usWeightClass = 400
    buf = io.BytesIO()
    font.save(buf)
    return TTF_TARGET, buf.getvalue()
