#!/usr/bin/env python3
"""Extract English source text from the game into locales/zh-CN/catalog/*.json.

Existing translations are kept by stable ID; changed sources are flagged for review.
"""

import argparse
import io
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tlecn import common, formats, images, resources as R  # noqa: E402


def extract_xml(gdir, name, rel, kind):
    text = (gdir / rel).read_text(encoding='utf-8')
    leaves = formats.xml_leaves(text, kind)
    groups = R.LINE_GROUPS.get(name, {})
    by_key = {key: src for key, _t, _a, _b, src in leaves}
    grouped = {tag: (unit, tags) for unit, tags in groups.items() for tag in tags}
    fresh, done = [], set()
    for key, tag, _a, _b, src in leaves:
        if name == 'ui' and key in R.UI_RESOURCE_KEYS:
            continue
        if tag in grouped:
            unit, tags = grouped[tag]
            num = key.split(':')[0]
            uid = f'{num}:{unit}'
            if uid in done:
                continue
            done.add(uid)
            lines = [by_key.get(f'{num}:{t}', '') for t in tags]
            while len(lines) > 1 and not lines[-1].strip():
                lines.pop()
            src = '\n'.join(lines)
            key = uid
        fresh.append(common.new_entry(f'{name}:{key}', rel, R.context_for(name, key),
                                      R.role_for(name, key), src))
    return fresh


def extract_credits(gdir):
    text = (gdir / R.CREDITS_FILE).read_text(encoding='utf-8')
    fresh = []
    for key, cls, _a, _b, src in formats.credits_entries(text):
        fresh.append(common.new_entry(f'credits:{key}', R.CREDITS_FILE,
                                      f'credits paragraph, class/id {cls}', 'other', src))
    return fresh


def extract_sbe(gdir):
    fresh = []
    with zipfile.ZipFile(gdir / R.SBE_ZIP) as z:
        names = sorted(n for n in z.namelist()
                       if n.upper().startswith(R.SBE_LANG + '/') and n.upper().endswith('.SBE'))
        for n in names:
            cues, _ = formats.sbe_parse(z.read(n))
            base = n.split('/', 1)[1].rsplit('.', 1)[0]
            for i, (start, stop, top, bot) in enumerate(cues):
                text = top + '\n' + bot if bot.strip() else top
                ctx = f'subtitle {base} cue {i + 1}/{len(cues)}, ticks {start}-{stop}; newline = top/bottom line'
                fresh.append(common.new_entry(f'sbe:{base}:{i + 1:02d}', f'{R.SBE_ZIP}:{n}',
                                              ctx, 'dialogue', text))
    return fresh


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--game', help='game installation directory')
    args = ap.parse_args(argv)
    gdir = common.game_dir(args.game)
    problems = common.verify_inputs(gdir)
    if problems:
        print('\n'.join(problems))
        print('FAIL: input files do not match manifests/steam-windows-input.json')
        return 1
    rev = common.load_manifest()['id']
    jobs = {name: (lambda n=name, r=rel, k=kind: extract_xml(gdir, n, r, k))
            for name, (rel, kind, _m) in R.XML_RESOURCES.items()}
    jobs['credits'] = lambda: extract_credits(gdir)
    jobs['subtitles'] = lambda: extract_sbe(gdir)
    jobs['images'] = lambda: [common.new_entry(f'image:{rel}', rel, f'image lettering; {ctx}', 'other', src)
                              for rel, (_k, src, ctx) in images.IMAGES.items()]
    for name, job in jobs.items():
        count, retired = common.merge(name, rev, job())
        print(f'{name}: {count} entries' + (f'; retired {len(retired)}: {retired[:5]}' if retired else ''))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
