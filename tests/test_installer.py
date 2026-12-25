#!/usr/bin/env python3
"""Test the file operations of the installer.

usage: test_installer.py                     a small invented game: conflicts, updates, interruptions
       test_installer.py --real GAME_COPY    the real package on a disposable copy of the game

The second form needs build/installer/payload.cab from build_installer.py, changes the given folder and
expects original files there.
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))

import build_installer as B  # noqa: E402

BACKUP = '_tle_zh_cn_backup'
READY, INSTALLED, PARTIAL, OTHER, UNSUPPORTED = 11, 12, 13, 14, 15
sha = lambda b: hashlib.sha256(b).hexdigest()  # noqa: E731
noise = lambda seed, n: b''.join(hashlib.sha256(f'{seed}{i}'.encode()).digest() for i in range(n // 32))  # noqa: E731

KEEP = 9600
BG_OLD = noise('bg', KEEP) + noise('tail', 3200)
bio = lambda name: f'<bios>\r\n<bio><num>1</num><name>{name}</name><body>{name} text</body></bio>\r\n</bios>'.encode()  # noqa: E731
ORIGINAL = {
    'TheLastExpressSteam.exe': noise('exe', 6400),
    'res/Ringbearer.ttf': noise('font', 3200),
    'res/xml/bio_en.xml': bio('Cath'),
    'roms/BG.zip': BG_OLD,
    'other.txt': b'not ours',
}


def version(n):
    """Files of an invented translation; version 1 has one file more than version 2."""
    exe = bytearray(ORIGINAL['TheLastExpressSteam.exe'])
    exe[1000:1010] = b'version %02d' % n
    new = {
        'TheLastExpressSteam.exe': bytes(exe),
        'res/Ringbearer.ttf': noise(f'zh font {n}', 4800),
        'res/TLEsans.ttf': noise(f'added {n}', 1600),
        'res/xml/bio_en.xml': bio(f'凯斯{n}'),
        'roms/BG.zip': BG_OLD[:KEEP] + noise(f'zh tail {n}', 3200) + BG_OLD[KEEP + 640:],
    }
    if n == 1:
        new['res/old.xml'] = b'only in version 1'
    return new


def package(folder, n):
    new, entries = version(n), []
    for path, data in sorted(new.items()):
        old = ORIGINAL.get(path)
        e = {'path': path, 'sha256': sha(data), 'size': len(data), 'original_sha256': sha(old) if old else None,
             'operation': 'tail' if path.endswith('.zip') else 'replace' if old else 'add'}
        if e['operation'] == 'tail':
            e['keep'] = KEEP
        entries.append(e)
    rows, blob = B.pack(entries, lambda e: new[e['path']][e.get('keep', 0):], lambda e: ORIGINAL[e['path']][e.get('keep', 0):])
    B.write_package(folder, f'0.{n}', 'test', rows, blob)
    return folder


def files(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob('*') if p.is_file()}


class Game:
    def __init__(self, cli, base):
        self.cli, self.game, self.user = cli, base / '游戏 copy', base / 'user'
        for path, data in ORIGINAL.items():
            (self.game / path).parent.mkdir(parents=True, exist_ok=True)
            (self.game / path).write_bytes(data)
        self.saved = self.user / 'TheLastExpressSteam/bio_en.xml'
        self.saved.parent.mkdir(parents=True)
        self.saved.write_bytes(bio('Cath').replace(b'<body>', b'<unlocked>1</unlocked><body>'))

    def run(self, action, pkg, stop=0):
        r = subprocess.run([str(self.cli), action, str(self.game), str(pkg / 'payload.cab'), str(pkg / 'payload.txt'), str(self.user), str(stop)],
                           capture_output=True)
        return r.returncode, r.stdout.decode('utf-8').strip()

    def expect(self, action, pkg, code):
        got = self.run(action, pkg)
        assert got[0] == code, f'{action}: expected {code}, got {got}'

    def is_original(self):
        assert files(self.game) == ORIGINAL, sorted(files(self.game))
        assert b'Cath' in self.saved.read_bytes() and b'<unlocked>1' in self.saved.read_bytes()

    def is_version(self, n):
        now = {k: v for k, v in files(self.game).items() if not k.startswith(BACKUP)}
        assert now == {**ORIGINAL, **version(n)}, sorted(now)
        assert f'凯斯{n}'.encode() in self.saved.read_bytes() and b'<unlocked>1' in self.saved.read_bytes()


def test_cycle(g, p1, p2):
    g.expect('inspect', p1, READY)
    g.expect('uninstall', p1, 1)
    g.expect('install', p1, 0)
    g.is_version(1)
    g.expect('inspect', p1, INSTALLED)
    before = {p: p.stat().st_mtime_ns for p in g.game.rglob('*')}
    g.expect('install', p1, 0)
    assert before == {p: p.stat().st_mtime_ns for p in g.game.rglob('*')}, 'second installation wrote something'
    g.expect('inspect', p2, OTHER)
    g.expect('install', p2, 0)
    g.is_version(2)
    g.expect('uninstall', p2, 0)
    g.is_original()


def test_steam_check(g, p1, p2):
    g.expect('install', p1, 0)
    (g.game / 'TheLastExpressSteam.exe').write_bytes(ORIGINAL['TheLastExpressSteam.exe'])
    (g.game / 'roms/BG.zip').write_bytes(BG_OLD)
    g.expect('inspect', p1, PARTIAL)
    g.expect('install', p1, 0)
    g.is_version(1)
    (g.game / 'res/Ringbearer.ttf').unlink()
    g.expect('install', p1, 0)
    g.is_version(1)
    g.expect('uninstall', p1, 0)
    g.is_original()


def test_conflicts(g, p1, p2):
    for path in ('TheLastExpressSteam.exe', 'roms/BG.zip', 'res/TLEsans.ttf'):
        (g.game / path).write_bytes(b'something else')
        before = files(g.game)
        g.expect('inspect', p1, UNSUPPORTED)
        g.expect('install', p1, 1)
        assert files(g.game) == before
        (g.game / path).write_bytes(ORIGINAL[path]) if path in ORIGINAL else (g.game / path).unlink()
    g.expect('install', p1, 0)
    (g.game / 'res/xml/bio_en.xml').write_bytes(b'changed by the player')
    g.expect('uninstall', p1, 1)
    now = files(g.game)
    assert now['res/xml/bio_en.xml'] == b'changed by the player' and f'{BACKUP}/journal.json' in now
    assert now['roms/BG.zip'] == BG_OLD


def test_bad_backup(g, p1, p2):
    g.expect('install', p1, 0)
    (g.game / BACKUP / 'res/Ringbearer.ttf').write_bytes(b'broken')
    before = files(g.game)
    g.expect('install', p2, 1)
    assert files(g.game) == before
    g.expect('uninstall', p1, 1)
    assert files(g.game)['res/Ringbearer.ttf'] == version(1)['res/Ringbearer.ttf']


def test_evil_journal(g, p1, p2):
    outside = g.game.parent / 'outside.txt'
    outside.write_bytes(b'keep')
    (g.game / BACKUP).mkdir()
    entry = {'operation': 'add', 'original_sha256': None, 'payload_sha256': sha(b'keep')}
    (g.game / BACKUP / 'journal.json').write_text(json.dumps({'files': {'../outside.txt': entry}}))
    g.expect('uninstall', p1, 1)
    g.expect('install', p1, 1)
    assert outside.read_bytes() == b'keep'


def test_damaged_package(g, p1, p2):
    bad = g.game.parent / 'bad'
    shutil.copytree(p1, bad)
    data = bytearray((bad / 'payload.cab').read_bytes())
    data[len(data) // 2] ^= 1
    (bad / 'payload.cab').write_bytes(data)
    g.expect('install', bad, 1)
    g.is_original()


def test_old_script(g, p1, p2):
    """The journal must stay readable for tools/install.py and the other way round."""
    import install
    g.expect('install', p1, 0)
    install.user_dir = lambda: g.user / 'TheLastExpressSteam'
    assert install.uninstall(g.game, None) == 0
    g.is_original()


def interrupted(cli, base, p1, p2, plan, stop):
    """plan: actions; the last one is cut off at the given step. Both ways out must work from there."""
    for number, (action, pkg, check) in enumerate((('install', p2, lambda g: g.is_version(2)), ('uninstall', p2, lambda g: g.is_original()))):
        g = Game(cli, base / str(number))
        for a, p in plan[:-1]:
            g.expect(a, p, 0)
        a, p = plan[-1]
        code, text = g.run(a, p, stop)
        if code != 99:
            assert code == 0, text
            return False
        code, text = g.run(action, pkg)
        if code and action == 'uninstall':
            assert '没有找到备份' in text, f'step {stop}: {text}'  # nothing was changed yet, or all is back already
        else:
            assert code == 0, f'step {stop} then {action}: {text}'
        if action == 'uninstall':
            now = {k: v for k, v in files(g.game).items() if not k.startswith(BACKUP) and '.tle-zh-tmp' not in k}
            assert now == ORIGINAL, f'step {stop}: {sorted(now)}'
        else:
            now = {k: v for k, v in files(g.game).items() if not k.startswith(BACKUP)}
            assert now == {**ORIGINAL, **version(2)}, f'step {stop}: {sorted(now)}'
    return True


def small():
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder)
        cli = B.compile_cli(base / 'cli')
        p1, p2 = package(base / 'p1', 1), package(base / 'p2', 2)
        for name, test in list(globals().items()):
            if name.startswith('test_'):
                test(Game(cli, base / name), p1, p2)
                print('ok', name)
        plans = {'install': [('install', p2)], 'update': [('install', p1), ('install', p2)],
                 'uninstall': [('install', p2), ('uninstall', p2)]}
        for name, plan in plans.items():
            with ThreadPoolExecutor(8) as pool:
                hit = list(pool.map(lambda n: interrupted(cli, base / f'{name}{n}', p1, p2, plan, n), range(1, 61)))
            assert any(hit) and not hit[-1], 'the steps were not all covered'
            print(f'ok interrupted {name}: {sum(hit)} places')


def real(game):
    work = ROOT / 'build/installer'
    with tempfile.TemporaryDirectory() as folder:
        cli = B.compile_cli(Path(folder))
        user = Path(folder) / 'user'

        def run(action, code):
            r = subprocess.run([str(cli), action, str(game), str(work / 'payload.cab'), str(work / 'payload.txt'), str(user)], capture_output=True)
            assert r.returncode == code, (action, r.returncode, r.stdout.decode('utf-8'))
            print('ok', action, r.stdout.decode('utf-8').strip())

        digest = lambda: {p.relative_to(game).as_posix(): B.common.sha256_file(p) for p in game.rglob('*') if p.is_file()}  # noqa: E731
        before = digest()
        run('inspect', READY)
        run('install', 0)
        run('inspect', INSTALLED)
        now = digest()
        for e in json.loads((ROOT / 'build/payload-manifest.json').read_text(encoding='utf-8'))['files']:
            assert now[e['path']] == e['sha256'], e['path']
        run('install', 0)
        run('uninstall', 0)
        assert digest() == before
        print('ok all files are back')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--real', type=Path)
    a = ap.parse_args()
    real(a.real) if a.real else small()
    print('PASS')
