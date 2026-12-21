"""Patches to TheLastExpressSteam.exe (build 911634 only; the input manifest pins its hash).

1. Subtitles. The original routine at 0x4EF190 keeps only the low byte of each SBE character,
   maps it through a 256-entry table and writes it as Latin-1, so Chinese comes out as
   garbage. The conversion loops (0x4EF1AD-0x4EF5D8) are replaced by SUBTITLE_CODE: codes below
   0x100 still go through the table (other languages unchanged), codes from 0x100 up are
   written as UTF-8. The two std::string results are built where the original code built them,
   so the rest of the routine is untouched.
2. Label fonts. CCLabelTTF labels created with "Arial", "Arial-bold" or "Arial-BoldMT" get no
   Chinese from those names, and Windows falls back per character to different system fonts.
   The push operands are pointed at "res/TLEsans.ttf" / "res/TLEsansB.ttf" (built by
   fonts_config.py).
3. Save slots. After a save is deleted the slot button is set to a hard-coded
   "Slot N / New Game"; the operands are pointed at the translated text instead.
4. ASLR is turned off (DYNAMIC_BASE cleared), because the new code carries absolute addresses
   that have no relocation entries, and the old relocation entries inside the replaced range
   would otherwise corrupt it.

Strings for 2 and 3 are stored in the free space left after SUBTITLE_CODE.

Assembly of SUBTITLE_CODE (origin 0x4EF1AD):

    lea edi,[esp+0x74]          ; scratch buffer (the old Latin-1 buffers), 108 bytes
    lea ebx,[esp+0xe0]          ; write limit
    mov esi,0x6eafe0            ; top line, UTF-16 code units
    mov edx,[0x6eac5c]          ; top line length
    call conv
    mov dword [esp+0x70],0xf    ; std::string at esp+0x5c: empty
    mov dword [esp+0x6c],0
    mov byte  [esp+0x5c],0
    lea eax,[esp+0x74]
    sub edi,eax
    push edi
    push eax
    lea ecx,[esp+0x64]
    call 0x402270               ; std::string::assign(const char*, size_t)
    ... same for the bottom line (0x6eae68, length 0x6eaee8) into std::string at esp+0x44
    jmp 0x4ef5d8
  conv:                         ; esi=src, edx=count, edi=dst, ebx=limit
    test edx,edx / je done
  loop:
    cmp edi,ebx / jae done
    movzx eax,word [esi] / add esi,2
    cmp eax,0x100 / jae uni
    movzx eax,byte [eax*2+0x6eac68] / test eax,eax / je done
    cmp eax,0x80 / jb one / jmp two
  uni:
    cmp eax,0x800 / jb two
    emit 0xE0|c>>12, 0x80|(c>>6&0x3F) / jmp low
  two:
    emit 0xC0|c>>6
  low:
    al = 0x80|(al&0x3F)
  one:
    emit al / dec edx / jne loop
  done:
    ret
"""

import struct

IMAGE_BASE = 0x400000

SUB_START, SUB_END = 0x4EF1AD, 0x4EF5D8
SUBTITLE_CODE = bytes.fromhex(
    '8d7c24748d9c24e0000000bee0af6e008b155cac6e00e86c000000c74424700f000000c744246c00000000'
    'c644245c008d44247429c757508d4c2464e88230f1ff8d7c24748d9c24e0000000be68ae6e008b15e8ae6e'
    '00e82b000000c74424580f000000c744245400000000c6442444008d44247429c757508d4c244ce84130f1'
    'ffe9a403000085d2745d39df73590fb70683c6023d0001000073150fb6044568ac6e0085c074403d800000'
    '007233eb223d00080000721b89c1c1e90c80c9e0880f4789c1c1e90680e13f80c980880f47eb0b89c1c1e9'
    '0680c9c0880f47243f0c808807474a75a3c3')
# First bytes of the replaced range, checked before patching.
SUB_ORIGINAL_HEAD = bytes.fromhex('6a3c8d4424786a0050e82b270500')
STRINGS_AT = 0x4EF300

FONT_REDIRECTS = {
    # push imm32 sites -> new font path
    'res/TLEsans.ttf': (0x54E2F8, [0x4044F1, 0x4047E1, 0x404835, 0x411F1D, 0x4126B5, 0x523C0F]),
    'res/TLEsansB.ttf': (0x553624, [0x42B6F1, 0x42B8A3, 0x42BAC1]),
    'res/TLEsansB.ttf ': (0x552D0C, [0x425B6F, 0x425C5C, 0x425F2B, 0x425F7E]),
}
SLOT_SITES = {  # slot number -> (original string VA, push imm32 site)
    1: (0x553594, 0x42A7C7),
    2: (0x553580, 0x42A851),
    3: (0x5535BC, 0x42A8F9),
    4: (0x5535A8, 0x42A99E),
}


class _Image:
    def __init__(self, data):
        self.d = bytearray(data)
        pe = struct.unpack_from('<I', self.d, 0x3C)[0]
        opt = pe + 24
        n = struct.unpack_from('<H', self.d, pe + 6)[0]
        osz = struct.unpack_from('<H', self.d, pe + 20)[0]
        self.secs = []
        for i in range(n):
            o = opt + osz + 40 * i
            vs, va, rs, ro = struct.unpack_from('<IIII', self.d, o + 8)
            self.secs.append((va, max(vs, rs), ro))
        self.dllchar = opt + 70

    def off(self, va):
        rva = va - IMAGE_BASE
        for sva, size, raw in self.secs:
            if sva <= rva < sva + size:
                return rva - sva + raw
        raise ValueError(f'address {va:#x} not in image')

    def put(self, va, data):
        o = self.off(va)
        self.d[o:o + len(data)] = data

    def get(self, va, n):
        o = self.off(va)
        return bytes(self.d[o:o + n])

    def cstr(self, va):
        o = self.off(va)
        return bytes(self.d[o:self.d.index(0, o)])


def patch(data, slot_texts):
    """Return the patched executable. slot_texts: {1..4: 'translated slot text'}."""
    im = _Image(data)
    if im.get(SUB_START, len(SUB_ORIGINAL_HEAD)) != SUB_ORIGINAL_HEAD:
        raise ValueError('subtitle routine not found at the expected address')
    room = SUB_END - SUB_START
    if len(SUBTITLE_CODE) > STRINGS_AT - SUB_START:
        raise ValueError('subtitle code overlaps the string area')
    im.put(SUB_START, b'\xcc' * room)
    im.put(SUB_START, SUBTITLE_CODE)

    cursor = STRINGS_AT
    placed = {}

    def place(s):
        nonlocal cursor
        raw = s.encode('utf-8') + b'\0'
        if cursor + len(raw) > SUB_END:
            raise ValueError('no room left for patched strings')
        va = cursor
        im.put(va, raw)
        cursor += (len(raw) + 3) & ~3
        return va

    for path, (orig, sites) in FONT_REDIRECTS.items():
        path = path.strip()
        if path not in placed:
            placed[path] = place(path)
        for site in sites:
            if im.get(site - 1, 5) != b'\x68' + struct.pack('<I', orig):
                raise ValueError(f'unexpected font reference at {site:#x}')
            im.put(site, struct.pack('<I', placed[path]))
    for n, (orig, site) in SLOT_SITES.items():
        if im.cstr(orig) != f'Slot {n} / New Game'.encode():
            raise ValueError(f'slot {n} string not found')
        if im.get(site - 1, 5) != b'\x68' + struct.pack('<I', orig):
            raise ValueError(f'unexpected slot reference at {site:#x}')
        im.put(site, struct.pack('<I', place(slot_texts[n])))
    flags = struct.unpack_from('<H', im.d, im.dllchar)[0]
    struct.pack_into('<H', im.d, im.dllchar, flags & ~0x0040)
    return bytes(im.d)


def patched_ranges():
    """Byte ranges (VA, length) the patch may change, for read-back checks."""
    r = [(SUB_START, SUB_END - SUB_START)]
    for _orig, sites in FONT_REDIRECTS.values():
        r += [(s, 4) for s in sites]
    r += [(site, 4) for _o, site in SLOT_SITES.values()]
    return r
