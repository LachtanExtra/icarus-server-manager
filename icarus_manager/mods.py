"""Pak mods in Icarus\\Content\\Paks\\mods. The server reads them only when it starts."""

from __future__ import annotations

import os
import re
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import BinaryIO, Callable

from .settings import Settings

OFF = ".disabled"
MAGIC = (0x5A6F12E1).to_bytes(4, "little")  # in the footer of every Unreal pak file
COMPANIONS = (".txt", ".sig", ".ucas", ".utoc")  # files some mods ship next to the pak, under the same name


class ModError(Exception):
    pass


@dataclass
class Mod:
    path: Path
    name: str  # without .pak
    enabled: bool
    size: int
    modified: float


def list_mods(s: Settings) -> list[Mod]:
    out = []
    if s.mods.is_dir():
        for p in s.mods.iterdir():
            m = re.fullmatch(r"(.+)\.pak(\.disabled)?", p.name, re.I)
            if m and p.is_file():
                stat = p.stat()
                out.append(Mod(p, m[1], not m[2], stat.st_size, stat.st_mtime))
    return sorted(out, key=lambda m: m.name.casefold())


def _check_name(name: str) -> str:
    if re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name != name.strip() or name.startswith("."):
        raise ModError(f"{name!r} is not a usable file name.")
    return name


@dataclass
class Source:
    """One file to install, from disk or from inside a zip."""
    name: str
    open: Callable[[], BinaryIO]

    @property
    def stem(self) -> str:
        return os.path.splitext(self.name)[0]


def read_sources(path: Path) -> list[Source]:
    """The pak files in `path`, each followed by its companion files."""
    path, kind = Path(path), Path(path).suffix.casefold()
    if kind == ".pak":
        found = [Source(p.name, lambda p=p: open(p, "rb"))
                 for p in [path] + [path.with_suffix(c) for c in COMPANIONS] if p.is_file()]
    elif kind == ".zip":
        try:
            with zipfile.ZipFile(path) as z:
                names = [i.filename for i in z.infolist() if not i.is_dir()]
        except zipfile.BadZipFile:
            raise ModError(f"{path.name} is damaged or is not a zip file.") from None

        def opener(name):
            z = zipfile.ZipFile(path)
            f = z.open(name)
            z.close()  # the open member keeps the file alive until it is closed
            return f
        found = [Source(PurePosixPath(n.replace("\\", "/")).name, lambda n=n: opener(n)) for n in names]
    elif kind in (".exmod", ".exmodz"):
        raise ModError(f"{path.name} is for Icarus Mod Manager, which turns it into a .pak file. Install that file here.")
    else:
        raise ModError(f"{path.name} is not a .pak or .zip file. Unpack other archives first.")
    paks = [f for f in found if f.name.casefold().endswith(".pak")]
    if not paks:
        raise ModError(f"There is no .pak file in {path.name}.")
    stems = {f.stem.casefold() for f in paks}
    if len(stems) != len(paks):
        raise ModError(f"{path.name} holds several versions of the same mod. Unpack it and pick one .pak file.")
    rest = [f for f in found if f.name.casefold().endswith(COMPANIONS) and f.stem.casefold() in stems]
    return [Source(_check_name(f.name), f.open) for f in paks + rest]


def existing(s: Settings, sources: list[Source]) -> list[str]:
    have = {m.name.casefold() for m in list_mods(s)}
    return [f.stem for f in sources if f.name.casefold().endswith(".pak") and f.stem.casefold() in have]


def install(s: Settings, sources: list[Source]) -> list[str]:
    """Copy everything first and check it, so a bad file changes nothing."""
    s.mods.mkdir(parents=True, exist_ok=True)
    parts: list[tuple[Path, Path]] = []
    try:
        for f in sources:
            target = s.mods / f.name
            part = target.with_name(target.name + ".part")
            parts.append((part, target))
            try:
                with f.open() as src, open(part, "wb") as dst:
                    shutil.copyfileobj(src, dst, 1 << 20)
            except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as e:
                raise ModError(f"{f.name} could not be unpacked: {e}") from e
            if target.suffix.casefold() == ".pak" and not is_pak(part):
                raise ModError(f"{f.name} is not a working Unreal pak file. Download it again.")
        for part, target in parts:
            part.replace(target)
            target.with_name(target.name + OFF).unlink(missing_ok=True)
    finally:
        for part, _ in parts:
            part.unlink(missing_ok=True)
    return [f.stem for f in sources if f.name.casefold().endswith(".pak")]


def is_pak(path: Path) -> bool:
    with open(path, "rb") as f:
        f.seek(max(0, os.path.getsize(path) - 512))
        return MAGIC in f.read()


def set_enabled(mod: Mod, on: bool) -> None:
    if on != mod.enabled:
        target = mod.path.with_name(mod.path.name[:-len(OFF)] if on else mod.path.name + OFF)
        if target.exists():
            raise ModError(f"{target.name} already exists.")
        mod.path.rename(target)


def remove(mod: Mod) -> None:
    mod.path.unlink()
    for c in COMPANIONS:
        mod.path.with_name(mod.name + c).unlink(missing_ok=True)
