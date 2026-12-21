"""Font choices for the Chinese build. Font files are fetched by tools/fetch_fonts.py."""

import io
import string

from . import common

VENDOR_FONTS = {
    # file name -> (URL, SHA-256); all fonts are SIL Open Font License 1.1.
    'NotoSansSC[wght].ttf': (
        'https://github.com/google/fonts/raw/main/ofl/notosanssc/NotoSansSC%5Bwght%5D.ttf',
        'a3041811a78c361b1de50f953c805e0244951c21c5bd412f7232ef0d899af0da'),
    'NotoSerifSC[wght].ttf': (
        'https://github.com/google/fonts/raw/main/ofl/notoserifsc/NotoSerifSC%5Bwght%5D.ttf',
        '050080d9255a86808f2945bffac582b31ef32bc36411ce29563b4961670c66f9'),
    # handwriting for the ending journal pages in BG.zip
    'LongCang-Regular.ttf': (
        'https://github.com/google/fonts/raw/main/ofl/longcang/LongCang-Regular.ttf',
        'e5bf2c3f24ef2327c6f136d8f73e2f9dfdf44896fdbeb35a9515f44777bb91bc'),
    'OFL-LongCang.txt': (
        'https://github.com/google/fonts/raw/main/ofl/longcang/OFL.txt',
        '603546b7219a94bb59bf8294458194a5010119486354092b66a09a3fd61aeacc'),
    # typewriter text on telegrams and typed letters in BG.zip (a Fangsong face, close to
    # the Chinese printing types of the 1910s); the release ships the font in a zip archive,
    # 'url#member' names the file inside it
    'ZhuqueFangsong-Regular.ttf': (
        'https://github.com/TrionesType/zhuque/releases/download/v0.212/ZhuqueFangsong-v0.212.zip'
        '#ZhuqueFangsong-Regular.ttf',
        '558c62730844fe54ba220146ed62f859d4e2880188d92d985f8921c6e3743bc4'),
    'OFL-Zhuque.txt': (
        'https://raw.githubusercontent.com/TrionesType/zhuque/main/LICENSE.txt',
        '66cc01ad4df62fca6936431a426104cb32a52ce8da49de9a7d643e02d7659043'),
    # brush script for the newspaper's masthead (the English one is blackletter)
    'MaShanZheng-Regular.ttf': (
        'https://github.com/google/fonts/raw/main/ofl/mashanzheng/MaShanZheng-Regular.ttf',
        '6d2546bb189c732a8ca29af9e22457b152387d158aa459e4ac2ce1e51788b7fb'),
    'OFL-MaShanZheng.txt': (
        'https://github.com/google/fonts/raw/main/ofl/mashanzheng/OFL.txt',
        'd7bdb1cee215b689e23c2f95672a6084c790542170648267a55114103d756a08'),
    'OFL.txt': (
        'https://github.com/google/fonts/raw/main/ofl/notosanssc/OFL.txt',
        '1c05c68c34f9708415aada51f17e1b0092d2cea709bf4a94cd38114f9e73d7d9'),
}

# Original BMFont -> Chinese source font, weight and pixel size of the added glyphs.
SANS, SERIF = 'NotoSansSC[wght].ttf', 'NotoSerifSC[wght].ttf'
BMFONTS = {
    'BMFonts/CentGothicBMFont21.fnt': {'ttf': SANS, 'wght': 500, 'size': 20, 'outline': 2},
    'BMFonts/CentGothicBMFont27.fnt': {'ttf': SANS, 'wght': 500, 'size': 26, 'outline': 2},
    'BMFonts/RingbearerBMFont21.fnt': {'ttf': SERIF, 'wght': 600, 'size': 20},
    'BMFonts/RingbearerBMFont27.fnt': {'ttf': SERIF, 'wght': 600, 'size': 25},
    'BMFonts/RingbearerBMFont29.fnt': {'ttf': SERIF, 'wght': 600, 'size': 27},
    'BMFonts/RingbearerBMFont33.fnt': {'ttf': SERIF, 'wght': 600, 'size': 31},
    'BMFonts/RingbearerBMFont38.fnt': {'ttf': SERIF, 'wght': 600, 'size': 36},
}

# Always present: ASCII, digits and the Chinese punctuation set used by the style guide.
BASE_CHARS = (string.printable.strip() + ' ' + '，。、；：？！“”‘’（）《》「」『』—…·～')

# GDI fonts for CCLabelTTF. cocos2d-x on Windows loads the file and selects the GDI face by
# the file stem, so each copy is renamed to its stem.
#   Ringbearer.ttf: labels created with "res/Ringbearer.ttf" (chapters, menus)
#   RINGM.ttf: labels from CCBi layouts ("RINGM.ttf")
#   TLEsans.ttf / TLEsansB.ttf: labels that asked for "Arial" / "Arial-bold" / "Arial-BoldMT";
#     the patched executable points them here (see exepatch.py), so Chinese no longer falls
#     back to whatever system font Windows picks.
TTFS = {
    'res/Ringbearer.ttf': (SERIF, 600),
    'res/RINGM.ttf': (SERIF, 600),
    'res/TLEsans.ttf': (SANS, 500),
    'res/TLEsansB.ttf': (SANS, 700),
}
# Blank glyphs. U+200A is the line-break marker inserted between Chinese characters: zero width.
# U+FFFD is what a half-revealed UTF-8 character turns into during the typewriter effect: one em
# wide, so the line keeps a place for the coming character and a label whose text is only a
# partial character still has a non-zero size (a zero-size GDI text bitmap is a failure path).
BLANK_CHARS = {0x200A: 0, 0xFFFD: 1.0}


def check_vendor():
    missing = []
    for name, (_url, digest) in VENDOR_FONTS.items():
        p = common.VENDOR_DIR / 'fonts' / name
        if not p.is_file() or common.sha256_file(p) != digest:
            missing.append(name)
    if missing:
        raise SystemExit(f'missing or changed vendor fonts: {missing}; run python tools/fetch_fonts.py')


def add_blank_glyphs(font, widths):
    """Map each code point to an outline-free glyph; widths are in em."""
    from fontTools.ttLib.tables._g_l_y_f import Glyph
    upem = font['head'].unitsPerEm
    for cp, em in widths.items():
        name = f'blank{cp:04X}'
        font.setGlyphOrder(font.getGlyphOrder() + [name])
        font['glyf'][name] = Glyph()
        font['hmtx'][name] = (round(em * upem), 0)
        if 'vmtx' in font:
            font['vmtx'][name] = (upem, 0)
        for table in font['cmap'].tables:
            if table.isUnicode():
                table.cmap[cp] = name
    font['maxp'].numGlyphs = len(font.getGlyphOrder())


def build_ttf(chars, src, wght, family):
    """Static instance of a Noto CJK font, subset to the used characters, renamed to `family`."""
    from fontTools.ttLib import TTFont
    from fontTools.varLib import instancer
    from fontTools import subset

    font = TTFont(str(common.VENDOR_DIR / 'fonts' / src))
    font = instancer.instantiateVariableFont(font, {'wght': wght})
    opts = subset.Options()
    opts.name_IDs = ['*']
    opts.name_languages = ['*']
    opts.layout_features = ['*']
    opts.notdef_outline = True
    sub = subset.Subsetter(opts)
    sub.populate(text=''.join(sorted(c for c in chars if ord(c) not in BLANK_CHARS)))
    sub.subset(font)
    add_blank_glyphs(font, BLANK_CHARS)
    names = font['name']
    for rec in list(names.names):
        if rec.nameID in (1, 4, 6, 16):
            names.setName(family, rec.nameID, rec.platformID, rec.platEncID, rec.langID)
        elif rec.nameID == 2:
            names.setName('Regular', rec.nameID, rec.platformID, rec.platEncID, rec.langID)
        elif rec.nameID == 17:
            names.removeNames(nameID=17)
    font['OS/2'].usWeightClass = 400
    font['OS/2'].fsSelection = (font['OS/2'].fsSelection & ~0x21) | 0x40
    font['head'].macStyle = 0
    buf = io.BytesIO()
    font.save(buf)
    return buf.getvalue()


def build_ttfs(chars):
    out = {}
    for rel, (src, wght) in TTFS.items():
        out[rel] = build_ttf(chars, src, wght, rel.rsplit('/', 1)[1].rsplit('.', 1)[0])
    return out
