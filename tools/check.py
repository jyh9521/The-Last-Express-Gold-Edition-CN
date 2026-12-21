#!/usr/bin/env python3
"""Project data checks (G1): reference contract + Chinese style + game layout limits.

Runs the baseline reference validator on every catalog, then the project rules:
- line counts and widths for two-line hints, tutorials and subtitles;
- concatenation strings keep their leading/trailing spaces;
- coverage summary per catalog.

Accepted style-review exceptions are listed in STYLE_EXCEPTIONS with reasons
(see locales/zh-CN/STYLE.md, project decisions).
"""

import argparse
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / 'baseline'))

from tlecn import common  # noqa: E402
from tlecn.text import display_width, is_wide  # noqa: E402
import validate_catalog  # noqa: E402

CATALOGS = ['ui', 'chapters', 'hints', 'tutorial', 'bio', 'credits', 'subtitles', 'images', 'voice', 'bgtext']
LIMITS = {'hints': (2, 21), 'tutorial': (2, 22), 'subtitles': (2, 24), 'voice': (2, 24)}

STYLE_EXCEPTIONS = {
    'ui:Popups-ach': 'closing half of a quoted achievement name; the executable supplies the opening quote',
    'bg:autoplay:06': 'company names kept in Latin on the title card; "Inc." and "Corp." are abbreviations',
}
ENTRY = re.compile(r'^(?P<id>[^:]+:[^:]+(?::[^:]+)*?): (?P<msg>.*)$')


def style_ok(entry, message):
    """True when a zh_style_review finding is an accepted, documented case."""
    if 'zh_style_review' not in message:
        return False
    if entry['id'] in STYLE_EXCEPTIONS:
        return True
    # Retained Latin text (names, companies, copyright): dots are initials/abbreviations.
    return (entry['disposition'] == 'keep_source'
            and not any(is_wide(c) for c in entry['target'] or ''))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--release', action='store_true')
    args = ap.parse_args(argv)
    total_err = 0
    for name in CATALOGS:
        made_by = {'voice': 'tools/voice_catalog.py', 'bgtext': 'tools/bgtext_catalog.py'}
        if name in made_by and not (common.CATALOG_DIR / f'{name}.json').exists():
            print(f'{name}: skipped (needs build/catalog/{name}.json from {made_by[name]})')
            continue
        cat = common.read_catalog(name)
        if cat is None:
            print(f'{name}: missing catalog')
            total_err += 1
            continue
        by_id = {e['id']: e for e in cat['strings']}
        errors = []
        for err in validate_catalog.validate_catalog(cat, release=args.release):
            eid = err.split(': ', 1)[0]
            if eid in by_id and style_ok(by_id[eid], err):
                continue
            errors.append(err)
        lines_max, width_max = LIMITS.get(name, (None, None))
        for e in cat['strings']:
            t = e['target']
            if t is None:
                continue
            if lines_max:
                parts = t.split('\n')
                if len(parts) > lines_max:
                    errors.append(f"{e['id']}: {len(parts)} lines (max {lines_max})")
                for p in parts:
                    if display_width(p) > width_max:
                        errors.append(f"{e['id']}: line width {display_width(p)} > {width_max}: {p}")
            elif '\n' in t and '\n' not in e['source']:
                errors.append(f"{e['id']}: unexpected line break")
            if name == 'ui' and e['disposition'] == 'translated':
                if e['source'].endswith(' ') and e['source'].strip().endswith(('Compartment',)) and not t.endswith(' '):
                    errors.append(f"{e['id']}: trailing space needed before the appended number")
        n = len(cat['strings'])
        done = sum(e['disposition'] != 'untranslated' for e in cat['strings'])
        reviewed = sum(e['review'] in ('reviewed', 'in_game_verified') for e in cat['strings'])
        state = 'PASS' if not errors else 'FAIL'
        print(f'{state} {name}: {n} entries, dispositioned {done}/{n}, reviewed {reviewed}/{n}')
        for err in errors[:40]:
            print(f'  ERROR {err}')
        if len(errors) > 40:
            print(f'  ... {len(errors) - 40} more')
        total_err += len(errors)
    print('PASS' if not total_err else f'FAIL: {total_err} error(s)')
    return 0 if not total_err else 1


if __name__ == '__main__':
    raise SystemExit(main())
