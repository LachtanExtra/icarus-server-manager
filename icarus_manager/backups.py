"""Zip archives of prospects, server config, and the admin and ban lists."""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import fileio, prospects
from .settings import Settings

_NAME = re.compile(r"icarus_(\d{8}-\d{6})(?:-\d+)?_([a-z-]+)\.zip$")


@dataclass
class Archive:
    path: Path
    created: datetime
    reason: str
    size: int
    prospects: list[str]


def _config_files(s: Settings) -> list[tuple[str, Path]]:
    return [("config/ServerSettings.ini", s.ini_file), ("lists/AdminWhitelist.txt", s.admin_file),
            ("lists/PlayerBanList.txt", s.ban_file), ("playerdata/Accolades.json", s.player_data / "Accolades.json")]


def create(s: Settings, reason: str = "manual") -> Path | None:
    """Make an archive. Returns None when there is nothing to back up yet."""
    files = [(f"prospects/{p.name}", p) for p in sorted(s.prospects.glob("*.json"))] if s.prospects.is_dir() else []
    files += [(name, p) for name, p in _config_files(s) if p.is_file()]
    if not files:
        return None
    s.backups.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target, n = s.backups / f"icarus_{stamp}_{reason}.zip", 1
    while target.exists():
        n += 1
        target = s.backups / f"icarus_{stamp}-{n}_{reason}.zip"
    part = target.with_suffix(".part")
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            for name, path in files:
                z.writestr(name, path.read_bytes())
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)
    if reason == "auto":
        prune(s)
    return target


def list_archives(s: Settings) -> list[Archive]:
    out = []
    if not s.backups.is_dir():
        return out
    for path in s.backups.glob("icarus_*.zip"):
        m = _NAME.match(path.name)
        if not m:
            continue
        try:
            with zipfile.ZipFile(path) as z:
                names = [n[len("prospects/"):-len(".json")] for n in z.namelist()
                         if n.startswith("prospects/") and n.endswith(".json")]
            out.append(Archive(path, datetime.strptime(m[1], "%Y%m%d-%H%M%S"), m[2], path.stat().st_size, names))
        except (OSError, zipfile.BadZipFile):
            continue
    return sorted(out, key=lambda a: a.path.name, reverse=True)


def prune(s: Settings) -> None:
    """Only automatic archives are ever removed. Manual ones stay."""
    autos = [a for a in list_archives(s) if a.reason == "auto"]
    for old in autos[max(1, s.auto_backup_keep):]:
        old.path.unlink(missing_ok=True)


def restore_prospect(s: Settings, archive: Path, name: str) -> Path:
    with zipfile.ZipFile(archive) as z:
        data = z.read(f"prospects/{name}.json")
    target = s.prospects / f"{prospects.check_name(name)}.json"
    create(s, "pre-restore")
    fileio.write_bytes(target, data)
    return target


def restore_config(s: Settings, archive: Path) -> list[str]:
    create(s, "pre-restore")
    done = []
    with zipfile.ZipFile(archive) as z:
        present = set(z.namelist())
        for name, path in _config_files(s):
            if name in present:
                fileio.write_bytes(path, z.read(name))
                done.append(path.name)
    return done


def restore_file(s: Settings, source: Path, prospect: Path) -> None:
    """Restore one of the game's own .backup copies over a prospect."""
    data = Path(source).read_bytes()
    create(s, "pre-restore")
    fileio.write_bytes(prospect, data)
