#!/usr/bin/env python3
"""Install or uninstall the Chinese payload into a game directory.

install:   preflight (every target must be the clean original or already this payload),
           back up originals, write a journal, copy files atomically, verify hashes.
uninstall: restore backed-up originals for files that still hold this payload; files
           changed by someone else are reported and left alone.
status:    report the state of every payload file.

The payload is a directory containing payload-manifest.json next to the game-relative
files (build/ after tools/build.py, or an extracted release package).
"""

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

BACKUP_DIR = '_tle_zh_cn_backup'
JOURNAL = 'journal.json'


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


def release_font(path):
    """After the game has run, the Windows Font Cache service keeps its TTF files open, so they
    cannot be replaced or deleted. Stop that service (it starts again on demand) and report
    whether it was stopped. Needs an administrator terminal, which installing already does."""
    if os.name != 'nt' or path.suffix.lower() not in ('.ttf', '.otf'):
        return False
    import subprocess
    import time
    print(f'{path.name} is held by the Windows Font Cache service; stopping the service briefly')
    subprocess.run(['sc', 'stop', 'FontCache'], capture_output=True)
    for _ in range(40):
        out = subprocess.run(['sc', 'query', 'FontCache'], capture_output=True, text=True,
                             errors='replace').stdout
        if 'STOPPED' in out or ' 1 ' in out.split('STATE', 1)[-1][:20]:
            return True
        time.sleep(0.25)
    return True


def restart_font_cache():
    if os.name == 'nt':
        import subprocess
        subprocess.run(['sc', 'start', 'FontCache'], capture_output=True)


def copy_atomic(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + '.tle-zh-tmp')
    shutil.copyfile(src, tmp)
    try:
        os.replace(tmp, dst)
    except PermissionError:
        if not release_font(dst):
            tmp.unlink(missing_ok=True)
            raise
        try:
            os.replace(tmp, dst)
        except PermissionError:
            tmp.unlink(missing_ok=True)
            raise SystemExit(f'{dst} is still in use; close the game, or restart Windows and retry')
        finally:
            restart_font_cache()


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
        src = files_root / safe_rel(e['path'])
        if not src.is_file() or sha256_file(src) != e['sha256']:
            print(f'FAIL: payload file missing or corrupt: {e["path"]}; nothing was changed')
            return 1
    todo = [e for e in data['files'] if states[e['path']] != 'installed']
    if not todo:
        print('PASS: payload already installed; nothing to do')
        return 0
    # Back up originals first and record the plan before touching game files.
    backup.mkdir(exist_ok=True)
    journal_path = backup / JOURNAL
    journal = json.loads(journal_path.read_text(encoding='utf-8')) if journal_path.exists() else {'files': {}}
    for e in todo:
        if e['operation'] == 'replace':
            dst = backup / safe_rel(e['path'])
            if not dst.exists() or sha256_file(dst) != e['original_sha256']:
                copy_atomic(game / safe_rel(e['path']), dst)
            if sha256_file(dst) != e['original_sha256']:
                print(f'FAIL: backup verification failed for {e["path"]}; nothing was changed')
                return 1
        journal['files'][e['path']] = {'operation': e['operation'], 'original_sha256': e['original_sha256'],
                                       'payload_sha256': e['sha256']}
    journal['input_manifest'] = data['input_manifest']
    journal_path.write_text(json.dumps(journal, indent=1), encoding='utf-8')
    for e in todo:
        copy_atomic(files_root / safe_rel(e['path']), game / safe_rel(e['path']))
    failed = [e['path'] for e in data['files'] if classify(game, e) != 'installed']
    if failed:
        print('FAIL: verification failed for:', ', '.join(failed))
        print('Run uninstall to restore the backed-up originals.')
        return 1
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
        if info['operation'] == 'add':
            if target.exists():
                try:
                    target.unlink()
                except PermissionError:
                    if not release_font(target):
                        raise
                    try:
                        target.unlink()
                    finally:
                        restart_font_cache()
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
