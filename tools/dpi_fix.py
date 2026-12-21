#!/usr/bin/env python3
"""Turn the Windows high-DPI override for the game on or off (current user only).

The game executable does not declare DPI awareness. On a display with scaling above
100 %, it sizes its window from the physical resolution and Windows then enlarges that
window again, so full screen and large window sizes run off the screen. This sets the
same per-user compatibility flag as Properties > Compatibility > Change high DPI
settings > Override high DPI scaling behaviour: Application.

    python tools/dpi_fix.py on  --game <dir>
    python tools/dpi_fix.py off --game <dir>
    python tools/dpi_fix.py status --game <dir>

Only the HIGHDPIAWARE flag is added or removed; other compatibility flags on the same
executable are kept. No game file is changed.
"""

import argparse
import sys
from pathlib import Path

KEY = r'Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers'
FLAG = 'HIGHDPIAWARE'
EXE = 'TheLastExpressSteam.exe'


def read_flags(winreg, exe):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as k:
            value, _ = winreg.QueryValueEx(k, exe)
            return value.split()
    except FileNotFoundError:
        return None


def write_flags(winreg, exe, flags):
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, KEY, 0, winreg.KEY_SET_VALUE) as k:
        rest = [f for f in flags if f != '~']
        if rest:
            winreg.SetValueEx(k, exe, 0, winreg.REG_SZ, ' '.join(['~'] + rest))
        else:
            try:
                winreg.DeleteValue(k, exe)
            except FileNotFoundError:
                pass


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('action', choices=['on', 'off', 'status'])
    ap.add_argument('--game', required=True, help='game installation directory')
    a = ap.parse_args(argv)
    if sys.platform != 'win32':
        print('FAIL: this setting exists only on Windows')
        return 1
    import winreg
    exe_path = Path(a.game).resolve() / EXE
    if not exe_path.is_file():
        print(f'FAIL: {exe_path} not found')
        return 1
    exe = str(exe_path)
    flags = read_flags(winreg, exe) or []
    if a.action == 'status':
        print('on' if FLAG in flags else 'off', f'({" ".join(flags) or "no compatibility flags"})')
        return 0
    if a.action == 'on' and FLAG not in flags:
        flags.append(FLAG)
    if a.action == 'off':
        flags = [f for f in flags if f != FLAG]
    write_flags(winreg, exe, flags)
    now = read_flags(winreg, exe) or []
    ok = (FLAG in now) == (a.action == 'on')
    print(('PASS: ' if ok else 'FAIL: ') + f'high-DPI override is {"on" if FLAG in now else "off"} for {exe}')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
