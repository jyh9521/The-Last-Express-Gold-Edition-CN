#!/usr/bin/env python3
"""Download the OFL fonts used by the build into vendor/fonts/ and verify their hashes."""

import io
import sys
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tlecn import common, fonts_config  # noqa: E402


def main():
    out = common.VENDOR_DIR / 'fonts'
    out.mkdir(parents=True, exist_ok=True)
    bad = 0
    for name, (url, digest) in fonts_config.VENDOR_FONTS.items():
        p = out / name
        if not (p.is_file() and common.sha256_file(p) == digest):
            print(f'downloading {name}')
            url, _, member = url.partition('#')
            with urllib.request.urlopen(url) as r:
                data = r.read()
            if member:
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    data = z.read(member)
            p.write_bytes(data)
        ok = common.sha256_file(p) == digest
        bad += not ok
        print(f"{'OK  ' if ok else 'BAD '} {name}")
    return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(main())
