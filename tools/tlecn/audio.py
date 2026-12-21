"""Read the game's speech audio: SND sounds (Ogg Vorbis behind a 6-byte header) and the
ADPCM sound tracks inside NIS cut-scenes. See docs/FILE_FORMATS.md."""

import struct
import wave

# Standard IMA ADPCM step sizes; the game's tables are derived from them.
IMA_STEPS = [
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45,
    50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173, 190, 209, 230,
    253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963,
    1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327,
    3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442,
    11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794,
    32767]
INDEX_ADJUST = [-1, -1, -1, -1, 2, 4, 6, 8]

DELTA, NEXT = [], []
for _row, _step in enumerate(IMA_STEPS):
    for _code in range(16):
        _mag = min((_step * (2 * (_code & 7) + 1)) >> 3, 32767)
        DELTA.append(-_mag if _code & 8 else _mag)
        NEXT.append(min(max(_row + INDEX_ADJUST[_code & 7], 0), len(IMA_STEPS) - 1) * 16)

BLOCK = 739          # 4-byte header (sample, step index) + 735 bytes = 1470 samples
SAMPLE_RATE = 22050  # one block = 1/15 s
SOUND_HEADER = 6

# NIS event types holding audio are bit masks of the sound tracks they belong to.
NIS_TRACK_BITS = (128, 256, 512, 1024, 2048)
NIS_NO_DATA = (1, 2, 3, 4, 5)   # header events whose data is not in the main stream


def _clip(v):
    return -32767 if v < -32767 else 32767 if v > 32767 else v


def decode_adpcm(data):
    """Decode headerless 739-byte ADPCM blocks into 16-bit mono PCM bytes."""
    out = bytearray()
    pack = struct.Struct('<hh').pack
    for b in range(0, len(data) - BLOCK + 1, BLOCK):
        last, row = struct.unpack_from('<hh', data, b)
        row = row * 16 if 0 <= row < len(IMA_STEPS) else 0
        for byte in data[b + 4:b + BLOCK]:
            i = row + (byte >> 4)
            s = _clip(last + DELTA[i])
            j = NEXT[i] + (byte & 15)
            last = _clip(s + DELTA[j])
            row = NEXT[j]
            out += pack(s, last)
    return bytes(out)


def nis_tracks(data):
    """Return {track_bit: sound bytes (6-byte header + blocks)} for a NIS file."""
    count, = struct.unpack_from('<i', data, 0)
    pos = 4 + 8 * count
    tracks = {bit: [] for bit in NIS_TRACK_BITS}
    for i in range(count):
        etype, _time, size = struct.unpack_from('<hHi', data, 4 + 8 * i)
        if etype in NIS_NO_DATA:
            continue
        if etype >= 128:
            for bit in NIS_TRACK_BITS:
                if etype & bit:
                    tracks[bit].append(data[pos:pos + size])
        pos += size
    return {bit: b''.join(parts) for bit, parts in tracks.items()}


def nis_track_pcm(data, bit):
    snd = nis_tracks(data)[bit]
    if len(snd) <= SOUND_HEADER:
        return b''
    return decode_adpcm(snd[SOUND_HEADER:])


def snd_ogg(data):
    """SND sounds in this edition are Ogg Vorbis after a 6-byte header."""
    if data[SOUND_HEADER:SOUND_HEADER + 4] != b'OggS':
        raise ValueError('not an Ogg SND')
    return data[SOUND_HEADER:]


def write_wav(path, pcm, rate=SAMPLE_RATE):
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
