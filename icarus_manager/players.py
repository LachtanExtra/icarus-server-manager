"""Prospectors: who has played, who is admin or banned, and character files.

Characters are not on the server. Icarus keeps them on each player's own PC in
%LOCALAPPDATA%\\Icarus\\Saved\\PlayerData\\<SteamID>. The server only knows the
members recorded in each prospect, plus two text files in its Saved folder.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import fileio
from .prospects import Prospect

STEAM_ID = re.compile(r"(?<!\d)7656119\d{10}(?!\d)")
CURRENCIES = {"Credits": "Ren", "Exotic1": "Exotics", "Exotic_Red": "Red exotics", "Exotic_Uranium": "Uranium rods",
              "Refund": "Respec points", "Biomass": "Legendary biomass", "Licence": "Legendary licences",
              "Biomass_Converter": "Flux"}


@dataclass
class Prospector:
    steam_id: str
    account: str = ""  # the Steam name, if it is known
    characters: list[str] = field(default_factory=list)
    prospects: list[str] = field(default_factory=list)
    last_seen: float = 0.0
    online: bool = False
    admin: bool = False
    banned: bool = False

    @property
    def label(self) -> str:
        return self.account or ", ".join(self.characters) or self.steam_id


PROFILE = "https://steamcommunity.com/profiles/{}?xml=1"  # public, needs no key
_names: dict[str, tuple[str, float]] = {}


def parse_profile(text: str) -> str:
    m = re.search(r"<steamID>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</steamID>", text, re.S)
    return m[1].strip() if m else ""


def known_names() -> dict[str, str]:
    return {i: name for i, (name, _) in _names.items() if name}


def look_up_names(steam_ids: list[str]) -> bool:
    """Ask Steam for names not asked for lately. True if anything new was learned."""
    now, before = time.time(), known_names()
    wanted = [i for i in dict.fromkeys(steam_ids) if STEAM_ID.fullmatch(i) and
              now - _names.get(i, ("", 0.0))[1] > (3600 if i in before else 300)]

    def ask(steam_id):
        try:
            with urllib.request.urlopen(PROFILE.format(steam_id), timeout=8) as r:
                name = parse_profile(r.read(200_000).decode("utf-8", "replace"))
        except (OSError, ValueError):
            name = ""
        _names[steam_id] = (name or before.get(steam_id, ""), now)
    if wanted:
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(ask, wanted))
    return known_names() != before


def roster(worlds: list[Prospect], admins: list[str], bans: list[str], online: list[str],
           steam_names: dict[str, str] | None = None) -> list[Prospector]:
    people: dict[str, Prospector] = {}
    for w in worlds:  # newest first, so the first name found is the current one
        for m in w.members:
            if not m.steam_id:
                continue
            p = people.setdefault(m.steam_id, Prospector(m.steam_id))
            p.account = p.account or m.account
            if m.character and m.character not in p.characters:
                p.characters.append(m.character)
            if w.name not in p.prospects:
                p.prospects.append(w.name)
            p.last_seen = max(p.last_seen, w.modified)
    admin_ids = {i for line in admins for i in STEAM_ID.findall(line)}
    ban_ids = {i for line in bans for i in STEAM_ID.findall(line)}
    for sid in admin_ids | ban_ids:
        people.setdefault(sid, Prospector(sid))
    left = {n.casefold() for n in online if n}
    for p in people.values():
        # Dedicated servers write the character name into AccountName, so a
        # name that matches a character is not a Steam name.
        recorded = "" if p.account.casefold() in {c.casefold() for c in p.characters} else p.account
        p.account = (steam_names or {}).get(p.steam_id) or recorded
        p.admin, p.banned = p.steam_id in admin_ids, p.steam_id in ban_ids
        names = {n.casefold() for n in [p.account, *p.characters] if n}
        if names & left:
            p.online = True
            left -= names
    out = list(people.values())
    # Someone who just joined for the first time is not in a prospect file yet.
    out += [Prospector("", account=n, online=True) for n in online if n and n.casefold() in left]
    return sorted(out, key=lambda p: (not p.online, -p.last_seen, p.label.casefold()))


def read_list(path: Path) -> list[str]:
    if not Path(path).exists():
        return []
    return [line.strip() for line in fileio.read_text(path).splitlines() if line.strip()]


def write_list(path: Path, lines: list[str]) -> None:
    fileio.write_text(path, "\n".join(lines) + ("\n" if lines else ""))


def set_admin(path: Path, steam_id: str, admin: bool) -> None:
    if not STEAM_ID.fullmatch(steam_id):
        raise ValueError("A SteamID64 has 17 digits and starts with 7656119.")
    lines = [x for x in read_list(path) if steam_id not in STEAM_ID.findall(x)]
    write_list(path, lines + [steam_id] if admin else lines)


def remove_ban(path: Path, steam_id: str) -> bool:
    lines = read_list(path)
    kept = [x for x in lines if steam_id not in STEAM_ID.findall(x)]
    if len(kept) != len(lines):
        write_list(path, kept)
    return len(kept) != len(lines)


# ------------------------------------------------------------- character files
def default_player_folders() -> list[Path]:
    base = Path(os.environ.get("LOCALAPPDATA", "")) / "Icarus" / "Saved" / "PlayerData"
    return sorted(p for p in base.iterdir() if (p / "Characters.json").exists()) if base.is_dir() else []


class CharacterFile:
    """Characters.json (a list of JSON texts inside JSON) and Profile.json."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.path = self.folder / "Characters.json"
        self.profile_path = self.folder / "Profile.json"
        if not self.path.exists():
            raise ValueError("That folder has no Characters.json.")
        outer = json.loads(fileio.read_text(self.path))
        entries = outer.get("Characters.json") if isinstance(outer, dict) else None
        if not isinstance(entries, list):
            raise ValueError("Characters.json has a layout this app does not know, so it was not opened.")
        self.characters = [json.loads(text) for text in entries]
        self.profile = json.loads(fileio.read_text(self.profile_path)) if self.profile_path.exists() else None

    def currencies(self) -> dict[str, int]:
        out = {k: 0 for k in CURRENCIES}
        for row in (self.profile or {}).get("MetaResources") or []:
            out[row["MetaRow"]] = int(row["Count"])
        return out

    def set_currency(self, name: str, count: int) -> None:
        if self.profile is None:
            raise ValueError("Profile.json is missing.")
        rows = self.profile.setdefault("MetaResources", [])
        row = next((r for r in rows if r["MetaRow"] == name), None)
        if row:
            row["Count"] = count
        elif count:
            rows.append({"MetaRow": name, "Count": count})

    def save(self) -> Path:
        """Copy both files to a dated folder, then write the changes."""
        keep = self.folder / "ManagerBackups" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        keep.mkdir(parents=True)
        for path in (self.path, self.profile_path):
            if path.exists():
                shutil.copy2(path, keep / path.name)
        dump = lambda v: json.dumps(v, indent="\t", ensure_ascii=False)
        inner = [dump(c).replace("\n", "\r\n") for c in self.characters]
        fileio.write_text(self.path, dump({"Characters.json": inner}))
        if self.profile is not None:
            fileio.write_text(self.profile_path, dump(self.profile))
        return keep
