#!/usr/bin/env python3
"""Export English speech that has no subtitle file, for transcription.

Writes build/voice/audio/<NAME>.ogg (SND sounds) and <NAME>.wav (cut-scene tracks)
plus build/voice/list.json. Sounds that already have an EN/<NAME>.SBE hold foreign-language
lines the game subtitles itself; some of them also have English speech between those lines.
They are exported too, with 'covered' listing the original cue spans in 1/30 s, so only the
speech outside those spans gets new cues.
"""

import argparse
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tlecn import audio, common, formats, resources as R  # noqa: E402

VOICE_DIR = common.BUILD_DIR / 'voice'
SND_ZIP = 'roms/SND.zip'
NIS_ZIP = 'roms/NIS.zip'
SND_DIRS = ('EN', 'COMMON')
NIS_EN_TRACK = 128


def stem(name):
    return name.rsplit('/', 1)[-1].rsplit('.', 1)[0].upper()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--game')
    a = ap.parse_args(argv)
    gdir = common.game_dir(a.game)
    import build  # noqa: E402  (original files when the patch is installed)
    gdir = build.original_inputs(gdir) if (gdir / build.BACKUP_DIR).is_dir() else gdir
    real = common.game_dir(a.game)
    problems = common.verify_inputs(gdir)
    if problems:
        print('\n'.join(problems))
        return 1
    have_sbe = {}
    with zipfile.ZipFile(gdir / R.SBE_ZIP) as z:
        for n in z.namelist():
            if n.upper().startswith(R.SBE_LANG + '/') and n.upper().endswith('.SBE'):
                have_sbe[stem(n)] = [c[:2] for c in formats.sbe_parse(z.read(n))[0]]

    def covered(name, kind):
        scale = 2 if kind == 'nis' else 1      # NIS cue times are in 1/15 s
        return [[a * scale, b * scale] for a, b in have_sbe[name]]
    out = VOICE_DIR / 'audio'
    out.mkdir(parents=True, exist_ok=True)
    items = []
    with zipfile.ZipFile(real / SND_ZIP) as z:
        for n in z.namelist():
            top = n.split('/', 1)[0].upper()
            if top not in SND_DIRS or not n.upper().endswith('.SND'):
                continue
            path = out / (stem(n) + '.ogg')
            if not path.exists():
                path.write_bytes(audio.snd_ogg(z.read(n)))
            items.append({'name': stem(n), 'kind': 'snd', 'dir': top, 'file': path.name})
            if stem(n) in have_sbe:
                items[-1]['covered'] = covered(stem(n), 'snd')
    with zipfile.ZipFile(real / NIS_ZIP) as z:
        for n in z.namelist():
            if not n.upper().endswith('.NIS'):
                continue
            path = out / (stem(n) + '.wav')
            if not path.exists():
                pcm = audio.nis_track_pcm(z.read(n), NIS_EN_TRACK)
                if not pcm:
                    continue
                audio.write_wav(path, pcm)
            items.append({'name': stem(n), 'kind': 'nis', 'dir': '', 'file': path.name})
            if stem(n) in have_sbe:
                items[-1]['covered'] = covered(stem(n), 'nis')
    items.sort(key=lambda x: x['name'])
    (VOICE_DIR / 'list.json').write_text(json.dumps(items, indent=1), encoding='utf-8')
    print(f'PASS: {len(items)} sounds in {out}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
