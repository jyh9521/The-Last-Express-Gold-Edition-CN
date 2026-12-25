#!/usr/bin/env python3
"""Read the built payload back and compare it with the originals and the catalogs (G2).

- XML/HTML: putting the original leaf text back into the output must give the original
  file byte for byte (only leaf text changed); every leaf with a target holds it.
- SBE.zip: same entry names and order; non-English entries byte-identical; English
  subtitles keep cue count and timing; cue text equals the catalog target.
- BG.zip (patched in place from the old central directory on): the patched archive's
  bytes hash to the manifest value, only the ending pages and the pages listed in
  locales/zh-CN/bg-layout.json change, and each changed page keeps its 16-byte header and
  holds a JPEG of the original size.
- Fonts: every character of every built text exists in every built BMFont.
- No-edit round trip: rebuilding XML with an empty mapping is byte-identical, and
  SBE parse -> build -> parse gives identical cues.
"""

import argparse
import io
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tlecn import common, formats, resources as R, text as T  # noqa: E402
from tlecn.bmfont import parse_fnt, ZERO_WIDTH_BREAK  # noqa: E402
from tlecn import bgimages, exepatch, fonts_config, zippatch  # noqa: E402

PAYLOAD = common.BUILD_DIR / 'payload'


def check_xml(gdir, errors, texts):
    import build  # noqa: E402  (same directory)
    for name, (rel, kind, mirrors) in R.XML_RESOURCES.items():
        mapping = build.xml_mapping(name)
        for path in [rel] + mirrors:
            orig = (gdir / path).read_bytes().decode('utf-8')
            out = (PAYLOAD / path).read_bytes().decode('utf-8')
            same, _ = formats.xml_replace(orig, kind, {})
            if same != orig:
                errors.append(f'{path}: no-edit rebuild is not byte-identical')
            o_leaves = formats.xml_leaves(orig, kind)
            n_leaves = formats.xml_leaves(out, kind)
            if [l[0] for l in o_leaves] != [l[0] for l in n_leaves]:
                errors.append(f'{path}: leaf IDs differ after build')
                continue
            restored, _ = formats.xml_replace(out, kind, {l[0]: l[4] for l in o_leaves})
            if restored != orig:
                errors.append(f'{path}: bytes outside translated text changed')
            for key, _t, _a, _b, val in n_leaves:
                if key in mapping and val != T.insert_breaks(mapping[key]):
                    errors.append(f'{path}: {key} does not hold its target')
                texts.append(val)


def check_credits(gdir, errors, texts):
    for path in [R.CREDITS_FILE] + R.CREDITS_MIRRORS:
        orig = (gdir / path).read_bytes().decode('utf-8')
        out = (PAYLOAD / path).read_bytes().decode('utf-8')
        o = formats.credits_entries(orig)
        n = formats.credits_entries(out)
        if [x[0] for x in o] != [x[0] for x in n]:
            errors.append(f'{path}: paragraph count changed')
            continue
        pieces, pos = [], 0
        for (_k, _c, a, b, _v), (_k2, _c2, oa, ob, _v2) in zip(n, o):
            pieces += [out[pos:a], orig[oa:ob]]
            pos = b
        pieces.append(out[pos:])
        if ''.join(pieces) != orig:
            errors.append(f'{path}: bytes outside translated text changed')
        texts.extend(x[4] for x in n)


def check_sbe(gdir, errors, texts):
    tmap = common.targets('subtitles')
    with zipfile.ZipFile(gdir / R.SBE_ZIP) as zo, zipfile.ZipFile(PAYLOAD / R.SBE_ZIP) as zn:
        oi, ni = zo.infolist(), zn.infolist()
        orig_names = {i.filename for i in oi}
        added = [i for i in ni if i.filename not in orig_names]
        ni = [i for i in ni if i.filename in orig_names]
        if [i.filename for i in oi] != [i.filename for i in ni]:
            errors.append('SBE.zip: entry names or order changed')
            return
        merged = check_voice(zn, added, errors, texts)
        for a, b in zip(oi, ni):
            if (a.compress_type, a.date_time, a.external_attr) != (b.compress_type, b.date_time, b.external_attr):
                errors.append(f'SBE.zip: metadata changed for {a.filename}')
            da, db = zo.read(a), zn.read(b)
            is_en = a.filename.upper().startswith(R.SBE_LANG + '/') and a.filename.upper().endswith('.SBE')
            if not is_en:
                if da != db:
                    errors.append(f'SBE.zip: non-English entry changed: {a.filename}')
                continue
            co, _ = formats.sbe_parse(da)
            cn, used = formats.sbe_parse(db)
            stem = a.filename.split('/', 1)[1].rsplit('.', 1)[0].upper()
            if stem in merged:
                rows = merged.pop(stem)
                if [c[0] for c in cn] != [c[0] for c in sorted(co + rows, key=lambda c: (c[0], c[1]))]:
                    errors.append(f'SBE.zip: merged cues out of place in {a.filename}')
                    continue
                import build  # noqa: E402
                both = build.no_overlap(sorted([list(c) for c in co] + rows, key=lambda c: (c[0], c[1])), stem)
                if any(r not in cn for r in rows) or [c[:2] for c in cn] != [c[:2] for c in both]:
                    errors.append(f'SBE.zip: {a.filename} differs from voice cues/translations')
                texts.extend(r[2] + r[3] for r in rows)
                cn = [c for c in cn if c not in rows]
            if formats.sbe_parse(formats.sbe_build(co))[0] != co:
                errors.append(f'SBE.zip: no-edit round trip failed for {a.filename}')
            if len(co) != len(cn) or any(x[:2] != y[:2] for x, y in zip(co, cn)):
                errors.append(f'SBE.zip: cue count or timing changed in {a.filename}')
                continue
            if len(db) % formats.SBE_BLOCK:
                errors.append(f'SBE.zip: {a.filename} not padded to {formats.SBE_BLOCK}')
            base = a.filename.split('/', 1)[1].rsplit('.', 1)[0]
            for i, cue in enumerate(cn):
                tgt = tmap.get(f'sbe:{base}:{i + 1:02d}')
                if tgt is not None:
                    top, bottom = (tgt.split('\n') + [''])[:2]
                    if (cue[2], cue[3]) != build.cue_codes(f'sbe:{base}:{i + 1:02d}', top, bottom):
                        errors.append(f'SBE.zip: {base} cue {i + 1} text differs from target')
                texts.append(cue[2] + cue[3])
        if merged:
            errors.append(f'SBE.zip: voice cues to merge but no game SBE: {sorted(merged)}')


def check_voice(zn, added, errors, texts):
    import build  # noqa: E402
    cues_path = common.LOCALE_DIR / 'voice-cues.json'
    cues = json.loads(cues_path.read_text(encoding='utf-8'))['sounds'] if cues_path.exists() else {}
    tr = common.read_translations('voice')
    tmap = {e['id']: e['target'] for e in (tr['entries'] if tr else [])
            if e['disposition'] == 'translated' and e['target']}
    expected, merged = {}, {}
    for name, snd in cues.items():
        rows = []
        for i, (start, stop) in enumerate(snd['cues']):
            start, stop = build.sbe_ticks(snd['kind'], start, stop)
            t = tmap.get(f'voice:{name}:{i + 1:02d}')
            if t:
                top, bottom = (t.split('\n') + [''])[:2]
                rows.append([start, stop, *build.cue_codes(f'voice:{name}:{i + 1:02d}', top, bottom)])
        rows.sort(key=lambda r: (r[0], r[1]))    # as build.py: later cues sit at the end of the list
        if rows and snd.get('merge'):
            merged[name.upper()] = rows
        elif rows:
            expected[f'{R.SBE_LANG}/{name.upper()}.SBE'] = build.no_overlap(rows, name)
    if sorted(i.filename for i in added) != sorted(expected):
        errors.append(f'SBE.zip: added entries {len(added)} do not match voice cues {len(expected)}')
        return merged
    for info in added:
        data = zn.read(info)
        cues_got, _ = formats.sbe_parse(data)
        if cues_got != expected[info.filename]:
            errors.append(f'SBE.zip: {info.filename} differs from voice cues/translations')
        if len(data) % formats.SBE_BLOCK:
            errors.append(f'SBE.zip: {info.filename} not padded')
        texts.extend(c[2] + c[3] for c in cues_got)
    return merged


def check_fonts(errors, texts):
    needed = {c for c in ''.join(texts) if ord(c) >= 32 and not 0xE000 <= ord(c) < 0xE040} - {'\x00'}
    for fnt_rel in fonts_config.BMFONTS:
        font = parse_fnt((PAYLOAD / fnt_rel).read_text(encoding='utf-8'))
        have = {chr(i) for i in font['chars']}
        missing = needed - have
        if missing:
            errors.append(f'{fnt_rel}: missing {len(missing)} glyph(s): {"".join(sorted(missing))[:40]}')
        zw = font['chars'].get(ord(ZERO_WIDTH_BREAK))
        if not zw or zw['xadvance'] != 0 or zw['width'] != 0:
            errors.append(f'{fnt_rel}: U+200A must be a zero-width glyph')
        w, h = font['common']['scaleW'], font['common']['scaleH']
        if w > 4096 or h > 4096 or font['common']['pages'] != 1:
            errors.append(f'{fnt_rel}: atlas must be one page up to 4096x4096')


def check_exe(gdir, errors):
    import struct
    orig = (gdir / 'TheLastExpressSteam.exe').read_bytes()
    new = (PAYLOAD / 'TheLastExpressSteam.exe').read_bytes()
    pe = struct.unpack_from('<I', orig, 0x3C)[0]
    n_sec = struct.unpack_from('<H', orig, pe + 6)[0]
    new_header = pe + 24 + struct.unpack_from('<H', orig, pe + 20)[0] + 40 * n_sec
    if struct.unpack_from('<H', new, pe + 6)[0] != n_sec + 2 or len(new) <= len(orig):
        errors.append('exe: the sections with the subtitle code are missing')
        return
    name, vsize, rva, rsize, raw = struct.unpack_from('<8sIIII', new, new_header)
    name2, _vs2, _rva2, rsize2, raw2 = struct.unpack_from('<8sIIII', new, new_header + 40)
    if (name, name2) != exepatch.SECTION_NAMES or raw != len(orig) or raw2 != raw + rsize or raw2 + rsize2 != len(new):
        errors.append('exe: the new sections are not the appended data')
    im = exepatch._Image(orig)
    allowed = set(range(pe + 6, pe + 8)) | set(range(pe + 24 + 56, pe + 24 + 60)) | set(range(new_header, new_header + 80))
    for va, n in exepatch.patched_ranges():
        o = im.off(va)
        allowed.update(range(o, o + n))
    allowed.update(range(im.dllchar, im.dllchar + 2))
    stray = [i for i in range(len(orig)) if orig[i] != new[i] and i not in allowed]
    if stray:
        errors.append(f'exe: {len(stray)} byte(s) changed outside the patch ranges, first at {stray[0]:#x}')
    nim = exepatch._Image(new)
    if nim.get(exepatch.SUB_START, len(exepatch.SUBTITLE_CODE)) != exepatch.SUBTITLE_CODE:
        errors.append('exe: subtitle code not in place')
    lo, hi = exepatch.IMAGE_BASE + rva, exepatch.IMAGE_BASE + rva + vsize
    tick = exepatch.HOOK_TICK_AT + 5 + struct.unpack('<i', nim.get(exepatch.HOOK_TICK_AT + 1, 4))[0]
    draw = exepatch.HOOK_DRAW_AT + 7 + struct.unpack('<i', nim.get(exepatch.HOOK_DRAW_AT + 3, 4))[0]
    reset = exepatch.HOOK_RESET_AT + 5 + struct.unpack('<i', nim.get(exepatch.HOOK_RESET_AT + 1, 4))[0]
    if nim.get(exepatch.HOOK_TICK_AT, 1) != b'\xe9' or not all(lo <= t < hi for t in (tick, draw, reset)):
        errors.append('exe: the subtitle hooks do not lead into the new section')
    if nim.get(exepatch.PATH_ALLOC_AT, 7) != exepatch.PATH_ALLOC_NEW:
        errors.append('exe: save-path allocation fix not in place')
    if struct.unpack_from('<H', new, im.dllchar)[0] & 0x40:
        errors.append('exe: DYNAMIC_BASE still set')
    for _orig, sites in exepatch.FONT_REDIRECTS.values():
        for site in sites:
            path = nim.cstr(struct.unpack('<I', nim.get(site, 4))[0]).decode()
            if not (PAYLOAD / path).is_file():
                errors.append(f'exe: font {path} at {site:#x} is not in the payload')
    tmap = common.targets('ui')
    for n, (_orig, site) in exepatch.SLOT_SITES.items():
        got = nim.cstr(struct.unpack('<I', nim.get(site, 4))[0]).decode('utf-8')
        if got != tmap[f'ui:play-new_slot{n}']:
            errors.append(f'exe: slot {n} text differs from the string table')


def check_ttfs(errors, texts):
    from fontTools.ttLib import TTFont
    needed = {ord(c) for c in ''.join(texts) if ord(c) >= 32 and not 0xE000 <= ord(c) < 0xE040}   # colour codes
    for rel in fonts_config.TTFS:
        font = TTFont(str(PAYLOAD / rel))
        cmap = font.getBestCmap()
        missing = needed - set(cmap)
        if missing:
            errors.append(f'{rel}: missing {len(missing)} character(s)')
        upem = font['head'].unitsPerEm
        for cp, em in fonts_config.BLANK_CHARS.items():
            if cp not in cmap or font['hmtx'][cmap[cp]][0] != round(em * upem):
                errors.append(f'{rel}: U+{cp:04X} must be a blank glyph {em} em wide')
        if font['name'].getDebugName(1) != rel.rsplit('/', 1)[1][:-4]:
            errors.append(f'{rel}: family name must equal the file stem')


def check_bg(gdir, errors):
    pm = json.loads((common.BUILD_DIR / 'payload-manifest.json').read_text(encoding='utf-8'))
    tails = [e for e in pm['files'] if e['operation'] == 'tail']
    for e in tails:
        tail = (PAYLOAD / e['tail']).read_bytes()
        if common.sha256_bytes(tail) != e['tail_sha256']:
            errors.append(f'{e["tail"]}: hash differs from the payload manifest')
            continue
        orig = gdir / e['path']
        view = zippatch.Joined(orig, e['keep'], tail)
        import hashlib
        h = hashlib.sha256()
        view.seek(0)
        for block in iter(lambda: view.read(1 << 22), b''):
            h.update(block)
        if h.hexdigest() != e['sha256'] or view.size != e['size']:
            errors.append(f'{e["path"]}: patched archive hash differs from the payload manifest')
        view.seek(0)
        with zipfile.ZipFile(orig) as zo, zipfile.ZipFile(view) as zn:
            oi = {i.filename: i for i in zo.infolist()}
            ni = {i.filename: i for i in zn.infolist()}
            if list(oi) != list(ni):
                errors.append(f'{e["path"]}: entry names or order changed')
                continue
            changed = [n for n in ni if (ni[n].CRC, ni[n].header_offset) != (oi[n].CRC, oi[n].header_offset)]
            expect = bgimages.changed_entries()
            if not set(changed) <= expect:
                errors.append(f'{e["path"]}: unexpected entries changed: {sorted(set(changed) - expect)[:5]}')
            from PIL import Image
            for n in changed:
                new, old = zn.read(n), zo.read(n)
                im = Image.open(io.BytesIO(new[16:]))
                if new[:16] != old[:16] or im.size != Image.open(io.BytesIO(old[16:])).size or im.format != 'JPEG':
                    errors.append(f'{e["path"]}: {n} header or image size wrong')
        view.close()
    return len(tails)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--game')
    a = ap.parse_args(argv)
    import build  # noqa: E402  (same directory)
    gdir = build.original_inputs(common.game_dir(a.game))
    problems = common.verify_inputs(gdir)
    if problems:
        print('\n'.join(problems))
        return 1
    errors, texts = [], []
    check_xml(gdir, errors, texts)
    check_credits(gdir, errors, texts)
    check_sbe(gdir, errors, texts)
    check_fonts(errors, texts)
    check_ttfs(errors, texts)
    check_exe(gdir, errors)
    check_bg(gdir, errors)
    for e in errors[:50]:
        print('ERROR', e)
    print('PASS: payload read-back matches originals and catalogs' if not errors
          else f'FAIL: {len(errors)} problem(s)')
    return 0 if not errors else 1


if __name__ == '__main__':
    raise SystemExit(main())
