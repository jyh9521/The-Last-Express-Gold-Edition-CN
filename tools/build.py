#!/usr/bin/env python3
"""Build the Chinese payload into build/payload/ (mirrors the game directory layout).

Only files listed in the input manifest are read, and they must match their hashes.
The result is described by build/payload-manifest.json, which install.py consumes.
"""

import argparse
import io
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tlecn import common, formats, resources as R, text as T  # noqa: E402
from tlecn import bgimages, bmfont, exepatch, fonts_config, images, subhook, zippatch  # noqa: E402

PAYLOAD = common.BUILD_DIR / 'payload'
VOICE_CUES = common.LOCALE_DIR / 'voice-cues.json'
EXE = 'TheLastExpressSteam.exe'
BACKUP_DIR = '_tle_zh_cn_backup'  # same as install.py
SUBTITLE_MAX_WIDTH = 24  # full-width cells per subtitle line
TAIL_SUFFIX = '.tle-tail'        # payload: new end of an archive patched in place
TAIL_ORIG = '.tle-orig-tail'     # backup: the original end (same as install.py)


def read_text(path):
    return path.read_bytes().decode('utf-8')


def write(rel, data):
    out = PAYLOAD / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data if isinstance(data, bytes) else data.encode('utf-8'))


def split_lines(target, count):
    parts = target.split('\n')
    if len(parts) > count:
        raise ValueError(f'too many lines ({len(parts)} > {count}): {target!r}')
    return parts + [''] * (count - len(parts))


def xml_mapping(name):
    """Catalog targets -> leaf-ID mapping, expanding grouped line pairs."""
    tmap = common.targets(name)
    prefix = name + ':'
    groups = R.LINE_GROUPS.get(name, {})
    out = {}
    for id_, target in tmap.items():
        key = id_[len(prefix):]
        num, _, unit = key.partition(':')
        if unit in groups:
            tags = groups[unit]
            for tag, line in zip(tags, split_lines(target, len(tags))):
                out[f'{num}:{tag}'] = line if line.strip() else ' '
        else:
            out[key] = target
    return out


def build_xml(gdir, used_text):
    report = {}
    for name, (rel, kind, mirrors) in R.XML_RESOURCES.items():
        mapping = xml_mapping(name)
        for path in [rel] + mirrors:
            src = read_text(gdir / path)
            out, used = formats.xml_replace(src, kind, mapping, T.insert_breaks)
            write(path, out)
            report[path] = len(used)
        used_text.extend(mapping.values())
    return report


def build_credits(gdir, used_text):
    mapping = {k.split(':', 1)[1]: v for k, v in common.targets('credits').items()}
    by_source = {}
    cat = common.read_catalog('credits')
    for e in cat['strings']:
        if e['id'].split(':', 1)[1] in mapping:
            by_source.setdefault(e['source'], mapping[e['id'].split(':', 1)[1]])
    report = {}
    out, used = formats.credits_replace(read_text(gdir / R.CREDITS_FILE), mapping, T.insert_breaks)
    write(R.CREDITS_FILE, out)
    report[R.CREDITS_FILE] = len(used)
    for path in R.CREDITS_MIRRORS:
        # Mirrors are matched by identical source text, since their paragraph order differs.
        text = read_text(gdir / path)
        mm = {k: by_source[s] for k, _c, _a, _b, s in formats.credits_entries(text) if s in by_source}
        out, used = formats.credits_replace(text, mm, T.insert_breaks)
        write(path, out)
        report[path] = len(used)
    used_text.extend(mapping.values())
    return report


def build_sbe(gdir, used_text):
    tmap = common.targets('subtitles')
    src_zip = gdir / R.SBE_ZIP
    buf = io.BytesIO()
    changed = 0
    with zipfile.ZipFile(src_zip) as zin, zipfile.ZipFile(buf, 'w') as zout:
        infos = zin.infolist()
        en = [i for i in infos if i.filename.upper().startswith(R.SBE_LANG + '/')]
        last_en = en[-1]
        voice, merge = voice_sbe({i.filename.upper() for i in infos}, used_text)
        for info in infos:
            data = zin.read(info)
            name = info.filename
            if name.upper().startswith(R.SBE_LANG + '/') and name.upper().endswith('.SBE'):
                base = name.split('/', 1)[1].rsplit('.', 1)[0]
                cues, _ = formats.sbe_parse(data)
                touched = False
                for i, cue in enumerate(cues):
                    target = tmap.get(f'sbe:{base}:{i + 1:02d}')
                    if target is None:
                        continue
                    top, bottom = split_lines(target, 2)
                    for line in (top, bottom):
                        if T.display_width(line) > SUBTITLE_MAX_WIDTH:
                            raise ValueError(f'subtitle line too wide in {base} cue {i + 1}: {line!r}')
                    cue[2], cue[3] = cue_codes(f'sbe:{base}:{i + 1:02d}', top, bottom)
                    used_text.append(top + bottom)
                    touched = True
                extra = merge.pop(base.upper(), None)
                if extra:
                    cues = no_overlap(sorted(cues + extra, key=lambda c: (c[0], c[1])), base)
                    touched = True
                if touched:
                    data = formats.sbe_build(cues)
                    changed += 1
            zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            zi.compress_type = info.compress_type
            zi.external_attr = info.external_attr
            zi.create_system = info.create_system
            zout.writestr(zi, data)
            if info is last_en:
                for vname, vdata in voice:
                    vi = zipfile.ZipInfo(vname, date_time=info.date_time)
                    vi.compress_type = info.compress_type
                    vi.external_attr = info.external_attr
                    vi.create_system = info.create_system
                    zout.writestr(vi, vdata)
    if merge:
        raise ValueError(f'voice cues marked merge but no SBE in the game: {sorted(merge)}')
    write(R.SBE_ZIP, buf.getvalue())
    return {R.SBE_ZIP: changed, R.SBE_ZIP + ' (new voice subtitles)': len(voice)}


SPEAKERS = common.LOCALE_DIR / 'speakers.json'


def load_speakers():
    """speakers.json: who says each subtitle line, and the colour of each speaker.
    Returns ([(r, g, b)] palette with the default colour first, {cue id: [palette index per line]})."""
    doc = json.loads(SPEAKERS.read_text(encoding='utf-8'))
    order = list(doc['speakers'])
    palette = [tuple(int(doc['default'][i:i + 2], 16) for i in (1, 3, 5))]
    for key in order:
        color = doc['speakers'][key]['color']
        if not re.fullmatch(r'#[0-9A-Fa-f]{6}', color):
            raise ValueError(f'speakers.json: bad colour for {key}: {color!r}')
        palette.append(tuple(int(color[i:i + 2], 16) for i in (1, 3, 5)))
    lines = {}
    for cue_id, who in doc['lines'].items():
        names = who.split('/')
        if len(names) > 2 or any(n not in doc['speakers'] for n in names):
            raise ValueError(f'speakers.json: {cue_id}: unknown speaker in {who!r}')
        lines[cue_id] = [order.index(n) + 1 for n in names]
    return palette, lines


_speaker_lines = None


def cue_codes(cue_id, top, bottom):
    """The two lines of a cue as SBE code units. A line may start with the code unit
    0xE000+n: the patched executable shows that line in colour n of the palette; the
    bottom line takes the colour of the top one unless it has a code of its own."""
    global _speaker_lines
    if _speaker_lines is None:
        _speaker_lines = load_speakers()[1]
    who = _speaker_lines.get(cue_id, [])
    if len(who) == 2 and not (top and bottom):
        raise ValueError(f'speakers.json: {cue_id} names two speakers but has one line')
    top_c, bottom_c = formats.sbe_codes(top), formats.sbe_codes(bottom)
    if who:
        top_c = chr(0xE000 + who[0]) + top_c
    if len(who) == 2 and who[1] != who[0]:
        bottom_c = chr(0xE000 + who[1]) + bottom_c
    return top_c, bottom_c


def no_overlap(cues, name):
    """The game shows the first cue whose end lies after the current time, so a cue that
    runs into the next one hides the start of that one. Rounding to cutscene ticks can
    leave a one-tick overlap: the earlier cue is cut there. A larger overlap is an error
    in the cue times."""
    for a, b in zip(cues, cues[1:]):
        if a[1] > b[0]:
            if a[1] - b[0] > 2 or b[0] <= a[0]:
                raise ValueError(f'subtitle cues overlap in {name}: {a[:2]} and {b[:2]}')
            a[1] = b[0]
    return cues


def sbe_ticks(kind, start, stop):
    """voice-cues.json is in 1/30 s. SBE time counts the sound's audio blocks: 1/30 s for SND
    files but 1/15 s for NIS cutscenes (1470 samples at 22050 Hz per block)."""
    if kind == 'nis':
        return start // 2, max(start // 2 + 1, (stop + 1) // 2)
    return start, stop


def voice_sbe(existing, used_text):
    """Subtitles for speech the game leaves unsubtitled, from voice-cues.json and the voice
    translations. Returns (new EN/<NAME>.SBE files, {NAME: cues to merge into the game's file})."""
    if not VOICE_CUES.exists():
        return [], {}
    cues = json.loads(VOICE_CUES.read_text(encoding='utf-8'))
    tr = common.read_translations('voice')
    if not tr:
        return [], {}
    tmap = {e['id']: e['target'] for e in tr['entries']
            if e['disposition'] == 'translated' and e['target']}
    out, merge = [], {}
    for name, snd in sorted(cues['sounds'].items()):
        sbe_name = f'{R.SBE_LANG}/{name.upper()}.SBE'
        if (sbe_name.upper() in existing) != bool(snd.get('merge')):
            raise ValueError(f'{sbe_name}: "merge" in voice-cues.json does not match the game files')
        rows = []
        for i, (start, stop) in enumerate(snd['cues']):
            start, stop = sbe_ticks(snd['kind'], start, stop)
            target = tmap.get(f'voice:{name}:{i + 1:02d}')
            if not target:
                continue
            top, bottom = split_lines(target, 2)
            for line in (top, bottom):
                if T.display_width(line) > SUBTITLE_MAX_WIDTH:
                    raise ValueError(f'voice subtitle line too wide in {name} cue {i + 1}: {line!r}')
            rows.append([start, stop, *cue_codes(f'voice:{name}:{i + 1:02d}', top, bottom)])
            used_text.append(top + bottom)
        rows.sort(key=lambda r: (r[0], r[1]))    # cues added later sit at the end of the list
        if rows and snd.get('merge'):
            merge[name.upper()] = rows
        elif rows:
            out.append((sbe_name, formats.sbe_build(no_overlap(rows, name))))
    return out, merge


def build_bg(gdir):
    """Ending journal pages and document pages in BG.zip, written as a new archive end
    (see zippatch)."""
    tr = common.read_translations('voice')
    targets = {e['id']: e['target'] for e in (tr['entries'] if tr else [])
               if e['disposition'] == 'translated' and e['target']}
    bg = common.read_translations('bgtext')
    bg_targets = {e['id']: e['target'] for e in (bg['entries'] if bg else [])
                  if e['disposition'] == 'translated' and e['target']}
    pages = bgimages.build_pages(gdir, targets, bg_targets)
    if not pages:
        return {}, []
    keep, tail, sha, size = zippatch.build_tail(gdir / bgimages.BG_ZIP, pages)
    write(bgimages.BG_ZIP + TAIL_SUFFIX, tail)
    entry = {'path': bgimages.BG_ZIP, 'operation': 'tail', 'keep': keep, 'sha256': sha, 'size': size,
             'tail': bgimages.BG_ZIP + TAIL_SUFFIX, 'tail_sha256': common.sha256_bytes(tail)}
    report = {bgimages.BG_ZIP: f'{len(pages)} pages'}
    report.update(images.build_icons(gdir, PAYLOAD, pages, bgimages.BG_ZIP))
    return report, [entry]


def build_exe(gdir):
    tmap = common.targets('ui')
    slots = {n: tmap[f'ui:play-new_slot{n}'] for n in range(1, 5)}
    sections, symbols = subhook.compile_blob()
    sections = subhook.set_palette(sections, symbols, load_speakers()[0])
    data = exepatch.patch((gdir / EXE).read_bytes(), slots, (sections, symbols))
    write(EXE, data)
    return {EXE: f'subtitle display ({len(sections[0][3])} bytes of new code), label fonts, save-slot text'}


def original_inputs(gdir):
    """If the patch is installed, assemble the original inputs from the installer backup."""
    if not common.verify_inputs(gdir):
        return gdir
    backup = gdir / BACKUP_DIR
    if not backup.is_dir():
        return gdir
    tmp = common.BUILD_DIR / 'inputs'
    if tmp.exists():
        shutil.rmtree(tmp)
    journal_path = backup / 'journal.json'
    journal = json.loads(journal_path.read_text(encoding='utf-8'))['files'] if journal_path.exists() else {}
    for e in common.load_manifest()['files']:
        dst = tmp / e['path']
        dst.parent.mkdir(parents=True, exist_ok=True)
        j = journal.get(e['path'], {})
        if j.get('operation') == 'tail' and common.sha256_file(gdir / e['path']) == j['payload_sha256']:
            # installed in place: original = unchanged start + the original end kept in the backup
            with open(gdir / e['path'], 'rb') as f, open(dst, 'wb') as out:
                left = j['keep']
                while left:
                    block = f.read(min(left, 1 << 22))
                    out.write(block)
                    left -= len(block)
                out.write((backup / (e['path'] + TAIL_ORIG)).read_bytes())
            continue
        src = backup / e['path']
        if not src.is_file() or common.sha256_file(src) != e['sha256']:
            src = gdir / e['path']
        shutil.copyfile(src, dst)
    print(f'patch is installed; using original files from {backup}')
    return tmp


def build_fonts(gdir, used_text):
    chars = set(''.join(used_text)) | set(fonts_config.BASE_CHARS)
    chars = {c for c in chars if ord(c) >= 32 and c not in '\n\r\t'}
    report = {}
    for fnt_rel, spec in fonts_config.BMFONTS.items():
        png_rel = fnt_rel[:-4] + '.png'
        fnt_text = read_text(gdir / fnt_rel)
        from PIL import Image
        atlas = Image.open(gdir / png_rel)
        ttf = common.VENDOR_DIR / 'fonts' / spec['ttf']
        text, img, missing = bmfont.build_font(fnt_text, atlas, ttf, spec['wght'], spec['size'],
                                               chars, Path(png_rel).name, outline=spec.get('outline', 1))
        if missing:
            raise ValueError(f'{fnt_rel}: characters missing from {spec["ttf"]}: {"".join(missing)}')
        write(fnt_rel, text)
        out = io.BytesIO()
        img.save(out, 'PNG', optimize=True)
        write(png_rel, out.getvalue())
        report[fnt_rel] = f'{text.count(chr(10) + "char ")} glyphs, atlas {img.size[0]}x{img.size[1]}'
    for ttf_rel, data in fonts_config.build_ttfs(chars).items():
        write(ttf_rel, data)
        report[ttf_rel] = f'{len(data)} bytes'
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--game')
    ap.add_argument('--skip-fonts', action='store_true', help='text only (fast check)')
    args = ap.parse_args(argv)
    gdir = original_inputs(common.game_dir(args.game))
    problems = common.verify_inputs(gdir)
    if problems:
        print('\n'.join(problems))
        print('FAIL: input files do not match the supported manifest; nothing written')
        return 1
    fonts_config.check_vendor()
    if PAYLOAD.exists():
        shutil.rmtree(PAYLOAD)
    PAYLOAD.mkdir(parents=True)
    used = []
    report = {}
    report.update(build_xml(gdir, used))
    report.update(build_credits(gdir, used))
    report.update(build_sbe(gdir, used))
    report.update(images.build_images(gdir, PAYLOAD, used))
    report.update(build_exe(gdir))
    bg_report, tails = build_bg(gdir)
    report.update(bg_report)
    if not args.skip_fonts:
        report.update(build_fonts(gdir, used))
    manifest = common.load_manifest()
    originals = {e['path']: e for e in manifest['files']}
    files = []
    for t in tails:
        t['original_sha256'] = originals[t['path']]['sha256']
        files.append(t)
    for p in sorted(PAYLOAD.rglob('*')):
        if p.is_file() and not p.name.endswith(TAIL_SUFFIX):
            rel = p.relative_to(PAYLOAD).as_posix()
            orig = originals.get(rel)
            files.append({'path': rel, 'sha256': common.sha256_file(p), 'size': p.stat().st_size,
                          'operation': 'replace' if orig else 'add',
                          'original_sha256': orig['sha256'] if orig else None})
    files.sort(key=lambda e: e['path'])
    out = {'input_manifest': manifest['id'], 'locale': common.LOCALE, 'files': files}
    (common.BUILD_DIR / 'payload-manifest.json').write_text(json.dumps(out, indent=1) + '\n', encoding='utf-8')
    for k, v in report.items():
        print(f'{k}: {v}')
    print(f'PASS: {len(files)} payload files in {PAYLOAD.relative_to(common.ROOT)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
