"""Readers and writers for the text formats used by The Last Express Gold Edition.

Formats are documented in docs/FILE_FORMATS.md.
"""

import re
import struct

# ---------------------------------------------------------------- XML leaves

COMMENT = re.compile(r'<!--.*?-->', re.S)
LEAF = re.compile(r'<([A-Za-z_][\w.-]*)((?:\s[^<>]*?)?)>([^<]*)</\1>')
NAME_ATTR = re.compile(r'\bname="([^"]*)"')
ENTITY = re.compile(r'&(#x[0-9A-Fa-f]+|#[0-9]+|amp|lt|gt|quot|apos);')
NAMED = {'amp': '&', 'lt': '<', 'gt': '>', 'quot': '"', 'apos': "'"}


def unescape(text):
    def rep(m):
        k = m.group(1)
        if k.startswith('#x'):
            return chr(int(k[2:], 16))
        if k.startswith('#'):
            return chr(int(k[1:]))
        return NAMED[k]
    return ENTITY.sub(rep, text)


def escape(text):
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def _segments(text):
    """Yield (is_comment, start, end) spans covering the whole document."""
    pos = 0
    for m in COMMENT.finditer(text):
        if m.start() > pos:
            yield False, pos, m.start()
        yield True, m.start(), m.end()
        pos = m.end()
    if pos < len(text):
        yield False, pos, len(text)


def xml_leaves(text, kind):
    """Return a list of (id, tag, start, end, decoded_text) for translatable leaves.

    kind: 'strings' -> <string name="..."> table, IDs are the name attribute;
          'records' -> <num>N</num> grouped records, IDs are N:tag.
    start/end delimit the raw element text inside the document.
    """
    out = []
    num = None
    seen = {}
    for is_comment, a, b in _segments(text):
        if is_comment:
            continue
        for m in LEAF.finditer(text, a, b):
            tag, attrs, raw = m.group(1), m.group(2), m.group(3)
            if kind == 'strings':
                if tag != 'string':
                    continue
                nm = NAME_ATTR.search(attrs)
                if not nm:
                    continue
                key = nm.group(1)
            else:
                if tag == 'num':
                    num = raw.strip()
                    continue
                if tag in ('unlocked',) or num is None:
                    continue
                key = f'{num}:{tag}'
            if key in seen:
                seen[key] += 1
                key = f'{key}#{seen[key]}'
            else:
                seen[key] = 1
            out.append((key, tag, m.start(3), m.end(3), unescape(raw)))
    return out


def xml_replace(text, kind, mapping, transform=lambda s: s):
    """Replace leaf text by ID; untouched leaves keep their exact bytes."""
    leaves = xml_leaves(text, kind)
    pieces, pos, used = [], 0, set()
    for key, _tag, a, b, _src in leaves:
        if key in mapping:
            pieces.append(text[pos:a])
            pieces.append(escape(transform(mapping[key])))
            pos = b
            used.add(key)
    pieces.append(text[pos:])
    return ''.join(pieces), used


# ---------------------------------------------------------------- credits HTML

P_TAG = re.compile(r'<p\s+(class|id)="([^"]*)"\s*>(.*?)</p>', re.S)


def credits_entries(text):
    out = []
    for i, m in enumerate(P_TAG.finditer(text)):
        out.append((f'{i:03d}', m.group(2), m.start(3), m.end(3), unescape(m.group(3))))
    return out


def credits_replace(text, mapping, transform=lambda s: s):
    pieces, pos, used = [], 0, set()
    for key, _cls, a, b, _src in credits_entries(text):
        if key in mapping:
            pieces += [text[pos:a], escape(transform(mapping[key]))]
            pos = b
            used.add(key)
    pieces.append(text[pos:])
    return ''.join(pieces), used


# ---------------------------------------------------------------- SBE subtitles

SBE_BLOCK = 2048

# The executable maps each SBE character code through a 256-entry table before drawing
# (TheLastExpressSteam.exe 0x4EF0B0): identity, except a few DOS code-page positions that
# become Latin-1 letters. Codes 0x100 and above are written as Unicode by the patched
# executable (see exepatch.py), so Chinese text is stored as UTF-16 code units.
SBE_CHARMAP = list(range(256))
SBE_CHARMAP[0x5F] = 0x2D
for _i, _c in zip(range(0x80, 0x91), (0xC7, 0xFC, 0xE9, 0xE3, 0xE4, 0xE2, 0xE0, 0xE7, 0xEA, 0xEB,
                                      0xE8, 0xEF, 0xEE, 0xEC, 0xC4, 0xC0, 0xC9)):
    SBE_CHARMAP[_i] = _c
for _i, _c in zip(range(0x93, 0x9B), (0xF4, 0xF5, 0xF2, 0xFB, 0xF9, 0xFF, 0xF6, 0xF9)):
    SBE_CHARMAP[_i] = _c
for _i, _c in zip(range(0xA0, 0xA6), (0xE1, 0xED, 0xF3, 0xFA, 0xF1, 0xD1)):
    SBE_CHARMAP[_i] = _c
SBE_CHARMAP[0xA8], SBE_CHARMAP[0xAD], SBE_CHARMAP[0xE1] = 0xBF, 0xA1, 0xDF


def sbe_codes(text):
    """Translated text -> SBE character codes (as a str of code units) that display as `text`."""
    out = []
    for ch in text:
        o = ord(ch)
        if o >= 0x100:
            out.append(ch)
        elif SBE_CHARMAP[o] == o:
            out.append(ch)
        else:
            alt = [i for i in range(256) if SBE_CHARMAP[i] == o]
            if not alt:
                raise ValueError(f'character {ch!r} cannot be shown in subtitles')
            out.append(chr(alt[0]))
    return ''.join(out)


def sbe_parse(data):
    """Parse an SBE file. Returns (cues, used_length); cue = [start, stop, top, bottom]."""
    if len(data) < 2:
        raise ValueError('SBE too short')
    count, = struct.unpack_from('<H', data, 0)
    pos, cues = 2, []
    for _ in range(count):
        if pos + 8 > len(data):
            raise ValueError('SBE cue header out of range')
        start, stop, ntop, nbot = struct.unpack_from('<4H', data, pos)
        pos += 8
        end = pos + 2 * (ntop + nbot)
        if end > len(data):
            raise ValueError('SBE text out of range')
        top = data[pos:pos + 2 * ntop].decode('utf-16le')
        bot = data[pos + 2 * ntop:end].decode('utf-16le')
        pos = end
        cues.append([start, stop, top, bot])
    return cues, pos


def sbe_build(cues, pad=True):
    out = bytearray(struct.pack('<H', len(cues)))
    for start, stop, top, bot in cues:
        for s in (top, bot):
            if any(ord(c) > 0xFFFF for c in s):
                raise ValueError('SBE text must stay in the Basic Multilingual Plane')
        t, b = top.encode('utf-16le'), bot.encode('utf-16le')
        out += struct.pack('<4H', start, stop, len(t) // 2, len(b) // 2) + t + b
    if pad and len(out) % SBE_BLOCK:
        out += bytes(SBE_BLOCK - len(out) % SBE_BLOCK)
    return bytes(out)
