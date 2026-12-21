"""Replace entries of a large ZIP archive by rewriting only its end.

The new data and a new central directory are written from where the original central
directory starts; everything before it stays byte-identical. The replaced entries' old data
is left in place unreferenced. Installing then means writing this tail (and truncating), and
uninstalling means writing the original tail back, so the 800 MB BG.zip is never copied.
"""

import hashlib
import io
import struct
import zlib

EOCD_SIG = b'PK\x05\x06'
CEN_SIG = b'PK\x01\x02'
LOC_SIG = b'PK\x03\x04'


def read_eocd(f, size):
    f.seek(max(0, size - 65557))
    data = f.read()
    i = data.rfind(EOCD_SIG)
    if i < 0:
        raise ValueError('ZIP end record not found')
    (_sig, disk, cd_disk, n_disk, n_total, cd_size, cd_off, clen) = struct.unpack_from('<4sHHHHIIH', data, i)
    if disk or cd_disk or n_disk != n_total or cd_off == 0xFFFFFFFF:
        raise ValueError('multi-disk or ZIP64 archives are not supported')
    return n_total, cd_size, cd_off, data[i + 22:i + 22 + clen]


def central_records(cd):
    pos, out = 0, []
    while pos < len(cd):
        if cd[pos:pos + 4] != CEN_SIG:
            raise ValueError('bad central directory record')
        fields = list(struct.unpack_from('<4sHHHHHHIIIHHHHHII', cd, pos))
        nlen, xlen, clen = fields[10], fields[11], fields[12]
        name = cd[pos + 46:pos + 46 + nlen]
        extra = cd[pos + 46 + nlen:pos + 46 + nlen + xlen]
        comment = cd[pos + 46 + nlen + xlen:pos + 46 + nlen + xlen + clen]
        out.append([fields, name, extra, comment])
        pos += 46 + nlen + xlen + clen
    return out


def build_tail(path, replacements):
    """replacements: {entry name: new uncompressed bytes}. Returns (keep, tail bytes, sha256 of the
    patched file, size of the patched file)."""
    with open(path, 'rb') as f:
        f.seek(0, 2)
        size = f.tell()
        n_total, cd_size, cd_off, comment = read_eocd(f, size)
        f.seek(cd_off)
        recs = central_records(f.read(cd_size))
        if len(recs) != n_total:
            raise ValueError('central directory count mismatch')
        names = {r[1].decode('cp437' if not r[0][3] & 0x800 else 'utf-8') for r in recs}
        missing = set(replacements) - names
        if missing:
            raise ValueError(f'not in archive: {sorted(missing)}')
        tail = io.BytesIO()
        for r in recs:
            fields, raw_name = r[0], r[1]
            name = raw_name.decode('utf-8' if fields[3] & 0x800 else 'cp437')
            if name not in replacements:
                continue
            data = replacements[name]
            method = fields[4]
            if method == 8:
                c = zlib.compressobj(9, zlib.DEFLATED, -15)
                comp = c.compress(data) + c.flush()
            elif method == 0:
                comp = data
            else:
                raise ValueError(f'{name}: unsupported compression {method}')
            crc = zlib.crc32(data) & 0xFFFFFFFF
            offset = cd_off + tail.tell()
            flags = fields[3] & ~0x0008          # sizes are in the local header, no data descriptor
            tail.write(struct.pack('<4sHHHHHIIIHH', LOC_SIG, fields[2], flags, method, fields[5], fields[6],
                                   crc, len(comp), len(data), len(raw_name), 0))
            tail.write(raw_name)
            tail.write(comp)
            fields[3], fields[7], fields[8], fields[9], fields[16] = flags, crc, len(comp), len(data), offset
        new_cd_off = cd_off + tail.tell()
        cd = io.BytesIO()
        for fields, raw_name, extra, comm in recs:
            cd.write(struct.pack('<4sHHHHHHIIIHHHHHII', *fields))
            cd.write(raw_name + extra + comm)
        cdb = cd.getvalue()
        tail.write(cdb)
        tail.write(struct.pack('<4sHHHHIIH', EOCD_SIG, 0, 0, n_total, n_total, len(cdb), new_cd_off, len(comment)))
        tail.write(comment)
        tail = tail.getvalue()
        if cd_off + len(tail) >= 1 << 32:
            raise ValueError('patched archive would need ZIP64')
        h = hashlib.sha256()
        f.seek(0)
        left = cd_off
        while left:
            block = f.read(min(left, 1 << 22))
            h.update(block)
            left -= len(block)
        h.update(tail)
    return cd_off, tail, h.hexdigest(), cd_off + len(tail)


class Joined(io.RawIOBase):
    """Read-only view of file[:keep] + tail, for reading the patched archive without writing it."""

    def __init__(self, path, keep, tail):
        self.f, self.keep, self.tail, self.pos = open(path, 'rb'), keep, tail, 0
        self.size = keep + len(tail)

    def readable(self):
        return True

    def seekable(self):
        return True

    def seek(self, off, whence=0):
        self.pos = {0: off, 1: self.pos + off, 2: self.size + off}[whence]
        return self.pos

    def tell(self):
        return self.pos

    def readinto(self, b):
        n = min(len(b), max(0, self.size - self.pos))
        out = bytearray()
        if self.pos < self.keep and n:
            self.f.seek(self.pos)
            out += self.f.read(min(n, self.keep - self.pos))
        if len(out) < n:
            t = self.pos + len(out) - self.keep
            out += self.tail[t:t + n - len(out)]
        b[:len(out)] = out
        self.pos += len(out)
        return len(out)

    def close(self):
        self.f.close()
        super().close()
