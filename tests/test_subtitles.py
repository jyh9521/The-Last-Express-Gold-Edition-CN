"""Run the subtitle display code (src/subtitles/subtitles.cpp) in an emulator.

Needs the MSVC x86 tools and the unicorn package; no game files. With --payload it shows
every cue of the built subtitle archive (build/payload) and compares the rows with the file. The game's side is faked:
a list of subtitle objects with their sounds, the two routines that read a cue file, and the
cocos2d calls, which are recorded.
"""

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UC_HOOK_CODE  # noqa: E402
from unicorn.x86_const import (UC_X86_REG_EAX, UC_X86_REG_ECX, UC_X86_REG_EDX, UC_X86_REG_ESP,  # noqa: E402
                               UC_X86_REG_EIP)
from tlecn import formats, subhook  # noqa: E402

GAME = 0x400000          # the game's image, only the addresses the code touches
HEAP = 0x10000000        # fake objects
STACK = 0x20000000
STUBS = 0x30000000       # one address per faked routine
RET = 0x30001000
IMPORTS = {0x54C7E8: 'create', 0x54C8D0: 'director', 0x54C43C: 'winsize', 0x54C8BC: 'point',
           0x54C450: 'stroke', 0x54C13C: 'free'}
DIRECT = {0x4AA080: 'find', 0x4AAF40: 'read'}
NAMES = ['create', 'director', 'winsize', 'point', 'stroke', 'free', 'find', 'read', 'setpos',
         'addchild', 'setcolor', 'setstring']


class Game:
    def __init__(self, palette=((255, 204, 51), (10, 20, 30), (40, 50, 60))):
        sections, self.sym = subhook.compile_blob()
        sections = subhook.set_palette(sections, self.sym, list(palette))
        u = self.u = Uc(UC_ARCH_X86, UC_MODE_32)
        u.mem_map(GAME, 0x371000)
        for _name, va, vsize, raw, _writable in sections:
            u.mem_map(va, (vsize + 0xFFF) & ~0xFFF)
            u.mem_write(va, raw)
        u.mem_map(HEAP, 0x100000)
        u.mem_map(STACK, 0x10000)
        u.mem_map(STUBS, 0x2000)
        u.mem_write(STUBS, b'\xc3' * 0x2000)
        self.stub = {n: STUBS + 16 * i for i, n in enumerate(NAMES)}
        for va, name in IMPORTS.items():
            u.mem_write(va, struct.pack('<I', self.stub[name]))
        for va, name in DIRECT.items():     # jmp stub
            u.mem_write(va, b'\xe9' + struct.pack('<i', self.stub[name] - (va + 5)))
        for i in range(256):                # the character table maps a code to itself
            u.mem_write(0x6EAC68 + 2 * i, bytes([i]))
        self.files = {}
        self.calls = []
        self.heap = HEAP + 0x1000
        self.labels = {}
        u.hook_add(UC_HOOK_CODE, self.on_stub, begin=STUBS, end=STUBS + 0xFFF)

    # --- fake objects -------------------------------------------------------------------------
    def alloc(self, n):
        a = self.heap
        self.heap += (n + 15) & ~15
        return a

    def w32(self, a, v):
        self.u.mem_write(a, struct.pack('<I', v & 0xFFFFFFFF))

    def r32(self, a):
        return struct.unpack('<I', self.u.mem_read(a, 4))[0]

    def cstr(self, a):
        out = bytearray()
        while True:
            b = self.u.mem_read(a, 1)[0]
            if not b:
                return out.decode('utf-8')
            out.append(b)
            a += 1

    def label(self):
        """A fake CCLabelTTF: its own vtable plus the two parts with one virtual each."""
        a = self.alloc(0x200)
        vt = self.alloc(0x100)
        self.w32(a, vt)
        self.w32(vt + 0x48, self.stub['setpos'])
        for part, name in ((0xE4, 'setcolor'), (0x1B4, 'setstring')):
            pv = self.alloc(16)
            self.w32(pv, self.stub[name])
            self.w32(a + part, pv)
        self.labels[a] = {'text': None, 'color': None, 'pos': None}
        return a

    def layer(self):
        a = self.alloc(0x200)
        vt = self.alloc(0x100)
        self.w32(a, vt)
        self.w32(vt + 0xC8, self.stub['addchild'])
        self.w32(a + 0x108, self.label())
        self.w32(a + 0x10C, self.label())
        self.w32(a + 0x140, 32)
        return a

    def sound(self, name, cues, priority=0x60, volume=16, unit=30):
        """cues: [(start s, end s, top, bottom)]. Returns the address of the sound."""
        rows = [[round(b * unit), round(e * unit), formats.sbe_codes(t), formats.sbe_codes(m)] for b, e, t, m in cues]
        self.files[name + '.SBE'] = formats.sbe_build(rows)
        snd = self.alloc(0x90)
        sub = self.alloc(0x1C)
        self.w32(snd, 0x40 | volume)
        self.w32(snd + 0x4C, priority)
        self.w32(snd + 0x74, sub)
        self.u.mem_write(sub, (name + '.SBE').encode().ljust(12, b'\0'))
        self.w32(sub + 0x10, snd)
        p = 0x6EAC64                        # append to the list
        while self.r32(p):
            p = self.r32(p) + 0x18
        self.w32(p, sub)
        return snd

    def stop(self, snd):
        sub = self.r32(snd + 0x74)
        p = 0x6EAC64
        while self.r32(p) != sub:
            p = self.r32(p) + 0x18
        self.w32(p, self.r32(sub + 0x18))
        self.u.mem_write(sub, b'\xdd' * 0x1C)

    def at(self, snd, seconds, unit=30):
        self.w32(snd + 0x20, round(seconds * unit))

    # --- faked routines ------------------------------------------------------------------------
    def on_stub(self, u, address, _size, _data):
        name = NAMES[(address - STUBS) // 16]
        esp = u.reg_read(UC_X86_REG_ESP)
        arg = lambda i: self.r32(esp + 4 + 4 * i)       # noqa: E731
        ecx, edx = u.reg_read(UC_X86_REG_ECX), u.reg_read(UC_X86_REG_EDX)
        pop = 0
        ret = 0
        if name == 'find':                              # ecx = name; returns a file object
            fname = self.cstr(ecx)
            if fname in self.files:
                ret = self.alloc(0x30)
                self.u.mem_write(ret + 0x24, struct.pack('<H', (len(self.files[fname]) + 2047) // 2048))
                self.u.mem_write(ret + 0x28, struct.pack('<H', 2))
                self.u.mem_write(ret, fname.encode() + b'\0')
        elif name == 'read':                            # ecx = file, edx = buffer
            self.u.mem_write(edx, self.files[self.cstr(ecx)])
        elif name == 'create':
            ret = self.label()
            self.calls.append(('create', self.cstr(arg(1)), struct.unpack('<f', struct.pack('<I', arg(2)))[0]))
        elif name == 'director':
            ret = HEAP + 0x800
        elif name == 'winsize':
            self.u.mem_write(arg(0), struct.pack('<ff', 1024.0, 768.0))
            ret, pop = arg(0), 1
        elif name == 'point':
            self.u.mem_write(ecx, struct.pack('<II', arg(0), arg(1)))
            ret, pop = ecx, 2
        elif name == 'stroke':
            pop = 3
        elif name == 'setpos':
            self.labels[ecx]['pos'] = struct.unpack('<ff', self.u.mem_read(arg(0), 8))
            pop = 1
        elif name == 'addchild':
            self.calls.append(('addchild', arg(0)))
            pop = 1
        elif name == 'setcolor':
            self.labels[ecx - 0xE4]['color'] = tuple(self.u.mem_read(arg(0), 3))
            pop = 1
        elif name == 'setstring':
            self.labels[ecx - 0x1B4]['text'] = self.cstr(arg(0))
            self.calls.append(('setstring', self.cstr(arg(0))))
            pop = 1
        u.reg_write(UC_X86_REG_EAX, ret)
        back = self.r32(esp)
        u.reg_write(UC_X86_REG_ESP, esp + 4 + 4 * pop)
        u.reg_write(UC_X86_REG_EIP, back)

    def call(self, symbol, ecx=0):
        u = self.u
        esp = STACK + 0x8000
        u.mem_write(esp, struct.pack('<I', RET))
        u.reg_write(UC_X86_REG_ESP, esp)
        u.reg_write(UC_X86_REG_ECX, ecx)
        u.emu_start(self.sym[symbol], RET, count=2_000_000)
        if u.reg_read(UC_X86_REG_EIP) != RET or u.reg_read(UC_X86_REG_ESP) != esp + 4:
            raise AssertionError(f'{symbol} did not return cleanly')

    def frame(self, layer):
        """One tick of the game and one update of the layer; returns the rows, bottom first."""
        self.call('tle_tick')
        self.call('@tle_draw@4', layer)
        rows = [self.r32(layer + 0x10C), self.r32(layer + 0x108)]
        rows += [lab for lab in self.labels if lab not in rows]
        return [(self.labels[r]['text'] or '', self.labels[r]['color']) for r in rows]


def check_payload():
    """Every cue of every built subtitle file, shown through the display code: the rows must
    carry the text of the file and the colour speakers.json gives that line."""
    import json
    import zipfile
    import build
    from tlecn import common
    palette, _lines = build.load_speakers()
    g = Game(palette)
    layer = g.layer()
    g.frame(layer)
    done = colored = 0
    with zipfile.ZipFile(common.BUILD_DIR / 'payload' / 'roms' / 'SBE.zip') as z:
        for info in z.infolist():
            if not info.filename.upper().startswith('EN/') or not info.filename.upper().endswith('.SBE'):
                continue
            name = info.filename.split('/')[1]
            data = z.read(info)
            cues, _used = formats.sbe_parse(data)
            g.files[name.upper()] = data
            snd = g.sound(name.upper()[:-4], [])
            g.files[name.upper()] = data
            for start, stop, top, bottom in cues:
                if stop <= start:
                    continue
                want, color = [], palette[0]
                for line in (top, bottom):                 # the bottom line inherits the top one's colour
                    if line and 0xE000 <= ord(line[0]) < 0xE040:
                        color, line = palette[ord(line[0]) - 0xE000], line[1:]
                    want.append((line.split('\0')[0], color))   # a zero code ends the line
                want = [want[1], want[0]] if want[0][0] and want[1][0] else [want[0] if want[0][0] else want[1]]
                g.w32(snd + 0x20, max(start, 1))
                got = g.frame(layer)
                if [r for r in got if r[0]] != [w for w in want if w[0]] or any(t for t, _c in got[len(want):]):
                    raise AssertionError(f'{name} at {start}: {got} != {want}')
                done += 1
                colored += any(c != palette[0] for _t, c in want if _t)
            g.stop(snd)
            g.frame(layer)
    print(f'PASS: {done} cues shown as built, {colored} of them in a speaker colour')


def texts(rows):
    return [t for t, _c in rows]


def main():
    g = Game()
    layer = g.layer()
    gold, c1, c2 = (255, 204, 51), (10, 20, 30), (40, 50, 60)

    # nothing playing
    rows = g.frame(layer)
    assert len(rows) == 6 and texts(rows) == [''] * 6, rows
    assert [c for c in g.calls if c[0] == 'create'] == [('create', 'res/TLEsansB.ttf', 32.0)] * 4
    ys = sorted(v['pos'][1] for v in g.labels.values())
    assert [round(y, 1) for y in ys] == [153.6, 192.0, 230.4, 268.8, 307.2, 345.6], ys

    # one sound: cues that touch change at once, a gap clears the row
    a = g.sound('AAA1', [(1, 2, '\ue001一', ''), (2, 3, '二', ''), (4, 5, '上', '\ue002下')])
    g.at(a, 0.5)
    assert texts(g.frame(layer)) == [''] * 6
    g.at(a, 1.5)
    rows = g.frame(layer)
    assert rows[0] == ('一', c1) and texts(rows)[1:] == [''] * 5, rows
    g.at(a, 2.0)
    rows = g.frame(layer)
    assert rows[0] == ('二', gold), rows
    g.at(a, 3.5)
    assert texts(g.frame(layer)) == [''] * 6
    g.at(a, 4.5)
    rows = g.frame(layer)
    assert rows[0] == ('下', c2) and rows[1] == ('上', gold), rows

    # a second sound takes the next free row and both stay where they are
    b = g.sound('BBB2', [(0, 10, '\ue002乙', '')], priority=0x50, volume=4)
    g.at(b, 1)
    rows = g.frame(layer)
    assert texts(rows)[:3] == ['下', '上', '乙'] and rows[2][1] == c2, rows
    g.at(a, 5.5)                          # the first one is over: the second does not move
    rows = g.frame(layer)
    assert texts(rows)[:3] == ['', '', '乙'], rows
    n = len(g.calls)
    g.frame(layer)                        # nothing changed: no label is touched
    assert len(g.calls) == n

    # a muted sound, a sound that is too quiet, and the cutscene rule
    g.w32(b, 0x40 | 0x80 | 4)
    assert texts(g.frame(layer)) == [''] * 6
    g.w32(b, 0x40 | 4)
    assert texts(g.frame(layer))[0] == '乙'
    g.w32(0x6EAB04, 0x8000)               # cutscene: priority below 0x5A is not shown
    assert texts(g.frame(layer)) == [''] * 6
    g.w32(0x6EAB04, 0)

    # the sound ends and its memory is reused by another one
    g.stop(b)
    g.stop(a)
    assert texts(g.frame(layer)) == [''] * 6
    sounds = [g.sound(f'S{i}', [(0, 9, f'第{i}句', '')], priority=0x40 + i) for i in range(6)]
    for s in sounds:
        g.at(s, 1)
    rows = g.frame(layer)                 # three at most, the most important first
    assert texts(rows) == ['第5句', '第4句', '第3句', '', '', ''], rows
    g.stop(sounds[5])
    rows = g.frame(layer)                 # the freed row goes to the next one at once
    assert texts(rows) == ['第2句', '第4句', '第3句', '', '', ''], rows

    # past the last cue the object is marked finished, like the game does
    g.at(sounds[4], 9.5)
    g.frame(layer)
    assert g.r32(g.r32(sounds[4] + 0x74) + 0xC) == 0x400

    # a file that is missing, and a new layer (new labels)
    for s in sounds[:5]:
        g.stop(s)
    c = g.sound('GONE', [(0, 9, 'x', '')])
    del g.files['GONE.SBE']
    g.at(c, 1)
    assert texts(g.frame(layer)) == [''] * 6
    d = g.sound('LAST', [(0, 9, '\ue001新', '')])
    g.at(d, 1)
    layer2 = g.layer()
    created = len([x for x in g.calls if x[0] == 'create'])
    g.call('tle_tick')
    g.call('@tle_draw@4', layer2)
    assert len([x for x in g.calls if x[0] == 'create']) == created + 4
    assert g.labels[g.r32(layer2 + 0x10C)]['text'] == '新'
    print('PASS')


if __name__ == '__main__':
    if '--payload' in sys.argv:
        check_payload()
    else:
        main()
