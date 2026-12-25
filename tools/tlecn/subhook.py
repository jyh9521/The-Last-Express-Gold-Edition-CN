"""The subtitle display code (src/subtitles/subtitles.cpp) as an extra section of the game
executable.

The source is compiled with the MSVC x86 tools into an image without a C runtime, linked at
a fixed base so that its sections (code, then data) start exactly where the new sections of
the game executable will be. Their bytes are then copied over as they are: the code reaches
the game through absolute addresses, and the executable has no address randomisation
(exepatch clears the flag).
"""

import struct
import subprocess

from . import common

SOURCE = common.ROOT / 'src' / 'subtitles' / 'subtitles.cpp'
WORK = common.BUILD_DIR / 'subtitles'
SECTION_VA = 0x771000            # first free page after the game's last section
LINK_BASE = SECTION_VA - 0x1000
VSWHERE = common.Path(r'C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe')
CL_FLAGS = '/nologo /c /std:c++17 /W4 /WX /O1 /Oi- /GS- /GR- /EHs-c- /Zl /arch:SSE2 /utf-8'
LINK_FLAGS = ('/nologo /DLL /NOENTRY /NODEFAULTLIB /FIXED /DYNAMICBASE:NO /NXCOMPAT:NO /SAFESEH:NO '
              f'/BASE:{LINK_BASE:#x} /ALIGN:4096 /FILEALIGN:512 /MERGE:.rdata=.text '
              '/Brepro /MAP:subtitles.map')


def _sections(image):
    pe = struct.unpack_from('<I', image, 0x3C)[0]
    count = struct.unpack_from('<H', image, pe + 6)[0]
    first = pe + 24 + struct.unpack_from('<H', image, pe + 20)[0]
    for i in range(count):
        o = first + 40 * i
        name = image[o:o + 8].rstrip(b'\0').decode()
        vsize, va, rsize, raw = struct.unpack_from('<IIII', image, o + 8)
        yield name, va, vsize, raw, rsize


def _exports(image, base):
    pe = struct.unpack_from('<I', image, 0x3C)[0]
    rva, _size = struct.unpack_from('<II', image, pe + 24 + 96)
    secs = list(_sections(image))

    def off(r):
        for _n, va, vsize, raw, rsize in secs:
            if va <= r < va + max(vsize, rsize):
                return r - va + raw
        raise ValueError('export data outside the sections')

    d = off(rva)
    n_names = struct.unpack_from('<I', image, d + 24)[0]
    funcs, names, ords = struct.unpack_from('<III', image, d + 28)
    out = {}
    for i in range(n_names):
        name_rva = struct.unpack_from('<I', image, off(names) + 4 * i)[0]
        o = off(name_rva)
        name = image[o:image.index(b'\0', o)].decode()
        index = struct.unpack_from('<H', image, off(ords) + 2 * i)[0]
        out[name] = base + struct.unpack_from('<I', image, off(funcs) + 4 * index)[0]
    return out


def compile_blob():
    """Compile the source. Returns ([(name, address, virtual size, bytes, writable)], {symbol: address})."""
    WORK.mkdir(parents=True, exist_ok=True)
    vs = subprocess.run([str(VSWHERE), '-latest', '-products', '*', '-requires',
                         'Microsoft.VisualStudio.Component.VC.Tools.x86.x64', '-property', 'installationPath'],
                        capture_output=True, text=True, check=True).stdout.strip()
    script = WORK / 'build.cmd'
    script.write_text('\n'.join([
        '@echo off', f'set "PATH={VSWHERE.parent};%PATH%"', f'call "{vs}\\VC\\Auxiliary\\Build\\vcvars32.bat" >nul || exit /b 1',
        f'cl {CL_FLAGS} "{SOURCE}" /Fosubtitles.obj || exit /b 1',
        f'link {LINK_FLAGS} subtitles.obj /OUT:subtitles.dll || exit /b 1']) + '\n', encoding='mbcs')
    r = subprocess.run(['cmd', '/d', '/c', str(script)], cwd=WORK, capture_output=True, text=True, errors='replace')
    if r.returncode:
        raise SystemExit('subtitle code: compilation failed\n' + r.stdout + r.stderr)
    image = (WORK / 'subtitles.dll').read_bytes()
    secs = [x for x in _sections(image) if x[0] != '.reloc']
    if [x[0] for x in secs] != ['.text', '.data'] or secs[0][1] != 0x1000:
        raise ValueError(f'subtitle code: expected .text at 0x1000 and .data, got {secs}')
    pe = struct.unpack_from('<I', image, 0x3C)[0]
    if struct.unpack_from('<I', image, pe + 24 + 96 + 8)[0]:
        raise ValueError('subtitle code: the image has imports')
    out = [(name, LINK_BASE + va, vsize, image[raw:raw + min(rsize, vsize)], name == '.data')
           for name, va, vsize, raw, rsize in secs]
    return out, _exports(image, LINK_BASE)


def set_palette(sections, symbols, colors):
    """colors: list of (r, g, b); entry 0 is the default colour."""
    if len(colors) > 64:
        raise ValueError('more than 64 subtitle colours')
    out = []
    for name, va, vsize, raw, writable in sections:
        if va <= symbols['tle_palette'] < va + len(raw):
            raw = bytearray(raw)
            for i, (r, g, b) in enumerate(colors):
                struct.pack_into('<I', raw, symbols['tle_palette'] - va + 4 * i, r | g << 8 | b << 16)
            raw = bytes(raw)
        out.append((name, va, vsize, raw, writable))
    return out
