"""Display-text transforms and measurements shared by build and checks."""

import unicodedata

from .bmfont import ZERO_WIDTH_BREAK

# Chinese line-breaking rules: never start a line with these ...
NO_LINE_START = set('，。、；：？！）」』》〉】”’…—·%,.;:?!)]}')
# ... and never end a line with these.
NO_LINE_END = set('（「『《〈【“‘([{')


def is_wide(ch):
    return unicodedata.east_asian_width(ch) in ('W', 'F')


def display_width(text):
    """Width in full-width cells: CJK counts 1, other characters 0.5."""
    return sum(1 if is_wide(c) else 0.5 for c in text if c != ZERO_WIDTH_BREAK)


def insert_breaks(text):
    """Insert zero-width break opportunities between CJK characters.

    cocos2d-x 2.1.5 CCLabelBMFont only wraps at whitespace; U+200A is whitespace
    there (isspace_unicode range 0x2000-0x200A) and our fonts give it zero advance.
    """
    out = []
    for i, ch in enumerate(text):
        if i and (is_wide(ch) or is_wide(text[i - 1])):
            prev = text[i - 1]
            if (not prev.isspace() and not ch.isspace() and ch not in NO_LINE_START
                    and prev not in NO_LINE_END and not (prev == ch == '—')
                    and not (prev == ch == '…')):
                out.append(ZERO_WIDTH_BREAK)
        out.append(ch)
    return ''.join(out)
