#!/usr/bin/env python3
"""Apply translations from a JSON object {id: value} to a catalog.

value is a string (translated), {"keep": reason} (keep_source) or {"empty": reason}.
Changed targets are set back to review state 'draft'.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tlecn import common  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('catalog')
    ap.add_argument('updates', type=Path)
    args = ap.parse_args(argv)
    cat = common.read_catalog(args.catalog)
    updates = json.loads(args.updates.read_text(encoding='utf-8'))
    by_id = {e['id']: e for e in cat['strings']}
    unknown = [k for k in updates if k not in by_id]
    if unknown:
        print(f'unknown IDs: {unknown[:10]}')
        return 1
    changed = 0
    for id_, value in updates.items():
        e = by_id[id_]
        if isinstance(value, dict) and 'keep' in value:
            new = (e['source'], 'keep_source', value['keep'])
        elif isinstance(value, dict) and 'empty' in value:
            new = ('', 'intentional_empty', value['empty'])
        else:
            new = (value, 'translated', '')
        if (e['target'], e['disposition'], e['reason']) != new:
            e['target'], e['disposition'], e['reason'] = new
            e['review'] = 'draft'
            changed += 1
    common.write_catalog(args.catalog, cat)
    left = sum(1 for e in cat['strings'] if e['disposition'] == 'untranslated')
    print(f'{args.catalog}: {changed} changed, {left} untranslated left')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
