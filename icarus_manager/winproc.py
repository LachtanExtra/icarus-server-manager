"""Finding and stopping processes on Windows without extra packages."""

from __future__ import annotations

import ctypes
import os
import subprocess
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)


class _Entry(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]


class _Memory(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
        (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "a", "b", "c", "d", "PagefileUsage", "e")]


_k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_k32.Process32FirstW.argtypes = _k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Entry)]
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                            ctypes.POINTER(wintypes.DWORD)]
_k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
_k32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Memory), wintypes.DWORD]


@dataclass
class Process:
    pid: int
    name: str
    path: str = ""
    started: float = 0.0
    memory: int = 0


def find(names: set[str], root: Path | None = None) -> list[Process]:
    """Processes with one of these file names, limited to a folder if given.

    A process whose path cannot be read is left out when a folder is given, so
    another server on the same machine is never mistaken for this one.
    """
    wanted, out = {n.casefold() for n in names}, []
    snap = _k32.CreateToolhelp32Snapshot(2, 0)
    if snap in (None, wintypes.HANDLE(-1).value):
        return out
    try:
        entry = _Entry(dwSize=ctypes.sizeof(_Entry))
        ok = _k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            if entry.szExeFile.casefold() in wanted:
                p = _details(Process(entry.th32ProcessID, entry.szExeFile))
                if root is None or _inside(p.path, root):
                    out.append(p)
            ok = _k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        _k32.CloseHandle(snap)
    return out


def _inside(path: str, root: Path) -> bool:
    if not path:
        return False
    base = os.path.normcase(os.path.realpath(root))
    return os.path.normcase(os.path.realpath(path)).startswith(base.rstrip("\\") + "\\")


def _details(p: Process) -> Process:
    handle = _k32.OpenProcess(0x1000, False, p.pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return p
    try:
        size = wintypes.DWORD(32768)
        buf = ctypes.create_unicode_buffer(size.value)
        if _k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            p.path = buf.value
        times = [wintypes.FILETIME() for _ in range(4)]
        if _k32.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            ticks = (times[0].dwHighDateTime << 32) + times[0].dwLowDateTime
            p.started = ticks / 1e7 - 11644473600
        mem = _Memory(cb=ctypes.sizeof(_Memory))
        if _k32.K32GetProcessMemoryInfo(handle, ctypes.byref(mem), mem.cb):
            p.memory = mem.WorkingSetSize
    finally:
        _k32.CloseHandle(handle)
    return p


def stop(pid: int, force: bool) -> None:
    cmd = ["taskkill", "/PID", str(pid)] + (["/F"] if force else [])
    subprocess.run(cmd, capture_output=True, creationflags=CREATE_NO_WINDOW, timeout=30)


def clean_environment() -> dict[str, str]:
    """Child processes must not inherit the packaged exe's private folders."""
    if getattr(__import__("sys"), "frozen", False):
        _k32.SetDllDirectoryW(None)
    return {k: v for k, v in os.environ.items() if not k.upper().startswith(("_PYI", "_MEI", "TCL_", "TK_"))}
