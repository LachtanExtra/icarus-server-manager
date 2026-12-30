"""Reading and writing files the way Icarus (Unreal Engine 4) does.

Unreal saves text as plain ASCII when it can and as UTF-16 with a byte order
mark as soon as one character is not ASCII (a player called "NOVÁK" is
enough). Every reader and writer in this app goes through here so a file never
changes to an encoding the game does not expect.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def decode(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def encode(text: str) -> bytes:
    if text.isascii():
        return text.encode("ascii")
    return b"\xff\xfe" + text.encode("utf-16-le")


def read_text(path: Path) -> str:
    return decode(Path(path).read_bytes())


def write_bytes(path: Path, data: bytes) -> None:
    """Replace a file in one step, so a crash never leaves half a save behind."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".ism-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_text(path: Path, text: str) -> None:
    text = text.replace("\r\n", "\n").replace("\n", "\r\n")
    write_bytes(path, encode(text))
