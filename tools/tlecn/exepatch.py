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
2b. Any other CCLabelTTF font. Some labels pass "" or "Helvetica" (the car name at the bottom
   of the screen, for example). Every call to CCLabelTTF::create(text, font, size) and
   CCLabelTTF::setFontName(font) now goes through LABEL_STUB (at 0x4EF400), which replaces a
   font name that does not contain ".ttf" with "res/TLEsans.ttf" before jumping to the engine.
3. Save slots. After a save is deleted the slot button is set to a hard-coded
   "Slot N / New Game"; the operands are pointed at the translated text instead.
3b. Save-file path buffer (engine bug). At start-up 0x49AE00-0x49B0B6 copies eight save-file
   paths (%LOCALAPPDATA%/TheLastExpressSteam/<name>) into malloc'd buffers. Seven allocate
   length + 1; the last one (0x49B08F) allocates only the length, so strcpy writes the final
   zero one byte past the block. When the path length is a multiple of 8 (56 characters for a
   four-letter user name) that byte lands in the next heap block's header and the game dies
   later with heap corruption (0xC0000374), at random points such as starting a new game.
   Found with page heap on 2026-12-21. The push of the length is replaced by a fixed 1024.
3c. Subtitle loudness threshold. The routine at 0x4EFD30 picks the sound whose subtitle is shown:
   among playing, unmuted sounds it takes the highest priority + volume, and skips any sound
   whose volume (status & 0x1F, 0-16) is below 6. The original game only subtitled foreign
   speech, so quiet speech (a conversation down the corridor, behind a door, at another table)
   simply had no text. With English speech subtitled too, the player hears talk they cannot
   read (reported 2026-12-22). The threshold is lowered to 1: every audible sound qualifies,
   and the louder or more important one still wins when several play at once.
3d. Subtitle display. The routine that picked the one sound to subtitle and the code that
   wrote its two lines into the on-screen labels are replaced by src/subtitles/subtitles.cpp,
   compiled by subhook.py and appended as two sections: several sounds at once, one colour per
   line. Patches 1 and 3c and the redraw patch stay in place but their code is no longer reached.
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

LABEL_STUB_AT = 0x4EF400
TLESANS_AT = 0x4EF300  # first string placed; LABEL_STUB loads this address
# create_stub: eax=[esp+8]; call fix; [esp+8]=eax; jmp [create IAT]
# setfont_stub: eax=[esp+4]; call fix; [esp+4]=eax; jmp [setFontName IAT]
# fix: if eax==0 or no ".ttf" in the string -> eax=TLESANS_AT (edx saved, ecx untouched)
LABEL_STUB = bytes.fromhex(
    '8b442408e81d00000089442408ff25e8c754008b442404e80a00000089442404ff25f0c7540085c07414'
    '5289c2803a00740b813a2e747466740a42ebf05ab800f34e00c35ac3')
CREATE_STUB, SETFONT_STUB = 0x4EF400, 0x4EF413
CREATE_IAT, SETFONT_IAT = 0x54C7E8, 0x54C7F0
CREATE_CALLS = [0x4044F6, 0x411F22, 0x4126BA, 0x420C36, 0x420CA0, 0x424AEF, 0x425B74, 0x425C61,
                0x425F30, 0x425F83, 0x42B784, 0x42B936, 0x42BB54, 0x52383E, 0x523BA9, 0x523C18,
                0x524307]
SETFONT_CALLS = [0x409323, 0x413974, 0x41B55D, 0x41B587, 0x41B5B1, 0x41B5DB, 0x429E5C, 0x429E86,
                 0x429EB0, 0x429EDA, 0x429F04, 0x429F2E, 0x42D018, 0x42D02F, 0x42D046, 0x42D05D,
                 0x42D087, 0x526C8F]
# mov reg,[IAT] (8B 35 = esi, 8B 1D = ebx) -> mov reg,stub
REG_LOADS = [(0x41E284, CREATE_IAT, 'esi'), (0x4049F9, SETFONT_IAT, 'esi'),
             (0x40783F, SETFONT_IAT, 'esi'), (0x41B600, SETFONT_IAT, 'ebx')]
_MODRM = {'esi': (0x35, 0xBE), 'ebx': (0x1D, 0xBB)}

FONT_REDIRECTS = {
    # push imm32 sites -> new font path
    'res/TLEsans.ttf': (0x54E2F8, [0x4044F1, 0x4047E1, 0x404835, 0x411F1D, 0x4126B5, 0x523C0F]),
    'res/TLEsansB.ttf': (0x553624, [0x42B6F1, 0x42B8A3, 0x42BAC1]),
    'res/TLEsansB.ttf ': (0x552D0C, [0x425B6F, 0x425C5C, 0x425F2B, 0x425F7E]),
}
PATH_ALLOC_AT = 0x49B08F
PATH_ALLOC_OLD = bytes.fromhex('ffb424cc000000')   # push dword [esp+0xcc] (the length)
PATH_ALLOC_NEW = bytes.fromhex('68000400009090')   # push 0x400; nop; nop

SUB_VOLUME_AT = 0x4EFDC2
SUB_VOLUME_OLD = bytes.fromhex('83e21f83fa067226')   # and edx,1Fh; cmp edx,6; jb skip
SUB_VOLUME_NEW = bytes.fromhex('83e21f83fa017226')   # cmp edx,1

# 0x4EF8C0 puts a cue's two lines on screen, but returns early when a subtitle is already
# showing; the caller only clears the old one when it falls in a gap between cues. The
# original files always leave a gap. Cues that follow each other without one kept the
# first cue on screen for the whole run, so the test is removed.
SUB_REDRAW_AT = 0x4EF951
SUB_REDRAW_OLD = bytes.fromhex('0f8594000000')        # jne return
SUB_REDRAW_NEW = b'\x90' * 6

# The subtitle display (src/subtitles/subtitles.cpp, compiled by subhook.py) lives in a new
# section; three places in the game's code are pointed at it.
HOOK_TICK_AT = 0x4EFD30                                # the routine that picked one sound
HOOK_TICK_OLD = bytes.fromhex('558bec83ec1c')
HOOK_DRAW_AT = 0x425DC0                                # the layer's update, after its checks
HOOK_DRAW_OLD = bytes.fromhex('80be44010000000f848d000000')
HOOK_RESET_AT = 0x425B11                               # the layer's set-up
HOOK_RESET_OLD = bytes.fromhex('c6834401000000')       # mov byte [ebx+0x144],0
SECTION_NAMES = (b'.tlecn\0\0', b'.tledat\0')

SLOT_SITES = {  # slot number -> (original string VA, push imm32 site)
    1: (0x553594, 0x42A7C7),
    2: (0x553580, 0x42A851),
    3: (0x5535BC, 0x42A8F9),
    4: (0x5535A8, 0x42A99E),
}


def _rel(at, opcode_len, target):
    """rel32 operand of a call or jmp placed at `at`."""
    return struct.pack('<i', target - (at + opcode_len + 4))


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


def add_section(data, name, va, blob, vsize, writable):
    """Append a section at `va` (the first free page): code, or data that can be written."""
    d = bytearray(data)
    pe = struct.unpack_from('<I', d, 0x3C)[0]
    n = struct.unpack_from('<H', d, pe + 6)[0]
    opt = pe + 24
    first = opt + struct.unpack_from('<H', d, pe + 20)[0]
    salign, falign = struct.unpack_from('<II', d, opt + 32)
    headers = struct.unpack_from('<I', d, opt + 60)[0]
    new = first + 40 * n
    if new + 40 > headers or any(d[new:new + 40]):
        raise ValueError('no room for another section header')
    image_size = struct.unpack_from('<I', d, opt + 56)[0]
    if va - IMAGE_BASE != image_size or len(d) % falign:
        raise ValueError('the new section does not follow the last one')
    raw = blob + b'\0' * (-len(blob) % falign)
    d[new:new + 40] = struct.pack('<8sIIIIIIHHI', name, vsize, va - IMAGE_BASE, len(raw), len(d),
                                  0, 0, 0, 0, 0xC0000040 if writable else 0x60000020)
    struct.pack_into('<H', d, pe + 6, n + 1)
    struct.pack_into('<I', d, opt + 56, image_size + ((vsize + salign - 1) & -salign))
    return bytes(d + raw)


def patch(data, slot_texts, hook=None):
    """Return the patched executable. slot_texts: {1..4: 'translated slot text'}.
    hook: (sections, {symbol: address}) from subhook, or None."""
    if hook:
        sections, sym = hook
        for name, (_n, va, vsize, blob, writable) in zip(SECTION_NAMES, sections):
            data = add_section(data, name, va, blob, vsize, writable)
    im = _Image(data)
    if hook:
        for at, old, code in (
                (HOOK_TICK_AT, HOOK_TICK_OLD, b'\xe9' + _rel(HOOK_TICK_AT, 1, sym['tle_tick'])),
                (HOOK_DRAW_AT, HOOK_DRAW_OLD,
                 b'\x8b\xce\xe8' + _rel(HOOK_DRAW_AT, 3, sym['@tle_draw@4']) + b'\x5e\xc2\x04\x00'),
                (HOOK_RESET_AT, HOOK_RESET_OLD, b'\xe8' + _rel(HOOK_RESET_AT, 1, sym['tle_reset']) + b'\x90\x90')):
            if im.get(at, len(old)) != old:
                raise ValueError(f'unexpected code at {at:#x}')
            im.put(at, code)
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
    if placed['res/TLEsans.ttf'] != TLESANS_AT:
        raise ValueError('TLEsans path not at the address LABEL_STUB expects')
    if cursor > LABEL_STUB_AT:
        raise ValueError('strings overlap LABEL_STUB')
    im.put(LABEL_STUB_AT, LABEL_STUB)
    for calls, iat, stub in ((CREATE_CALLS, CREATE_IAT, CREATE_STUB),
                             (SETFONT_CALLS, SETFONT_IAT, SETFONT_STUB)):
        for site in calls:
            if im.get(site, 6) != b'\xff\x15' + struct.pack('<I', iat):
                raise ValueError(f'unexpected label call at {site:#x}')
            im.put(site, b'\xe8' + struct.pack('<i', stub - (site + 5)) + b'\x90')
    for site, iat, reg in REG_LOADS:
        modrm, mov_imm = _MODRM[reg]
        if im.get(site, 6) != bytes([0x8B, modrm]) + struct.pack('<I', iat):
            raise ValueError(f'unexpected register load at {site:#x}')
        stub = CREATE_STUB if iat == CREATE_IAT else SETFONT_STUB
        im.put(site, bytes([mov_imm]) + struct.pack('<I', stub) + b'\x90')
    if im.get(PATH_ALLOC_AT, 7) != PATH_ALLOC_OLD:
        raise ValueError('unexpected code at the save-path allocation')
    im.put(PATH_ALLOC_AT, PATH_ALLOC_NEW)
    if im.get(SUB_VOLUME_AT, 8) != SUB_VOLUME_OLD:
        raise ValueError('unexpected code at the subtitle loudness check')
    im.put(SUB_VOLUME_AT, SUB_VOLUME_NEW)
    if im.get(SUB_REDRAW_AT, 6) != SUB_REDRAW_OLD:
        raise ValueError('unexpected code at the subtitle redraw test')
    im.put(SUB_REDRAW_AT, SUB_REDRAW_NEW)
    flags = struct.unpack_from('<H', im.d, im.dllchar)[0]
    struct.pack_into('<H', im.d, im.dllchar, flags & ~0x0040)
    return bytes(im.d)


def patched_ranges():
    """Byte ranges (VA, length) the patch may change, for read-back checks."""
    r = [(SUB_START, SUB_END - SUB_START)]
    for _orig, sites in FONT_REDIRECTS.values():
        r += [(s, 4) for s in sites]
    r += [(site, 4) for _o, site in SLOT_SITES.values()]
    r += [(PATH_ALLOC_AT, 7)]
    r += [(SUB_VOLUME_AT, 8)]
    r += [(SUB_REDRAW_AT, 6)]
    r += [(HOOK_TICK_AT, 5), (HOOK_DRAW_AT, 11), (HOOK_RESET_AT, 7)]
    r += [(site, 6) for site in CREATE_CALLS + SETFONT_CALLS]
    r += [(site, 6) for site, _i, _r in REG_LOADS]
    return r
