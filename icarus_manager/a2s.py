"""Steam server queries (A2S). This is how the app sees who is online."""

from __future__ import annotations

import re
import socket
import struct
import time
from dataclasses import dataclass, field

HEADER = b"\xff\xff\xff\xff"


@dataclass
class ServerInfo:
    name: str = ""
    map: str = ""
    players: int = 0
    max_players: int = 0
    password: bool = False
    version: str = ""
    keywords: str = ""
    ping_ms: int = 0
    player_names: list[str] = field(default_factory=list)
    player_seconds: list[float] = field(default_factory=list)

    @property
    def session(self) -> str:
        """What Icarus says it is doing: "Lobby", "_<prospect name>", or ""."""
        m = re.search(r"(?:^|,)P_s:([^,]*)", self.keywords)
        return m[1] if m else ""

    @property
    def unnamed(self) -> bool:
        """Without -SteamServerName, Icarus lists the server under its Steam ID."""
        return bool(re.fullmatch(r"\d{17}", self.name))


def _cstring(data: bytes, pos: int) -> tuple[str, int]:
    end = data.index(b"\0", pos)
    return data[pos:end].decode("utf-8", "replace"), end + 1


def _keywords(data: bytes, pos: int) -> str:
    """The optional tail: port, Steam ID and spectator fields come first."""
    if pos >= len(data) or not data[pos] & 0x20:
        return ""
    flags = data[pos]
    pos += 1 + (2 if flags & 0x80 else 0) + (8 if flags & 0x10 else 0)
    if flags & 0x40:
        _, pos = _cstring(data, pos + 2)
    return _cstring(data, pos)[0]


def _receive(sock: socket.socket) -> bytes:
    data = sock.recv(65535)
    if data[:4] == HEADER:
        return data[4:]
    if data[:4] != b"\xfe\xff\xff\xff":
        raise ValueError("Unexpected reply")
    parts, total, first_id = {}, 1, data[4:8]
    while True:  # split reply: id, total, number, max size, then the payload
        if data[4:8] == first_id:
            total, number = data[8], data[9]
            parts[number] = data[12:]
        if len(parts) >= total:
            break
        data = sock.recv(65535)
    return b"".join(parts[i] for i in sorted(parts))[4:]


def _request(sock: socket.socket, payload: bytes, challenge_suffix: bytes = b"") -> bytes:
    sock.send(HEADER + payload + challenge_suffix)
    reply = _receive(sock)
    for _ in range(3):
        if reply[:1] != b"A":
            return reply
        sock.send(HEADER + payload + reply[1:5])
        reply = _receive(sock)
    raise ValueError("The server kept asking for a new challenge")


def query(host: str, port: int, timeout: float = 1.5) -> ServerInfo | None:
    """Ask a server for its status. None means it did not answer."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout)
            sock.connect((host, port))
            started = time.perf_counter()
            data = _request(sock, b"TSource Engine Query\0")
            if data[:1] != b"I":
                return None
            info = ServerInfo(ping_ms=round((time.perf_counter() - started) * 1000))
            pos = 2
            info.name, pos = _cstring(data, pos)
            info.map, pos = _cstring(data, pos)
            _, pos = _cstring(data, pos)
            _, pos = _cstring(data, pos)
            info.players, info.max_players = data[pos + 2], data[pos + 3]
            info.password = bool(data[pos + 7])
            info.version, pos = _cstring(data, pos + 9)
            info.keywords = _keywords(data, pos)
            try:
                reply = _request(sock, b"U", b"\xff\xff\xff\xff")
                pos = 2
                for _ in range(reply[1] if reply[:1] == b"D" else 0):
                    name, pos = _cstring(reply, pos + 1)
                    _score, seconds = struct.unpack_from("<if", reply, pos)
                    pos += 8
                    info.player_names.append(name)
                    info.player_seconds.append(seconds)
            except (OSError, ValueError, IndexError, struct.error):
                pass  # the player list is a bonus; the status above still counts
            return info
    except (OSError, ValueError, IndexError):
        return None
