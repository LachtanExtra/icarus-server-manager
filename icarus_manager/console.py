"""Icarus admin commands, and sending them.

The Icarus docs call these "RCON" commands, but the server has no RCON port.
Commands only work when typed into the in-game chat. The relay types them into
a running game client on the same PC. Everywhere else, copy and paste.
"""

from __future__ import annotations

import ctypes
import re
import time
from ctypes import wintypes
from dataclasses import dataclass

from . import winproc


@dataclass(frozen=True)
class Command:
    name: str
    params: tuple[str, ...]
    where: str  # both, prospect, lobby
    help: str


COMMANDS = [
    Command("AdminLogin", ("password",), "both", "Become admin for this session. Needed before the others."),
    Command("AdminSay", ("message",), "both", "Show a message to everyone, without your name."),
    Command("KickPlayer", ("player", "reason?"), "both", "Disconnect a player. They can rejoin."),
    Command("BanPlayer", ("player", "reason?"), "both", "Disconnect a player and block them from rejoining."),
    Command("UnbanPlayer", ("player",), "both", "Let a banned player join again."),
    Command("ReturnToLobby", (), "prospect", "Kick everyone, save the prospect and go back to the lobby."),
    Command("ReturnToLobbyWhenEmpty", (), "prospect", "Go back to the lobby as soon as the last player leaves."),
    Command("Help", (), "both", "List the commands you can use right now."),
    Command("LoadProspect", ("prospect",), "lobby", "Open a saved prospect."),
    Command("ResumeProspect", (), "lobby", "Open the prospect that ran last."),
    Command("CreateProspect", ("type", "difficulty", "hardcore", "name"), "lobby", "Start a new prospect. If nothing "
            "happens, create it on the lobby screen instead."),
]
BY_NAME = {c.name: c for c in COMMANDS}


def build(name: str, values: dict[str, str]) -> str:
    cmd, parts = BY_NAME[name], []
    for param in cmd.params:
        key = param.rstrip("?")
        value = re.sub(r"\s+", " ", str(values.get(key, ""))).strip()
        if not value:
            if param.endswith("?") or key == "password":
                continue
            raise ValueError(f"{name} needs a {key}.")
        parts.append(value)
    return "/" + " ".join([name, *parts])


def mask(command: str) -> str:
    return re.sub(r"(?i)^(/AdminLogin)\s+.+$", r"\1 ********", command)


# ------------------------------------------------------------------ chat relay
class RelayError(Exception):
    pass


_u32 = ctypes.WinDLL("user32", use_last_error=True)
_KEYS = {"enter": (0x0D, 0x1C), "t": (0x54, 0x14), "y": (0x59, 0x15), "/": (0xBF, 0x35), "tab": (0x09, 0x0F),
         "`": (0xC0, 0x29), "none": None}


class _Key(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("extra", ctypes.c_size_t)]


class _Input(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", _Key), ("pad", ctypes.c_byte * 32)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


_u32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_Input), ctypes.c_int]
_u32.GetForegroundWindow.restype = wintypes.HWND
for _f in ("SetForegroundWindow", "IsIconic", "IsWindowVisible"):
    getattr(_u32, _f).argtypes = [wintypes.HWND]
_u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def _send(keys: list[_Key]) -> None:
    items = (_Input * len(keys))(*[_Input(type=1, ki=k) for k in keys])
    if _u32.SendInput(len(keys), items, ctypes.sizeof(_Input)) != len(keys):
        raise RelayError("Windows blocked the keystrokes. If the game runs as administrator, run this app that way too.")


def _press(vk: int, scan: int) -> None:
    _send([_Key(vk, scan, 0, 0, 0)])
    time.sleep(0.04)
    _send([_Key(vk, scan, 2, 0, 0)])


def _type(text: str) -> None:
    raw = text.encode("utf-16-le")
    for i in range(0, len(raw), 2):
        code = int.from_bytes(raw[i:i + 2], "little")
        _send([_Key(0, code, 4, 0, 0), _Key(0, code, 6, 0, 0)])
        time.sleep(0.004)


def game_window(process_name: str) -> int | None:
    pids = {p.pid for p in winproc.find({process_name})}
    found: list[int] = []

    @_ENUM
    def visit(hwnd, _):
        pid = wintypes.DWORD()
        _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and _u32.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True

    if pids:
        _u32.EnumWindows(visit, 0)
    return found[0] if found else None


def relay(command: str, process_name: str, chat_key: str, delay_ms: int) -> None:
    """Bring the game to the front, open chat, type the command, press Enter."""
    if chat_key.lower() not in _KEYS:
        raise RelayError(f'"{chat_key}" is not a chat key this app can press. Use one of: {", ".join(_KEYS)}.')
    hwnd = game_window(process_name)
    if not hwnd:
        raise RelayError("Icarus is not running on this PC. Copy the command and paste it into the game chat.")
    if _u32.IsIconic(hwnd):
        _u32.ShowWindow(hwnd, 9)
    _u32.SetForegroundWindow(hwnd)
    delay = max(50, delay_ms) / 1000
    time.sleep(delay)

    def still_there():
        # Never type a password into some other window that took the focus.
        if _u32.GetForegroundWindow() != hwnd:
            raise RelayError("Icarus did not stay in front, so nothing more was typed.")

    still_there()
    key = _KEYS[chat_key.lower()]
    if key:
        _press(*key)
        time.sleep(delay)
    still_there()
    _type(command)
    time.sleep(delay)
    still_there()
    _press(*_KEYS["enter"])
