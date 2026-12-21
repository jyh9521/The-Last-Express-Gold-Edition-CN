"""Inventory of the text resources this project extracts and rebuilds."""

# name -> (catalog name, primary file, kind, mirrors written with the same mapping)
XML_RESOURCES = {
    'ui': ('Localization/tle_strings_en.xml', 'strings', []),
    'chapters': ('res/xml/chapters_en.xml', 'records', ['res/menus/chapter/chapters_en.xml']),
    'hints': ('res/xml/hints_en.xml', 'records', ['res/menus/help/hints_en.xml']),
    'tutorial': ('res/xml/tutorial_en.xml', 'records', ['res/menus/help/tutorial_en.xml']),
    'bio': ('res/xml/bio_en.xml', 'records', ['res/menus/bio/bio_en.xml']),
}

CREDITS_FILE = 'res/xml/credits.html'
CREDITS_MIRRORS = ['res/menus/credits/credits.html', 'res/menus/credits/credits-iPad.html']

SBE_ZIP = 'roms/SBE.zip'
SBE_LANG = 'EN'

# Pairs of XML leaves that form one two-line display unit. The catalog stores the pair as
# one entry whose source joins the lines with a newline; the build splits the target back.
LINE_GROUPS = {
    'hints': {'step1': ('str11', 'str12'), 'step2': ('str21', 'str22'), 'step3': ('str31', 'str32')},
    'tutorial': {'text': ('str1', 'str2')},
}

# String-table keys whose value is an image file name, not display text.
UI_RESOURCE_KEYS = {'bonus-title', 'settings-title', 'play-title'}


def role_for(resource, key):
    """Text role by meaning (see locales/zh-CN/STYLE.md)."""
    tag = key.split(':')[-1].split('#')[0]
    if resource == 'chapters':
        return 'story' if tag == 'body' else 'other'
    if resource == 'bio':
        return 'story' if tag == 'body' else 'other'
    if resource == 'hints':
        return 'dialogue'  # Cath's first-person thoughts
    if resource == 'subtitles':
        return 'dialogue'
    return 'other'


def context_for(resource, key):
    if resource == 'ui':
        return f'string table key {key}'
    if resource == 'chapters':
        return f'chapter screen {key}'
    if resource == 'hints':
        return f'hint bubble {key}; Cath thinking aloud; newline separates the two display lines'
    if resource == 'tutorial':
        return f'tutorial popup {key}; newline separates the two display lines'
    if resource == 'bio':
        return f'character biography {key}'
    return key
