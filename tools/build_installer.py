#!/usr/bin/env python3
"""Pack build/payload into a single-file installer for players: dist/<title>.exe.

usage: build_installer.py --version 0.1.0 [--game DIR]

Run build.py first. Needs the MSVC x86 build tools (found with vswhere) and the fonts from fetch_fonts.py.
The program is linked statically and uses only libraries that are part of Windows 7 and later.
Files made from game files are stored as differences to the originals where that is smaller.
"""

import argparse
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build  # noqa: E402
from tlecn import common, fonts_config  # noqa: E402

TITLE = '《最后的快车：黄金版》简体中文汉化补丁'  # window title, file name and file properties

SOURCE = common.ROOT / 'src/installer'
WORK = common.BUILD_DIR / 'installer'
VSWHERE = Path(os.environ.get('ProgramFiles(x86)', '')) / 'Microsoft Visual Studio/Installer/vswhere.exe'
STORED = ('.png', '.jpg', '.ttf')  # a new version of these shares nothing useful with the original
BLOCK = 16


def delta(old, new):
    """Records of (offset in old, bytes to copy, new bytes that follow), then the new bytes."""
    index = {}
    for i in range(0, len(old) - BLOCK + 1, BLOCK):
        index.setdefault(old[i:i + BLOCK], i)
    out, pos, done = bytearray(), 0, 0
    source = length = 0  # the copy that waits for the new bytes behind it
    end = len(new) - BLOCK
    while pos <= end:
        at = index.get(new[pos:pos + BLOCK])
        if at is None:
            pos += 1
            continue
        a, b = at, pos
        while b > done and a and old[a - 1] == new[b - 1]:
            a, b = a - 1, b - 1
        n = pos - b + BLOCK
        while a + n + 4096 <= len(old) and old[a + n:a + n + 4096] == new[b + n:b + n + 4096]:
            n += 4096
        while a + n < len(old) and b + n < len(new) and old[a + n] == new[b + n]:
            n += 1
        if n < 32:
            pos += 1
            continue
        out += struct.pack('<III', source, length, b - done) + new[done:b]
        source, length, done = a, n, b + n
        pos = done
    out += struct.pack('<III', source, length, len(new) - done) + new[done:]
    return bytes(out)


def undelta(old, data):
    out, i = bytearray(), 0
    while i < len(data):
        at, n, fresh = struct.unpack_from('<III', data, i)
        i += 12
        out += old[at:at + n] + data[i:i + fresh]
        i += fresh
    return bytes(out)


def pack(entries, read_new, read_old):
    """(rows for payload.txt, data). read_old gives the original file, or the original end of an archive."""
    rows, blob = [], bytearray()
    for e in entries:
        op, new = e['operation'], read_new(e)
        old = b'' if op == 'add' else read_old(e)
        data, kind = new, 'raw'
        if op != 'add' and not e['path'].endswith(STORED):
            d = delta(old, new)
            if undelta(old, d) != new:
                raise SystemExit(f'build_installer: wrong delta for {e["path"]}')
            if len(d) < len(new):
                data, kind = d, 'delta'
        rows.append([op, e['path'], e['sha256'], e['original_sha256'] or '', e['size'], e.get('keep', 0),
                     common.sha256_bytes(old) if op == 'tail' else '', kind, len(blob), len(data), common.sha256_bytes(new)])
        blob += data
    return rows, bytes(blob)


def write_package(folder, version, input_id, rows, blob):
    """payload.cab and payload.txt"""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'payload.bin').write_bytes(blob)
    (folder / 'payload.ddf').write_text('\n'.join((
        '.Set CabinetNameTemplate=payload.cab', '.Set DiskDirectoryTemplate=.', '.Set MaxDiskSize=0', '.Set Cabinet=on',
        '.Set Compress=on', '.Set CompressionType=LZX', '.Set CompressionMemory=21', '.Set InfFileName=nul',
        '.Set RptFileName=nul', 'payload.bin')) + '\n', encoding='ascii')
    subprocess.run(['makecab', '/F', 'payload.ddf'], cwd=folder, check=True, stdout=subprocess.DEVNULL)
    head = [version, input_id, common.sha256_file(folder / 'payload.cab')]
    text = ''.join('\t'.join(map(str, r)) + '\n' for r in [head] + rows)
    (folder / 'payload.txt').write_bytes(text.encode('utf-8'))


def compile_with_msvc(commands, folder=WORK):
    vs = subprocess.run([str(VSWHERE), '-latest', '-products', '*', '-requires', 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64',
                         '-property', 'installationPath'], capture_output=True, text=True, check=True).stdout.strip()
    script = folder / 'build.cmd'
    lines = ['@echo off', f'set "PATH={VSWHERE.parent};%PATH%"',
             f'call "{vs}\\VC\\Auxiliary\\Build\\vcvars32.bat" >nul || exit /b 1'] + [c + ' || exit /b 1' for c in commands]
    script.write_text('\n'.join(lines) + '\n', encoding='mbcs')
    r = subprocess.run(['cmd', '/d', '/c', str(script)], cwd=folder, capture_output=True, text=True, errors='replace')
    if r.returncode:
        raise SystemExit('build_installer: compilation failed\n' + r.stdout + r.stderr)


FLAGS = '/nologo /std:c++17 /W4 /WX /O2 /MT /EHsc /utf-8 /DUNICODE /D_UNICODE /D_WIN32_WINNT=0x0601'
LIBS = 'user32.lib gdi32.lib gdiplus.lib advapi32.lib ole32.lib shell32.lib setupapi.lib bcrypt.lib'


def compile_cli(folder):
    folder.mkdir(parents=True, exist_ok=True)
    root = common.ROOT
    compile_with_msvc([f'cl {FLAGS} "{root / "src/installer/core.cpp"}" "{root / "tests/installer_cli.cpp"}" /Fe:package_cli.exe /link /MANIFEST:EMBED {LIBS}'], folder)
    return folder / 'package_cli.exe'


def real_package(version, gdir):
    import json
    manifest = json.loads((common.BUILD_DIR / 'payload-manifest.json').read_text(encoding='utf-8'))

    def read_new(e):
        data = (build.PAYLOAD / (e['tail'] if e['operation'] == 'tail' else e['path'])).read_bytes()
        if common.sha256_bytes(data) != e.get('tail_sha256', e['sha256']):
            raise SystemExit(f'build_installer: {e["path"]} does not match payload-manifest.json; run build.py')
        return data

    def read_old(e):
        with open(gdir / e['path'], 'rb') as f:
            f.seek(e.get('keep', 0))
            return f.read()

    rows, blob = pack(manifest['files'], read_new, read_old)
    write_package(WORK, version, manifest['input_manifest'], rows, blob)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--version', required=True)
    ap.add_argument('--game')
    ap.add_argument('--keep-package', action='store_true', help='use payload.cab from the last run (work on the window)')
    a = ap.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    if not a.keep_package:
        gdir = common.BUILD_DIR / 'inputs'  # left there by build.py when the patch is installed
        if not gdir.is_dir() or common.verify_inputs(gdir):
            gdir = build.original_inputs(common.game_dir(a.game))
        if common.verify_inputs(gdir):
            raise SystemExit('build_installer: no original game files')
        real_package(a.version, gdir)
    import draw_installer
    for f in SOURCE.iterdir():
        shutil.copy2(f, WORK / f.name)
    draw_installer.draw_all(WORK, a.version)
    numbers = ','.join((a.version.split('.') + ['0'] * 4)[:4])
    (WORK / 'version.h').write_text(f'#define TITLE_TEXT "{TITLE}"\n#define VERSION_TEXT "{a.version}"\n#define VERSION_NUMBERS {numbers}\n',
                                    encoding='utf-8')
    chars = {c for p in ('main.cpp', 'core.cpp', 'installer.rc') for c in (SOURCE / p).read_text(encoding='utf-8') if ord(c) >= 32}
    chars |= set(TITLE) | set(fonts_config.BASE_CHARS)
    (WORK / 'ui.ttf').write_bytes(fonts_config.build_ttf(chars, fonts_config.SERIF, 600, 'TLE Installer'))
    compile_with_msvc(['rc /nologo installer.rc',
                       f'cl {FLAGS} core.cpp main.cpp installer.res /Fe:installer.exe /link /SUBSYSTEM:WINDOWS,6.01 /MANIFEST:NO {LIBS}'])
    target = common.ROOT / 'dist' / f'{TITLE}.exe'
    target.parent.mkdir(exist_ok=True)
    shutil.copy2(WORK / 'installer.exe', target)
    print(f'{target.name}, {target.stat().st_size} bytes, sha256 {common.sha256_file(target)}')


if __name__ == '__main__':
    main()
