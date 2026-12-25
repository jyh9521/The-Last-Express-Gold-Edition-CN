#!/usr/bin/env python3
"""Record the supported input manifest from a known-clean installation.

Run only against an unmodified installation; the result is committed and becomes
the identity check used by extract/build/install.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tlecn import common  # noqa: E402

FILES = {
    'TheLastExpressSteam.exe': 'executable (patched: subtitle text, label fonts, save-slot text)',
    'libcocos2d.dll': 'engine library (identity only, not patched)',
    'Localization/tle_strings_en.xml': 'UI string table',
    'res/xml/chapters_en.xml': 'chapter screens',
    'res/xml/hints_en.xml': 'hints',
    'res/xml/tutorial_en.xml': 'tutorial popups',
    'res/xml/bio_en.xml': 'biographies',
    'res/xml/credits.html': 'credits',
    'res/menus/chapter/chapters_en.xml': 'mirror of chapters',
    'res/menus/help/hints_en.xml': 'mirror of hints',
    'res/menus/help/tutorial_en.xml': 'mobile tutorial variant',
    'res/menus/bio/bio_en.xml': 'mirror of biographies',
    'res/menus/credits/credits.html': 'mobile credits variant',
    'res/menus/credits/credits-iPad.html': 'tablet credits variant',
    'roms/SBE.zip': 'subtitle archive',
    'res/Ringbearer.ttf': 'TTF label font',
    'res/RINGM.ttf': 'TTF label font used by CCBi layouts',
    'res/menus/main/title_select.png': 'title image',
    'res/menus/settings/title_options.png': 'title image',
    'res/menus/ingame/title_bonus.png': 'title image',
    'res/menus/ingame/back.png': 'button image',
    'res/cursor/Cur17.png': 'inventory icon made from a document page',
    'res/cursor/Cur18.png': 'inventory icon made from a document page',
    'res/cursor/Cur19.png': 'inventory icon made from a document page',
    'res/cursor/Cur21.png': 'inventory icon made from a document page',
    'res/menus/ingame/backgroundInventory-iPad.png': 'inventory screen background with its title',
    'res/menus/ingame/continue.png': 'button image',
    'res/menus/ingame/continue_off.png': 'button image',
    'res/menus/ingame/quit.png': 'button image',
    'res/menus/ingame/quit_off.png': 'button image',
    'res/menus/ingame/replay.png': 'button image',
    'res/menus/ingame/replay_off.png': 'button image',
}
for size in (21, 27):
    FILES[f'BMFonts/CentGothicBMFont{size}.fnt'] = 'bitmap font'
    FILES[f'BMFonts/CentGothicBMFont{size}.png'] = 'bitmap font atlas'
for size in (21, 27, 29, 33, 38):
    FILES[f'BMFonts/RingbearerBMFont{size}.fnt'] = 'bitmap font'
    FILES[f'BMFonts/RingbearerBMFont{size}.png'] = 'bitmap font atlas'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--game')
    ap.add_argument('--id', default='steam-252710-build-911634')
    args = ap.parse_args(argv)
    gdir = common.game_dir(args.game)
    files = []
    for rel in sorted(FILES):
        p = gdir / rel
        files.append({'path': rel, 'size': p.stat().st_size, 'sha256': common.sha256_file(p),
                      'role': FILES[rel]})
    out = {'id': args.id,
           'game': 'The Last Express Gold Edition',
           'platform': 'Windows, Steam app 252710, build 911634',
           'note': 'Recorded from a clean Steam installation; other builds are unsupported until added.',
           'files': files}
    common.MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    common.MANIFEST.write_text(json.dumps(out, indent=1) + '\n', encoding='utf-8', newline='\n')
    print(f'wrote {len(files)} entries to {common.MANIFEST.relative_to(common.ROOT)}')


if __name__ == '__main__':
    main()
