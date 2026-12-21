#!/usr/bin/env python3
"""Build the 'bgtext' catalog: the writing on document images in roms/BG.zip (letters,
telegrams, newspapers, diaries) that the page layout file asks to replace.

The English text is transcribed by hand from the images into build/bg/transcripts.json
(not committed: it is game text). Layout, block geometry and style are in
locales/zh-CN/bg-layout.json (committed, no text). Every block in the layout gets one entry,
ID 'bg:<image>:<block>'.

    {"telcath1": {"01": "transcribed line", "02": "..."}, ...}

The newspapers are typeset from locales/zh-CN/news-layout.json instead: one entry per
article, heading or line of a page, ID 'bg:news-<page>:<item>', transcribed under
"news-<page>" in the same file.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tlecn import common, newspaper  # noqa: E402

LAYOUT = common.LOCALE_DIR / 'bg-layout.json'
TRANSCRIPTS = common.BUILD_DIR / 'bg' / 'transcripts.json'
LAYOUT_SCHEMA = 'tle-bg-layout-1'


def load_layout():
    data = json.loads(LAYOUT.read_text(encoding='utf-8'))
    if data.get('schema') != LAYOUT_SCHEMA:
        raise SystemExit(f'{LAYOUT.name}: unexpected schema')
    return data


def main(argv=None):
    if not TRANSCRIPTS.exists():
        raise SystemExit(f'{TRANSCRIPTS.relative_to(common.ROOT)} not found')
    layout = load_layout()
    src = json.loads(TRANSCRIPTS.read_text(encoding='utf-8'))
    fresh, missing = [], []
    for name, page in sorted(layout['pages'].items()):
        for blk in page['blocks']:
            if blk.get('from'):
                continue        # the same document seen elsewhere: uses that page's text
            text = src.get(name, {}).get(blk['id'])
            if text is None:
                missing.append(f'{name}:{blk["id"]}')
                continue
            ctx = f'image roms/BG.zip EN/{name}.BG; {page.get("what", "document")}; block {blk["id"]}'
            fresh.append(common.new_entry(f'bg:{name}:{blk["id"]}', f'bg:{name}', ctx,
                                          blk.get('role', page.get('role', 'other')), text))
    for pname, paper in sorted(newspaper.load().items()):
        shown = sorted(newspaper.images({pname: paper}))
        for it in paper['items']:
            text = src.get(f'news-{pname}', {}).get(it['id'])
            if text is None:
                missing.append(f'news-{pname}:{it["id"]}')
                continue
            ctx = (f'newspaper page {pname} (images {shown[0]} .. {shown[-1]}); '
                   f'{it["kind"]} {it["id"]}, {it.get("n", 1)} English lines')
            fresh.append(common.new_entry(f'bg:news-{pname}:{it["id"]}', f'bg:news-{pname}', ctx,
                                          'story', text))
    if missing:
        raise SystemExit('no transcription for: ' + ', '.join(missing[:20]))
    total, retired = common.merge('bgtext', 'transcribed:' + common.load_manifest()['id'], fresh)
    print(f'PASS: {len(layout["pages"])} pages, {total} blocks; retired IDs: {len(retired)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
