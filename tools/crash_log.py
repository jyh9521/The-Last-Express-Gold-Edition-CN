#!/usr/bin/env python3
"""Record why the game closes: wait for TheLastExpressSteam.exe, attach to it as a debugger,
and write every exception (with registers, the stack and the module each address belongs to),
the engine's debug messages and the exit code to build/crash-log.txt.

Usage (Windows, 64-bit Python): run this script, then start the game from Steam as usual and
reproduce the problem. The script ends when the game exits. Detaching is automatic; the game
keeps running if the script is closed first.

  python tools/crash_log.py                 # wait for the game and attach
  python tools/crash_log.py --launch EXE    # start a program under the debugger (self-test)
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


# WOW64_CONTEXT offsets of the integer and control registers
REGS = [('eax', 176), ('ebx', 164), ('ecx', 172), ('edx', 168), ('esi', 160), ('edi', 156),
        ('ebp', 180), ('esp', 196), ('eip', 184)]


class Session:
    def __init__(self, out):
        self.out = out
        self.proc = None
        self.mods = {}  # base -> (name, size)
        self.wow64 = True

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

    def exception(self, ev):
        rec = ev.u.exc.rec
        code, addr, first = rec.code, rec.address or 0, ev.u.exc.first_chance
        if code in BREAKPOINTS:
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
            stack = self.read(regs['esp'], 4 * 96)
            for i in range(0, len(stack), 4):
                v = int.from_bytes(stack[i:i + 4], 'little')
                w = self.where(v)
                if w or i < 64:
                    self.log(f'  esp+{i:03x}: {v:08x} {w}')
        return DBG_EXCEPTION_NOT_HANDLED

    def debug_string(self, ev):
        ods = ev.u.ods
        size = ods.length * (2 if ods.unicode else 1)
        raw = self.read(ods.data or 0, min(size, 4096))
        text = raw.decode('utf-16-le' if ods.unicode else 'utf-8', 'replace').rstrip('\0\r\n')
        self.log(f'[debug] {text}')

    def run(self, pid=None, launch=None):
        if launch:
            si = STARTUPINFO()
            si.cb = ctypes.sizeof(si)
            pi = PROCESS_INFORMATION()
            if not k32.CreateProcessW(None, ctypes.create_unicode_buffer(launch), None, None, False,
                                      0x2, None, None, ctypes.byref(si), ctypes.byref(pi)):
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
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    LOG.parent.mkdir(exist_ok=True)
    with open(LOG, 'w', encoding='utf-8') as out:
        s = Session(out)
        if args.launch:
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
