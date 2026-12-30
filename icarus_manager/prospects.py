"""Prospect (world) files: read, edit, rename, copy, import, restore.

A prospect is a JSON file with two parts. "ProspectInfo" is a readable header.
"ProspectBlob" is the world itself: Unreal tagged properties, zlib-compressed,
base64-encoded, and protected by a SHA-1 hash. The header is repeated inside
the blob, and the two must agree. Editing only the JSON is what corrupts saves.

Edits here patch single values inside the blob and leave every other byte as
the game wrote it. The result is decoded and compared before it replaces the
original, and anything unexpected stops the edit with the file untouched.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
import struct
import zlib
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from . import catalog, fileio

PRIVACY = ["FriendsOnly", "Private"]
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


class ProspectError(Exception):
    pass


# ---------------------------------------------------------------- Unreal tags
def _read_fstring(data: bytes, pos: int) -> tuple[str, int]:
    (length,) = struct.unpack_from("<i", data, pos)
    pos += 4
    if length == 0:
        return "", pos
    size = length if length > 0 else -length * 2
    raw = data[pos:pos + size]
    if len(raw) != size:
        raise ProspectError("The world data ends in the middle of a value.")
    text = raw[:-1].decode("latin-1") if length > 0 else raw[:-2].decode("utf-16-le")
    return text, pos + size


def _fstring(text: str) -> bytes:
    if text == "":
        return struct.pack("<i", 0)
    if text.isascii():
        raw = text.encode("ascii") + b"\0"
        return struct.pack("<i", len(raw)) + raw
    raw = text.encode("utf-16-le") + b"\0\0"
    return struct.pack("<i", -(len(raw) // 2)) + raw


@dataclass
class Tag:
    name: str
    type: str
    size_at: int   # offset of the int32 payload size
    bool_at: int   # offset of a BoolProperty's value byte
    start: int     # payload start
    end: int       # payload end


def _read_tags(data: bytes, pos: int, end: int) -> list[Tag]:
    tags = []
    while pos < end:
        name, pos = _read_fstring(data, pos)
        if name == "None":
            return tags
        kind, pos = _read_fstring(data, pos)
        size_at = pos
        size, _index = struct.unpack_from("<ii", data, pos)
        pos += 8
        bool_at = -1
        if kind == "StructProperty":
            _, pos = _read_fstring(data, pos)
            pos += 16
        elif kind == "BoolProperty":
            bool_at = pos
            pos += 1
        elif kind in ("ByteProperty", "EnumProperty", "ArrayProperty", "SetProperty"):
            _, pos = _read_fstring(data, pos)
        elif kind == "MapProperty":
            _, pos = _read_fstring(data, pos)
            _, pos = _read_fstring(data, pos)
        pos += 17 if data[pos] else 1  # optional property GUID
        if size < 0 or pos + size > end:
            raise ProspectError(f"The world data has an impossible size for {name}.")
        tags.append(Tag(name, kind, size_at, bool_at, pos, pos + size))
        pos += size
    raise ProspectError("The world data has no end marker.")


def _patch(data: bytes, field_name: str, value, parent: str | None) -> bytes:
    """Replace one property value and correct the sizes around it."""
    tags = _read_tags(data, 0, len(data))
    outer = None
    if parent:
        outer = next((t for t in tags if t.name == parent and t.type == "StructProperty"), None)
        if outer is None:
            raise ProspectError(f"{parent} was not found in the world data.")
        tags = _read_tags(data, outer.start, outer.end)
    tag = next((t for t in tags if t.name == field_name), None)
    if tag is None:
        raise ProspectError(f"{field_name} was not found in the world data.")

    if tag.type == "BoolProperty":
        return data[:tag.bool_at] + (b"\1" if value else b"\0") + data[tag.bool_at + 1:]
    if tag.type == "IntProperty":
        payload = struct.pack("<i", int(value))
    elif tag.type == "StrProperty":
        payload = _fstring(str(value))
    elif tag.type == "EnumProperty":
        old, _ = _read_fstring(data, tag.start)
        prefix = old.rsplit("::", 1)[0] + "::" if "::" in old else ""
        payload = _fstring(prefix + str(value))
    else:
        raise ProspectError(f"{field_name} has an unexpected type ({tag.type}).")

    out = bytearray(data)
    out[tag.start:tag.end] = payload
    grow = len(payload) - (tag.end - tag.start)
    struct.pack_into("<i", out, tag.size_at, len(payload))
    if outer:
        struct.pack_into("<i", out, outer.size_at, outer.end - outer.start + grow)
    return bytes(out)


def _value(data: bytes, tag: Tag):
    if tag.type == "BoolProperty":
        return bool(data[tag.bool_at])
    if tag.type == "IntProperty":
        return struct.unpack_from("<i", data, tag.start)[0]
    if tag.type in ("StrProperty", "NameProperty", "EnumProperty"):
        text = _read_fstring(data, tag.start)[0]
        return text.rsplit("::", 1)[-1] if tag.type == "EnumProperty" else text
    return None


def blob_values(data: bytes) -> dict:
    """The simple values held in the blob, header fields included."""
    out = {}
    for tag in _read_tags(data, 0, len(data)):
        if tag.name == "ProspectInfo" and tag.type == "StructProperty":
            for inner in _read_tags(data, tag.start, tag.end):
                out[inner.name] = _value(data, inner)
        elif tag.type in ("EnumProperty", "BoolProperty", "IntProperty", "StrProperty"):
            out.setdefault(tag.name, _value(data, tag))
    return out


# ------------------------------------------------------------- whole documents
def load_document(path: Path) -> dict:
    try:
        doc = json.loads(fileio.read_text(path))
    except (ValueError, UnicodeError) as e:
        raise ProspectError(f"{Path(path).name} is not a readable prospect file.") from e
    if not isinstance(doc, dict) or not isinstance(doc.get("ProspectInfo"), dict) \
            or not isinstance(doc.get("ProspectBlob"), dict):
        raise ProspectError(f"{Path(path).name} is not an Icarus prospect file.")
    return doc


def unpack_blob(doc: dict) -> bytes:
    blob = doc["ProspectBlob"]
    try:
        data = zlib.decompress(base64.b64decode(blob["BinaryBlob"]))
    except (KeyError, ValueError, zlib.error) as e:
        raise ProspectError("The world data in this file is damaged.") from e
    stored = str(blob.get("Hash", "")).lower()
    if stored and stored != hashlib.sha1(data).hexdigest():
        raise ProspectError("The world data does not match its checksum. The file is damaged or was edited by hand.")
    return data


def pack_blob(doc: dict, data: bytes) -> None:
    packed = zlib.compress(data)
    doc["ProspectBlob"].update(
        Hash=hashlib.sha1(data).hexdigest(),
        TotalLength=len(packed),
        DataLength=len(packed),
        UncompressedLength=len(data),
        BinaryBlob=base64.b64encode(packed).decode("ascii"),
    )


def dump_document(doc: dict) -> str:
    return json.dumps(doc, indent="\t", ensure_ascii=False)


@dataclass
class Member:
    account: str
    character: str
    steam_id: str
    slot: int
    experience: int
    status: str
    playing: bool


@dataclass
class Prospect:
    path: Path
    name: str
    type_id: str = ""
    mission: str = ""
    difficulty: str = ""
    hardcore: bool = False
    state: str = ""
    elapsed: int = 0
    drop_point: int = 0
    members: list[Member] = field(default_factory=list)
    size: int = 0
    modified: float = 0.0
    error: str = ""

    @property
    def type_name(self) -> str:
        return catalog.display_name(self.mission or self.type_id)

    @property
    def saved_at(self) -> str:
        return datetime.fromtimestamp(self.modified).strftime("%Y-%m-%d %H:%M") if self.modified else "-"


def read_prospect(path: Path) -> Prospect:
    """Read the header. Unchanged files are not parsed twice; worlds run to several MB."""
    path = Path(path)
    stat = path.stat()
    return _read_prospect(path, stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=256)
def _read_prospect(path: Path, _mtime_ns: int, _size: int) -> Prospect:
    stat = path.stat()
    p = Prospect(path, path.stem, size=stat.st_size, modified=stat.st_mtime)
    try:
        info = load_document(path)["ProspectInfo"]
        p.type_id = str(info.get("ProspectDTKey") or "")
        p.mission = str(info.get("FactionMissionDTKey") or "")
        p.difficulty = str(info.get("Difficulty") or "")
        p.hardcore = bool(info.get("NoRespawns"))
        p.state = str(info.get("ProspectState") or "")
        p.elapsed = int(info.get("ElapsedTime") or 0)
        p.drop_point = int(info.get("SelectedDropPoint") or 0)
        for m in info.get("AssociatedMembers") or []:
            p.members.append(Member(str(m.get("AccountName") or ""), str(m.get("CharacterName") or ""),
                                    str(m.get("UserID") or ""), int(m.get("ChrSlot") or 0),
                                    int(m.get("Experience") or 0), str(m.get("Status") or ""),
                                    bool(m.get("IsCurrentlyPlaying"))))
        inner = str(info.get("ProspectID") or "")
        if inner and inner != path.stem:
            p.error = f'File name does not match the name inside ("{inner}"). The game may refuse to load it.'
    except (ProspectError, TypeError, ValueError, AttributeError) as e:
        p.error = str(e)
    return p


def list_prospects(folder: Path) -> list[Prospect]:
    folder = Path(folder)
    if not folder.is_dir():
        return []
    out = []
    for path in folder.glob("*.json"):
        try:
            out.append(read_prospect(path))
        except OSError:
            continue  # the game replaced the file while it was being listed
    return sorted(out, key=lambda p: -p.modified)


def check_name(name: str, folder: Path | None = None, new_world: bool = False) -> str:
    name = name.strip()
    if not name:
        raise ProspectError("Enter a prospect name.")
    if new_world and not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ProspectError("Use letters, numbers, - and _ only. The server splits the create command at spaces.")
    if re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name.endswith("."):
        raise ProspectError("The name has a character Windows cannot use in a file name.")
    if name.split(".")[0].lower() in _RESERVED:
        raise ProspectError(f"{name} is a reserved Windows name.")
    if len(name) > 100:
        raise ProspectError("Use a name of 100 characters or fewer.")
    if folder and (Path(folder) / f"{name}.json").exists():
        raise ProspectError(f"A prospect called {name} already exists.")
    return name


def _edited(path: Path, *, name=None, difficulty=None, hardcore=None, drop_point=None, privacy=None) -> str:
    doc = load_document(path)
    data = unpack_blob(doc)
    before = blob_values(data)
    info, expected = doc["ProspectInfo"], dict(before)

    changes = [("ProspectID", name, "ProspectInfo"), ("Difficulty", difficulty, "ProspectInfo"),
               ("NoRespawns", hardcore, "ProspectInfo"), ("SelectedDropPoint", drop_point, "ProspectInfo"),
               ("LobbyPrivacy", privacy, None)]
    for key, value, parent in changes:
        if value is None or before.get(key) == value:
            continue
        data = _patch(data, key, value, parent)
        expected[key] = value
    for key, value, parent in changes:
        if value is not None and parent:
            info[key] = value
    pack_blob(doc, data)
    text = dump_document(doc)

    check = json.loads(text)
    if blob_values(unpack_blob(check)) != expected:
        raise ProspectError("The edited world did not read back correctly, so nothing was changed.")
    return text


def edit_prospect(path: Path, **changes) -> None:
    fileio.write_text(path, _edited(path, **changes))


def rename_prospect(path: Path, new_name: str) -> Path:
    path = Path(path)
    new_name = check_name(new_name)
    target = path.with_name(f"{new_name}.json")
    if target.exists() and not target.samefile(path):
        raise ProspectError(f"A prospect called {new_name} already exists.")
    text = _edited(path, name=new_name)
    fileio.write_text(target, text)
    if target.name.lower() != path.name.lower():
        path.unlink()
    elif target.name != path.name:
        path.rename(target)
    return target


def duplicate_prospect(path: Path, new_name: str) -> Path:
    path = Path(path)
    new_name = check_name(new_name, path.parent)
    target = path.with_name(f"{new_name}.json")
    fileio.write_text(target, _edited(path, name=new_name))
    return target


def import_prospect(source: Path, folder: Path, overwrite: bool = False) -> Path:
    """Copy a prospect in under the name stored inside it."""
    source, folder = Path(source), Path(folder)
    doc = load_document(source)
    unpack_blob(doc)
    name = check_name(str(doc["ProspectInfo"].get("ProspectID") or source.stem))
    target = folder / f"{name}.json"
    if target.exists() and not overwrite:
        raise FileExistsError(name)
    folder.mkdir(parents=True, exist_ok=True)
    fileio.write_bytes(target, source.read_bytes())
    return target


def export_prospect(path: Path, folder: Path) -> Path:
    target = Path(folder) / Path(path).name
    if target.exists():
        raise ProspectError(f"{target.name} already exists in that folder.")
    shutil.copy2(path, target)
    return target


def game_backups(path: Path) -> list[Path]:
    """Older copies the game keeps: NAME.json.backup, .backup_1 and so on."""
    path = Path(path)
    prefix = path.name + ".backup"
    found = [p for p in path.parent.iterdir() if p.name.startswith(prefix)] if path.parent.is_dir() else []
    return sorted(found, key=lambda p: -p.stat().st_mtime)
