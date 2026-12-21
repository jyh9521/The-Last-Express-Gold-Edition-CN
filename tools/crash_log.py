#!/usr/bin/env python3
"""Record why the game closes: wait for TheLastExpressSteam.exe, attach to it as a debugger,
and write every exception (with registers, the stack and the module each address belongs to),
the engine's debug messages and the exit code to build/crash-log.txt.

Usage (Windows, 64-bit Python): run this script, then start the game from Steam as usual and
reproduce the problem. The script ends when the game exits. Detaching is automatic; the game
keeps running if the script is closed first.

  python tools/crash_log.py                 # wait for the game and attach
  python tools/crash_log.py --start GAMEDIR # start the game itself under the debugger, so a
                                            # crash during start-up is recorded too (Steam must
                                            # be running; steam_appid.txt is added for the run)
  python tools/crash_log.py --launch EXE    # start a program under the debugger (self-test)

It also traces the subtitle system of build 911634 (which sound asked for a subtitle, whether
an SBE file was found, which cue was shown at what time), using breakpoints at TRACE below.
"""

import argparse
import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

GAME = 'TheLastExpressSteam.exe'
LOG = Path(__file__).resolve().parent.parent / 'build' / 'crash-log.txt'

k32 = ctypes.WinDLL('kernel32', use_last_error=True)

EXCEPTION_DEBUG_EVENT, CREATE_THREAD, CREATE_PROCESS, EXIT_THREAD, EXIT_PROCESS = 1, 2, 3, 4, 5
LOAD_DLL, UNLOAD_DLL, OUTPUT_DEBUG_STRING, RIP = 6, 7, 8, 9
DBG_CONTINUE, DBG_EXCEPTION_NOT_HANDLED = 0x00010002, 0x80010001
BREAKPOINTS = {0x80000003, 0x4000001F}  # native and WOW64 breakpoint
QUIET = {0xE06D7363: 'C++ exception', 0x406D1388: 'thread name', 0x40010006: 'debug string'}
NAMES = {0xC0000005: 'access violation', 0xC0000409: 'stack buffer overrun / fast fail',
         0xC00000FD: 'stack overflow', 0xC0000094: 'integer divide by zero',
         0xC000001D: 'illegal instruction', 0xC0000374: 'heap corruption',
         0xC0000417: 'invalid CRT parameter', 0x80000003: 'breakpoint',
         0x4000001F: 'breakpoint (32-bit)', 0xE06D7363: 'C++ exception'}


class EXCEPTION_RECORD(ctypes.Structure):
    _fields_ = [('code', wintypes.DWORD), ('flags', wintypes.DWORD), ('rec', ctypes.c_void_p),
                ('address', ctypes.c_void_p), ('nparams', wintypes.DWORD),
                ('info', ctypes.c_size_t * 15)]


class EXCEPTION_DEBUG_INFO(ctypes.Structure):
    _fields_ = [('rec', EXCEPTION_RECORD), ('first_chance', wintypes.DWORD)]


class CREATE_PROCESS_DEBUG_INFO(ctypes.Structure):
    _fields_ = [('hFile', wintypes.HANDLE), ('hProcess', wintypes.HANDLE),
                ('hThread', wintypes.HANDLE), ('base', ctypes.c_void_p),
                ('dbg_off', wintypes.DWORD), ('dbg_size', wintypes.DWORD),
                ('tls', ctypes.c_void_p), ('start', ctypes.c_void_p),
                ('name', ctypes.c_void_p), ('unicode', wintypes.WORD)]


class LOAD_DLL_DEBUG_INFO(ctypes.Structure):
    _fields_ = [('hFile', wintypes.HANDLE), ('base', ctypes.c_void_p),
                ('dbg_off', wintypes.DWORD), ('dbg_size', wintypes.DWORD),
                ('name', ctypes.c_void_p), ('unicode', wintypes.WORD)]


class OUTPUT_DEBUG_STRING_INFO(ctypes.Structure):
    _fields_ = [('data', ctypes.c_void_p), ('unicode', wintypes.WORD), ('length', wintypes.WORD)]


class _U(ctypes.Union):
    _fields_ = [('exc', EXCEPTION_DEBUG_INFO), ('cp', CREATE_PROCESS_DEBUG_INFO),
                ('dll', LOAD_DLL_DEBUG_INFO), ('ods', OUTPUT_DEBUG_STRING_INFO),
                ('exit_code', wintypes.DWORD), ('unload_base', ctypes.c_void_p)]


class DEBUG_EVENT(ctypes.Structure):
    _fields_ = [('code', wintypes.DWORD), ('pid', wintypes.DWORD), ('tid', wintypes.DWORD),
                ('u', _U)]


class STARTUPINFO(ctypes.Structure):
    _fields_ = [('cb', wintypes.DWORD), ('r', ctypes.c_void_p * 11), ('pad', ctypes.c_byte * 32)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [('hProcess', wintypes.HANDLE), ('hThread', wintypes.HANDLE),
                ('pid', wintypes.DWORD), ('tid', wintypes.DWORD)]


SINGLE_STEPS = {0x80000004, 0x4000001E}

# address -> (label, what to log); see docs/TECHNICAL.md for these routines
TRACE = {
    0x4EFA20: 'subtitle requested',   # Subtitle ctor: [esp+4] name, [esp+8] sound slot
    0x4EFAE4: 'no SBE file',          # esi = subtitle (name at +0)
    0x4EFB90: 'subtitle loaded',      # ecx = subtitle
    0x4EFCEA: 'cue shown',            # esi = subtitle, edi = cue index, ecx = time, edx = cue
    0x4EFD05: 'all cues passed',      # esi = subtitle
    0x4EFB00: 'subtitle deleted',     # ecx = subtitle
}

# WOW64_CONTEXT offsets of the integer and control registers
REGS = [('eax', 176), ('ebx', 164), ('ecx', 172), ('edx', 168), ('esi', 160), ('edi', 156),
        ('ebp', 180), ('esp', 196), ('eip', 184)]


class Session:
    def __init__(self, out):
        self.out = out
        self.proc = None
        self.mods = {}  # base -> (name, size)
        self.wow64 = True
        self.trace = {}     # address -> original byte, while armed
        self.rearm = {}     # thread id -> address to re-arm after a single step
        self.attached = False

    def log(self, text=''):
        self.out.write(text + '\n')
        self.out.flush()
        print(text)

    def read(self, addr, size):
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t()
        if not k32.ReadProcessMemory(self.proc, ctypes.c_void_p(addr), buf, size, ctypes.byref(got)):
            return b''
        return buf.raw[:got.value]

    def module_size(self, base):
        head = self.read(base, 0x400)
        if len(head) < 0x100 or head[:2] != b'MZ':
            return 0
        pe = int.from_bytes(head[0x3C:0x40], 'little')
        return int.from_bytes(head[pe + 0x50:pe + 0x54], 'little') if pe + 0x54 <= len(head) else 0

    def add_module(self, hfile, base):
        name = f'module@{base:#x}'
        if hfile:
            buf = ctypes.create_unicode_buffer(1024)
            if k32.GetFinalPathNameByHandleW(hfile, buf, 1024, 0):
                name = buf.value.split('\\')[-1]
            k32.CloseHandle(hfile)
        self.mods[base] = (name, self.module_size(base))

    def where(self, addr):
        for base, (name, size) in self.mods.items():
            if base <= addr < base + max(size, 1):
                return f'{name}+{addr - base:#x}'
        return ''

    def context(self, tid):
        h = k32.OpenThread(0x1FFFFF, False, tid)
        if not h:
            return {}
        ctx = ctypes.create_string_buffer(716)
        ctypes.memmove(ctx, (0x10007).to_bytes(4, 'little'), 4)  # WOW64_CONTEXT_FULL
        ok = k32.Wow64GetThreadContext(h, ctx)
        k32.CloseHandle(h)
        if not ok:
            return {}
        return {n: int.from_bytes(ctx.raw[o:o + 4], 'little') for n, o in REGS}

    def write(self, addr, data):
        old = wintypes.DWORD()
        k32.VirtualProtectEx(self.proc, ctypes.c_void_p(addr), len(data), 0x40, ctypes.byref(old))
        n = ctypes.c_size_t()
        k32.WriteProcessMemory(self.proc, ctypes.c_void_p(addr), data, len(data), ctypes.byref(n))
        k32.VirtualProtectEx(self.proc, ctypes.c_void_p(addr), len(data), old.value,
                             ctypes.byref(old))
        k32.FlushInstructionCache(self.proc, ctypes.c_void_p(addr), len(data))

    def arm(self):
        exe = [b for b, (n, _s) in self.mods.items() if n.lower() == GAME.lower()]
        if exe != [0x400000]:
            self.log('trace: game image not at 0x400000; subtitle trace off')
            return
        for addr in TRACE:
            orig = self.read(addr, 1)
            if orig and orig != b'\xcc':
                self.trace[addr] = orig
                self.write(addr, b'\xcc')
        self.log(f'trace: {len(self.trace)} breakpoints armed')

    def thread_ctx(self, tid, regs=None):
        h = k32.OpenThread(0x1FFFFF, False, tid)
        ctx = ctypes.create_string_buffer(716)
        ctypes.memmove(ctx, (0x10007).to_bytes(4, 'little'), 4)
        k32.Wow64GetThreadContext(h, ctx)
        if regs is not None:
            raw = bytearray(ctx.raw)
            for off, val in regs.items():
                raw[off:off + 4] = (val & 0xFFFFFFFF).to_bytes(4, 'little')
            ctypes.memmove(ctx, bytes(raw), 716)
            k32.Wow64SetThreadContext(h, ctx)
        k32.CloseHandle(h)
        return ctx.raw

    def u32(self, addr):
        b = self.read(addr, 4)
        return int.from_bytes(b, 'little') if len(b) == 4 else 0

    def cstr(self, addr):
        b = self.read(addr, 32)
        return b.split(b'\0')[0].decode('latin-1')

    def on_trace(self, tid, addr):
        raw = self.thread_ctx(tid)
        r = {n: int.from_bytes(raw[o:o + 4], 'little') for n, o in REGS}
        label = TRACE[addr]
        if addr == 0x4EFA20:
            slot = self.u32(r['esp'] + 8)
            info = (f'{self.cstr(self.u32(r["esp"] + 4))} slot flags={self.u32(slot):08x} '
                    f'priority={self.u32(slot + 0x4C)}')
        elif addr == 0x4EFCEA:
            cue = self.read(r['edx'], 8)
            info = (f'{self.cstr(r["esi"])} cue {r["edi"]} at time {r["ecx"]} '
                    f'(start {int.from_bytes(cue[0:2], "little")} stop '
                    f'{int.from_bytes(cue[2:4], "little")})')
        elif addr in (0x4EFB90, 0x4EFB00):
            info = self.cstr(r['ecx'])
        else:
            slot = self.u32(r['esi'] + 0x10)
            info = f'{self.cstr(r["esi"])} time {self.u32(slot + 0x20) if slot else "?"}'
        self.log(f'{time.strftime("%H:%M:%S")} [sub] {label}: {info}')
        self.write(addr, self.trace[addr])
        eflags = int.from_bytes(raw[192:196], 'little') | 0x100
        self.thread_ctx(tid, {184: addr, 192: eflags})
        self.rearm[tid] = addr

    def exception(self, ev):
        rec = ev.u.exc.rec
        code, addr, first = rec.code, rec.address or 0, ev.u.exc.first_chance
        if code in BREAKPOINTS and addr in self.trace:
            self.on_trace(ev.tid, addr)
            return DBG_CONTINUE
        if code in SINGLE_STEPS and ev.tid in self.rearm:
            self.write(self.rearm.pop(ev.tid), b'\xcc')
            return DBG_CONTINUE
        if code == 0xC0000005 and first and self.where(addr) == 'libcocos2d.dll+0x6ef20':
            # Known engine bug, harmless without page heap: CCUserDefault hands tinyxml2 the
            # contents of UserDefault.xml without a terminating zero, and XMLDocument::Parse
            # runs strlen past the buffer (mov al,[edi]; inc edi; test al,al; jnz). With page
            # heap on that read hits the guard page; act as if a zero byte was there.
            raw = self.thread_ctx(ev.tid)
            r = {n: int.from_bytes(raw[o:o + 4], 'little') for n, o in REGS}
            self.log('[skip] UserDefault.xml read overrun in tinyxml2 (engine bug, not the patch)')
            self.thread_ctx(ev.tid, {184: addr + 7, 156: r['edi'] + 1, 176: r['eax'] & ~0xFF})
            return DBG_CONTINUE
        if code in BREAKPOINTS:
            if not self.attached and self.trace_on:
                self.attached = self.arm() is not False
            return DBG_CONTINUE
        if code in QUIET and first:
            self.log(f'[first chance] {QUIET[code]} at {addr:#x} {self.where(addr)}')
            return DBG_EXCEPTION_NOT_HANDLED
        self.log('=' * 70)
        self.log(f'{"FIRST" if first else "SECOND (unhandled)"} chance exception '
                 f'{code:#010x} {NAMES.get(code, "")} thread {ev.tid}')
        self.log(f'address {addr:#x} {self.where(addr)}')
        params = [rec.info[i] for i in range(min(rec.nparams, 15))]
        if params:
            self.log('parameters ' + ' '.join(f'{p:#x}' for p in params))
        regs = self.context(ev.tid)
        if regs:
            self.log(' '.join(f'{n}={v:08x}' for n, v in regs.items()))
            code_bytes = self.read(regs['eip'], 16)
            self.log(f'code at eip: {code_bytes.hex()}')
            stack = self.read(regs['esp'], 4 * 512)
            for i in range(0, len(stack), 4):
                v = int.from_bytes(stack[i:i + 4], 'little')
                w = self.where(v)
                if w and (w.lower().startswith(GAME.lower()[:10]) or i < 1024) or i < 64:
                    self.log(f'  esp+{i:03x}: {v:08x} {w}')
        return DBG_EXCEPTION_NOT_HANDLED

    def debug_string(self, ev):
        ods = ev.u.ods
        size = ods.length * (2 if ods.unicode else 1)
        raw = self.read(ods.data or 0, min(size, 4096))
        text = raw.decode('utf-16-le' if ods.unicode else 'utf-8', 'replace').rstrip('\0\r\n')
        self.log(f'[debug] {text}')

    trace_on = True

    def run(self, pid=None, launch=None, cwd=None):
        if launch:
            si = STARTUPINFO()
            si.cb = ctypes.sizeof(si)
            pi = PROCESS_INFORMATION()
            if not k32.CreateProcessW(None, ctypes.create_unicode_buffer(launch), None, None, False,
                                      0x2, None, cwd, ctypes.byref(si), ctypes.byref(pi)):
                raise SystemExit(f'CreateProcess failed: {ctypes.get_last_error()}')
            pid = pi.pid
        elif not k32.DebugActiveProcess(pid):
            raise SystemExit(f'cannot attach to process {pid}: error {ctypes.get_last_error()}')
        k32.DebugSetProcessKillOnExit(False)
        self.log(f'attached to process {pid} at {time.strftime("%Y-%m-%d %H:%M:%S")}')
        ev = DEBUG_EVENT()
        while True:
            if not k32.WaitForDebugEvent(ctypes.byref(ev), 0xFFFFFFFF):
                raise SystemExit(f'WaitForDebugEvent failed: {ctypes.get_last_error()}')
            status = DBG_CONTINUE
            if ev.code == CREATE_PROCESS:
                self.proc = ev.u.cp.hProcess
                self.add_module(ev.u.cp.hFile, ev.u.cp.base or 0)
            elif ev.code == LOAD_DLL:
                self.add_module(ev.u.dll.hFile, ev.u.dll.base or 0)
            elif ev.code == UNLOAD_DLL:
                self.mods.pop(ev.u.unload_base or 0, None)
            elif ev.code == OUTPUT_DEBUG_STRING:
                self.debug_string(ev)
            elif ev.code == EXCEPTION_DEBUG_EVENT:
                status = self.exception(ev)
            elif ev.code == EXIT_PROCESS:
                self.log(f'process exited with code {ev.u.exit_code:#x} '
                         f'({ev.u.exit_code}) at {time.strftime("%H:%M:%S")}')
                k32.ContinueDebugEvent(ev.pid, ev.tid, DBG_CONTINUE)
                return
            k32.ContinueDebugEvent(ev.pid, ev.tid, status)


def find_pid(name):
    out = subprocess.run(['tasklist', '/fo', 'csv', '/nh', '/fi', f'imagename eq {name}'],
                         capture_output=True, text=True, errors='replace').stdout
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if parts and parts[0].lower() == name.lower():
            return int(parts[1])
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--launch', help='start this command line under the debugger instead')
    ap.add_argument('--start', metavar='GAMEDIR', help='start the game from this folder')
    args = ap.parse_args(argv)
    if os.name != 'nt':
        raise SystemExit('Windows only')
    k32.WaitForDebugEvent.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    k32.ContinueDebugEvent.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD]
    k32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                      ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    k32.OpenThread.restype = wintypes.HANDLE
    k32.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD,
                                              wintypes.DWORD]
    k32.Wow64GetThreadContext.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    k32.Wow64SetThreadContext.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    k32.WriteProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                       ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    k32.VirtualProtectEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t,
                                     wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    k32.FlushInstructionCache.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    LOG.parent.mkdir(exist_ok=True)
    with open(LOG, 'w', encoding='utf-8') as out:
        s = Session(out)
        if args.start:
            gdir = Path(args.start)
            appid = gdir / 'steam_appid.txt'
            added = not appid.exists()
            if added:
                appid.write_text('252710', encoding='ascii')  # no relaunch through Steam
            try:
                s.run(launch=f'"{gdir / GAME}"', cwd=str(gdir))
            finally:
                if added:
                    appid.unlink(missing_ok=True)
        elif args.launch:
            s.run(launch=args.launch)
        else:
            print(f'waiting for {GAME}; start the game from Steam now (Ctrl+C to cancel)')
            pid = None
            while pid is None:
                pid = find_pid(GAME)
                time.sleep(0.2)
            s.run(pid=pid)
    print(f'log written to {LOG}')


if __name__ == '__main__':
    sys.exit(main())
