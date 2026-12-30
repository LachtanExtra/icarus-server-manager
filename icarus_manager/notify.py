"""Windows notifications through a tray icon, without extra packages.

The icon has its own hidden window and thread. Clicking it, or a notification,
calls `on_click` from that thread.
"""

from __future__ import annotations

import ctypes
import itertools
import queue
import threading
from ctypes import wintypes

_u32 = ctypes.WinDLL("user32", use_last_error=True)
_shell = ctypes.WinDLL("shell32", use_last_error=True)
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
LRESULT = ctypes.c_ssize_t
_PROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

WM_CLOSE, WM_DESTROY, WM_LBUTTONUP, WM_TRAY, WM_WORK = 0x10, 0x02, 0x202, 0x8001, 0x8002
NIN_BALLOONUSERCLICK = 0x405
ADD, MODIFY, DELETE = 0, 1, 2
INFO, WARNING, ERROR = 1, 2, 3
_numbers = itertools.count()  # Windows wants a new class name each time


class _Class(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", _PROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HANDLE),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HANDLE), ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR)]


class _Icon(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HANDLE),
                ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT), ("szInfoTitle", wintypes.WCHAR * 64),
                ("dwInfoFlags", wintypes.DWORD), ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wintypes.HANDLE)]


_u32.DefWindowProcW.restype = LRESULT
_u32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_u32.CreateWindowExW.restype = wintypes.HWND
_u32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
                                 ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HANDLE,
                                 wintypes.HINSTANCE, wintypes.LPVOID]
_u32.DestroyWindow.argtypes = [wintypes.HWND]
_u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_u32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
_u32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
_u32.LoadImageW.restype = wintypes.HANDLE
_u32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                            wintypes.UINT]
_shell.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(_Icon)]
_k32.GetModuleHandleW.restype = wintypes.HMODULE
_k32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]


def fit(text: str, units: int) -> str:
    """Cut to what fits in a fixed UTF-16 field, never through the middle of a character."""
    raw = text.replace("\0", " ").encode("utf-16-le", "replace")
    return text if len(raw) <= units * 2 else raw[:(units - 1) * 2].decode("utf-16-le", "ignore") + "\u2026"


class Tray:
    def __init__(self, tip: str, icon: str, on_click):
        self.tip, self.icon_path, self.on_click = tip, icon, on_click
        self.hwnd = None
        self.shown = 0  # notifications Windows accepted
        self._work: queue.Queue = queue.Queue()
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def show(self, title: str, text: str, level: int = INFO) -> None:
        self._work.put((title, text, level))
        if self._ready.wait(2) and self.hwnd:
            _u32.PostMessageW(self.hwnd, WM_WORK, 0, 0)

    def close(self) -> None:
        """Take the icon away. Windows would leave a dead one behind otherwise."""
        if self._ready.wait(2) and self.hwnd:
            _u32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
            self._thread.join(2)

    # ---- the icon's own thread -----------------------------------------
    def _run(self) -> None:
        try:
            instance = _k32.GetModuleHandleW(None)
            self._proc = _PROC(self._message)  # kept, or Windows would call freed memory
            name = f"IcarusServerManagerTray{next(_numbers)}"
            cls = _Class(lpfnWndProc=self._proc, hInstance=instance, lpszClassName=name)
            if not _u32.RegisterClassW(ctypes.byref(cls)):
                return
            self._taskbar = _u32.RegisterWindowMessageW("TaskbarCreated")
            self.hwnd = _u32.CreateWindowExW(0, name, self.tip, 0, 0, 0, 0, 0, None, None, instance, None)
            if not self.hwnd:
                return
            size = _u32.GetSystemMetrics(49), _u32.GetSystemMetrics(50)
            self._icon = _u32.LoadImageW(None, self.icon_path, 1, *size, 0x10)  # an icon, from a file
            self._notify(ADD)
        finally:
            self._ready.set()
        msg = wintypes.MSG()
        while _u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            _u32.DispatchMessageW(ctypes.byref(msg))

    def _notify(self, action: int, title: str = "", text: str = "", level: int = 0) -> bool:
        data = _Icon(cbSize=ctypes.sizeof(_Icon), hWnd=self.hwnd, uID=1, uFlags=0x1 | 0x2 | 0x4,
                     uCallbackMessage=WM_TRAY, hIcon=self._icon, szTip=fit(self.tip, 127))
        if text:
            data.uFlags |= 0x10
            data.szInfoTitle, data.szInfo, data.dwInfoFlags = fit(title, 63), fit(text, 255), level
        return bool(_shell.Shell_NotifyIconW(action, ctypes.byref(data)))

    def _message(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_WORK:
                while not self._work.empty():
                    self.shown += self._notify(MODIFY, *self._work.get_nowait())
            elif msg == WM_TRAY and lparam in (WM_LBUTTONUP, NIN_BALLOONUSERCLICK):
                self.on_click()
            elif msg == WM_CLOSE:
                self._notify(DELETE)
                _u32.DestroyWindow(hwnd)
                return 0
            elif msg == WM_DESTROY:
                _u32.PostQuitMessage(0)
                return 0
            elif msg == getattr(self, "_taskbar", None):  # Explorer restarted
                self._notify(ADD)
        except Exception:
            pass  # an error must not travel into Windows
        return _u32.DefWindowProcW(hwnd, msg, wparam, lparam)
