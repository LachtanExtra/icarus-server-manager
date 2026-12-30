"""Builds prospect files byte by byte from the Unreal 4 tagged property layout.

Deliberately does not use the app's own writer, so a shared mistake cannot
make a test pass.
"""

import base64
import hashlib
import json
import struct
import subprocess
import zlib
from pathlib import Path

ME = "76561198000000001"
FRIEND = "76561198000000002"
CSC = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")


def s(text):
    if not text:
        return struct.pack("<i", 0)
    try:
        raw = text.encode("ascii") + b"\0"
        return struct.pack("<i", len(raw)) + raw
    except UnicodeEncodeError:
        raw = text.encode("utf-16-le") + b"\0\0"
        return struct.pack("<i", -(len(raw) // 2)) + raw


def tag(name, kind, payload, extra=b"", guid=False):
    return (s(name) + s(kind) + struct.pack("<ii", len(payload), 0) + extra
            + (b"\1" + b"G" * 16 if guid else b"\0") + payload)


def struct_tag(name, kind, inner):
    return tag(name, "StructProperty", inner + s("None"), s(kind) + b"\0" * 16)


def blob(name, difficulty="Medium", hardcore=False, drop=12, noise=b"\x07\x00\xffWORLD\x00" * 400):
    recorders = tag("StateRecorderBlobs", "ArrayProperty", struct.pack("<i", 1) + noise, s("StructProperty"))
    members = tag("AssociatedMembers", "ArrayProperty", struct.pack("<i", 0) + b"MEMBERS", s("StructProperty"))
    info = (tag("ProspectID", "StrProperty", s(name)) + tag("ProspectDTKey", "NameProperty", s("Outpost006_Olympus"))
            + tag("ExpireTime", "Int64Property", struct.pack("<q", -1)) + members
            + tag("Difficulty", "EnumProperty", s(f"EMissionDifficulty::{difficulty}"), s("EMissionDifficulty"))
            + tag("NoRespawns", "BoolProperty", b"", b"\1" if hardcore else b"\0")
            + tag("SelectedDropPoint", "IntProperty", struct.pack("<i", drop), guid=True))
    return (recorders + struct_tag("ProspectInfo", "ProspectInfo", info)
            + tag("LobbyPrivacy", "EnumProperty", s("ELobbyPrivacy::FriendsOnly"), s("ELobbyPrivacy"))
            + tag("Lookup", "MapProperty", struct.pack("<ii", 0, 0), s("IntProperty") + s("StrProperty")) + s("None"))


def document(name, members=None, **kw):
    data = blob(name, **kw)
    packed = zlib.compress(data)
    people = members if members is not None else [("RANGER", "RANGER", FRIEND, 0), ("pilot", "JANA NOVÁK", ME, 1)]
    return {
        "ProspectInfo": {
            "ProspectID": name, "ClaimedAccountID": FRIEND, "ClaimedAccountCharacter": 0,
            "ProspectDTKey": "Outpost006_Olympus", "FactionMissionDTKey": "", "LobbyName": "", "ExpireTime": -1,
            "ProspectState": "Active",
            "AssociatedMembers": [
                {"AccountName": a, "CharacterName": c, "UserID": i, "ChrSlot": n, "Experience": 1200,
                 "Status": "Prospect_Conifer", "Settled": False, "IsCurrentlyPlaying": False} for a, c, i, n in people],
            "Cost": 0, "Reward": 0, "Difficulty": kw.get("difficulty", "Medium"), "Insurance": False,
            "NoRespawns": kw.get("hardcore", False), "ElapsedTime": 5810, "SelectedDropPoint": kw.get("drop", 12),
            "CustomSettings": [{"SettingRowName": "SettingsVersion", "SettingValue": 1}]},
        "ProspectBlob": {"Key": f"PlayerData/DedicatedServer/Prospects/{name}", "Hash": hashlib.sha1(data).hexdigest(),
                         "TotalLength": len(packed), "DataLength": len(packed), "UncompressedLength": len(data),
                         "BinaryBlob": base64.b64encode(packed).decode()}}


def write_prospect(folder, name, **kw):
    folder.mkdir(parents=True, exist_ok=True)
    text = json.dumps(document(name, **kw), indent="\t", ensure_ascii=False).replace("\n", "\r\n")
    path = folder / f"{name}.json"
    path.write_bytes(text.encode("ascii") if text.isascii() else b"\xff\xfe" + text.encode("utf-16-le"))
    return path


def build_fake_server(root):
    """Compile the stand-in server into a folder laid out like a real install."""
    exe = root / "Icarus" / "Binaries" / "Win64" / "IcarusServer-Win64-Shipping.exe"
    exe.parent.mkdir(parents=True, exist_ok=True)
    (root / "fake_root").touch()
    source = Path(__file__).with_name("fake_server.cs")
    subprocess.run([str(CSC), "/nologo", "/target:winexe", f"/out:{exe}", str(source)], check=True, capture_output=True)
    return exe
