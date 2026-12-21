#!/usr/bin/env python3
"""Install or uninstall the Chinese payload into a game directory.

install:   preflight (every target must be the clean original or already this payload),
           back up originals, write a journal, copy files atomically, verify hashes.
uninstall: restore backed-up originals for files that still hold this payload; files
           changed by someone else are reported and left alone.
status:    report the state of every payload file.

The game copies res/xml/bio_en.xml to %LOCALAPPDATA%/TheLastExpressSteam on first run to
store which biographies are unlocked, and reads names from that copy afterwards. After
install and uninstall the names and texts in that copy are replaced with the ones now in
the game directory; the unlocked flags are kept.

The payload is a directory containing payload-manifest.json next to the game-relative
files (build/ after tools/build.py, or an extracted release package).
"""

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path

BACKUP_DIR = '_tle_zh_cn_backup'
JOURNAL = 'journal.json'
TAIL_ORIG = '.tle-orig-tail'


def sha256_file(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def safe_rel(rel):
    p = Path(rel)
    if p.is_absolute() or p.drive or '..' in p.parts or not rel:
        raise SystemExit(f'unsafe path in manifest: {rel!r}')
    return p


def load(payload_root):
    mf = Path(payload_root) / 'payload-manifest.json'
    if not mf.is_file():
        raise SystemExit(f'payload manifest not found: {mf}')
    data = json.loads(mf.read_text(encoding='utf-8'))
    files_root = Path(payload_root) / 'payload'
    if not files_root.is_dir():
        files_root = Path(payload_root)
    seen = set()
    for e in data['files']:
        key = safe_rel(e['path']).as_posix().lower()
        if key in seen:
            raise SystemExit(f'duplicate path (case-insensitive) in manifest: {e["path"]}')
        seen.add(key)
    return data, files_root


def classify(game, entry):
    target = game / safe_rel(entry['path'])
    if not target.exists():
        return 'absent'
    h = sha256_file(target)
    if h == entry['sha256']:
        return 'installed'
    if entry['original_sha256'] and h == entry['original_sha256']:
        return 'original'
    return 'unknown'


def move_aside(path):
    """Windows keeps a TTF open after the game has loaded it with AddFontResource, until the user
    signs out. Such a file cannot be overwritten or deleted, but it can be renamed. Rename it out
    of the way and delete it now if possible, otherwise when Windows restarts."""
    for n in range(1, 1000):
        aside = path.with_name(f'{path.name}.tle-old-{n}')
        if not aside.exists():
            break
    os.rename(path, aside)
    try:
        aside.unlink()
    except PermissionError:
        if os.name == 'nt':
            import ctypes
            ctypes.windll.kernel32.MoveFileExW(str(aside), None, 4)  # MOVEFILE_DELAY_UNTIL_REBOOT
        print(f'{path.name} is held by Windows; the old copy is {aside.name} and is removed at restart')


def copy_atomic(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + '.tle-zh-tmp')
    shutil.copyfile(src, tmp)
    try:
        os.replace(tmp, dst)
    except PermissionError:
        try:
            move_aside(dst)
            os.replace(tmp, dst)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise SystemExit(f'{dst} is in use; close the game and retry')


BIO_REL = 'res/xml/bio_en.xml'
BIO_FIELDS = ('name', 'body')


def user_dir():
    base = os.environ.get('LOCALAPPDATA')
    return Path(base) / 'TheLastExpressSteam' if base else None


def bio_blocks(text):
    return {m.group(2): m for m in re.finditer(r'<bio>(.*?<num>\s*(\d+)\s*</num>.*?)</bio>', text, re.S)}


def sync_user_bio(game):
    """Copy bio names and texts from the game directory into the user's saved copy."""
    d = user_dir()
    user = d / 'bio_en.xml' if d else None
    if not user or not user.is_file():
        return
    src = bio_blocks((game / BIO_REL).read_text(encoding='utf-8'))
    text = user.read_text(encoding='utf-8')

    def fix(m):
        block = m.group(0)
        s = src.get(m.group(2))
        if not s:
            return block
        for f in BIO_FIELDS:
            v = re.search(rf'<{f}>(.*?)</{f}>', s.group(0), re.S)
            if v:
                block = re.sub(rf'<{f}>.*?</{f}>', lambda _: f'<{f}>{v.group(1)}</{f}>', block, count=1, flags=re.S)
        return block

    new = re.sub(r'<bio>(.*?<num>\s*(\d+)\s*</num>.*?)</bio>', fix, text, flags=re.S)
    if new != text:
        tmp = user.with_name(user.name + '.tmp')
        tmp.write_text(new, encoding='utf-8')
        os.replace(tmp, user)
        print(f'updated biography names in {user}')


def write_tail(path, keep, tail):
    """Patch a large archive in place: everything before `keep` stays, the rest becomes `tail`."""
    with open(path, 'r+b') as f:
        f.seek(keep)
        f.write(tail)
        f.truncate()
        f.flush()
        os.fsync(f.fileno())


def payload_src(files_root, e):
    return files_root / safe_rel(e['tail'] if e['operation'] == 'tail' else e['path'])


def install(game, payload_root):
    data, files_root = load(payload_root)
    backup = game / BACKUP_DIR
    states = {e['path']: classify(game, e) for e in data['files']}
    ops = {e['path']: e['operation'] for e in data['files']}
    bad = [p for p, s in states.items() if s == 'unknown' or (s == 'absent' and ops[p] == 'replace')]
    if bad:
        for p in bad:
            print(f'CONFLICT {p}: {states[p]} (neither the supported original nor this payload)')
        print('FAIL: nothing was changed')
        return 1
    for e in data['files']:
        src = payload_src(files_root, e)
        if not src.is_file() or sha256_file(src) != e.get('tail_sha256', e['sha256']):
            print(f'FAIL: payload file missing or corrupt: {e["path"]}; nothing was changed')
            return 1
    todo = [e for e in data['files'] if states[e['path']] != 'installed']
    if not todo:
        sync_user_bio(game)
        print('PASS: payload already installed; nothing to do')
        return 0
    # Back up originals first and record the plan before touching game files.
    backup.mkdir(exist_ok=True)
    journal_path = backup / JOURNAL
    journal = json.loads(journal_path.read_text(encoding='utf-8')) if journal_path.exists() else {'files': {}}
    for e in todo:
        if e['operation'] == 'tail':
            dst = backup / safe_rel(e['path'] + TAIL_ORIG)
            dst.parent.mkdir(parents=True, exist_ok=True)
            with open(game / safe_rel(e['path']), 'rb') as f:
                f.seek(e['keep'])
                dst.write_bytes(f.read())
        elif e['operation'] == 'replace':
            dst = backup / safe_rel(e['path'])
            if not dst.exists() or sha256_file(dst) != e['original_sha256']:
                copy_atomic(game / safe_rel(e['path']), dst)
            if sha256_file(dst) != e['original_sha256']:
                print(f'FAIL: backup verification failed for {e["path"]}; nothing was changed')
                return 1
        journal['files'][e['path']] = {'operation': e['operation'], 'original_sha256': e['original_sha256'],
                                       'payload_sha256': e['sha256']}
        if e['operation'] == 'tail':
            journal['files'][e['path']]['keep'] = e['keep']
    journal['input_manifest'] = data['input_manifest']
    journal_path.write_text(json.dumps(journal, indent=1), encoding='utf-8')
    for e in todo:
        if e['operation'] == 'tail':
            write_tail(game / safe_rel(e['path']), e['keep'], payload_src(files_root, e).read_bytes())
        else:
            copy_atomic(files_root / safe_rel(e['path']), game / safe_rel(e['path']))
    failed = [e['path'] for e in data['files'] if classify(game, e) != 'installed']
    if failed:
        print('FAIL: verification failed for:', ', '.join(failed))
        print('Run uninstall to restore the backed-up originals.')
        return 1
    sync_user_bio(game)
    print(f'PASS: installed {len(todo)} file(s); originals backed up in {backup}')
    return 0


def uninstall(game, payload_root):
    backup = game / BACKUP_DIR
    journal_path = backup / JOURNAL
    if not journal_path.exists():
        print('nothing to uninstall: no backup journal found')
        return 0
    journal = json.loads(journal_path.read_text(encoding='utf-8'))
    conflicts, restored = [], 0
    for rel, info in sorted(journal['files'].items()):
        target = game / safe_rel(rel)
        current = sha256_file(target) if target.exists() else None
        if current == info['original_sha256']:
            continue
        if current not in (info['payload_sha256'], None):
            conflicts.append(rel)
            continue
        if info['operation'] == 'tail':
            src = backup / safe_rel(rel + TAIL_ORIG)
            if current is None or not src.exists():
                conflicts.append(rel + ' (backup missing)')
                continue
            write_tail(target, info['keep'], src.read_bytes())
            if sha256_file(target) != info['original_sha256']:
                conflicts.append(rel + ' (restore did not match the original)')
                continue
            restored += 1
            continue
        if info['operation'] == 'add':
            if target.exists():
                try:
                    target.unlink()
                except PermissionError:
                    move_aside(target)
            restored += 1
            continue
        src = backup / safe_rel(rel)
        if not src.exists() or sha256_file(src) != info['original_sha256']:
            conflicts.append(rel + ' (backup missing or corrupt)')
            continue
        copy_atomic(src, target)
        restored += 1
    for c in conflicts:
        print(f'CONFLICT {c}: changed after installation; left untouched')
    if conflicts:
        print(f'PARTIAL: restored {restored} file(s); backup kept in {backup}')
        return 1
    shutil.rmtree(backup)
    sync_user_bio(game)
    print(f'PASS: restored {restored} file(s); backup removed')
    return 0


def status(game, payload_root):
    data, _ = load(payload_root)
    counts = {}
    for e in data['files']:
        s = classify(game, e)
        counts[s] = counts.get(s, 0) + 1
        if s == 'unknown':
            print(f'unknown: {e["path"]}')
    print(', '.join(f'{k}: {v}' for k, v in sorted(counts.items())))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action', choices=['install', 'uninstall', 'status'])
    ap.add_argument('--game', required=True, help='game installation directory')
    ap.add_argument('--payload', default=str(Path(__file__).resolve().parents[1] / 'build'),
                    help='directory holding payload-manifest.json (default: build/)')
    a = ap.parse_args(argv)
    game = Path(a.game)
    if not (game / 'TheLastExpressSteam.exe').is_file():
        print(f'FAIL: {game} does not look like a The Last Express Gold Edition directory')
        return 1
    return {'install': install, 'uninstall': uninstall, 'status': status}[a.action](game, a.payload)


if __name__ == '__main__':
    sys.exit(main())
