"""ServerSettings.ini: known keys, checks, and edits that keep everything else."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import fileio

SECTION = "/Script/Icarus.DedicatedServerSettings"


@dataclass(frozen=True)
class Key:
    name: str
    kind: str  # text, secret, int, float, bool
    default: str
    label: str
    help: str


KEYS = [
    Key("JoinPassword", "secret", "", "Join password", "Players need this to connect. Empty means anyone can join."),
    Key("AdminPassword", "secret", "", "Admin password",
        "Used by /AdminLogin. If empty, any player can make themselves admin."),
    Key("MaxPlayers", "int", "8", "Max players", "The official docs say 1 to 8. Newer servers accept up to 20."),
    Key("ShutdownIfNotJoinedFor", "float", "300.000000", "Close if nobody joins (seconds)",
        "The prospect closes if nobody joins within this time. Below 0 keeps it open."),
    Key("ShutdownIfEmptyFor", "float", "300.000000", "Close when empty (seconds)",
        "Closing saves the prospect. Below 0 never closes it, so an empty world is not saved again."),
    Key("GameSaveFrequency", "float", "10.000000", "Autosave every (minutes)", "Minutes, not seconds."),
    Key("SaveGameOnExit", "bool", "True", "Save on exit",
        "Reported not to save an open prospect. Use Safe shutdown instead."),
    Key("AllowNonAdminsToLaunchProspects", "bool", "True", "Anyone can launch prospects",
        "Off: only admins can create or load one from the lobby."),
    Key("AllowNonAdminsToDeleteProspects", "bool", "False", "Anyone can delete prospects",
        "Off: only admins can delete one from the lobby."),
    Key("FiberFoliageRespawn", "bool", "True", "Fiber plants respawn", "Plants picked for fiber grow back."),
    Key("LargeStonesRespawn", "bool", "True", "Large stones respawn", "Mined large stones come back."),
    Key("ResumeProspect", "bool", "True", "Resume last prospect", "Opens the last prospect when the server starts."),
    Key("LastProspectName", "text", "", "Last prospect", "Written by the server. Used by Resume."),
    Key("LoadProspect", "text", "", "Always load prospect", "Opens this prospect on every start."),
    Key("CreateProspect", "text", "", "Create prospect",
        "Current Icarus versions ignore this and stay in the lobby. Create the world in game instead."),
    Key("SessionName", "text", "", "Session name", "Does nothing in the game today. Set the server name under Launch."),
]
BY_NAME = {k.name.lower(): k for k in KEYS}


def format_value(key: Key, value) -> str:
    """Turn a form value into what Unreal writes, or raise ValueError."""
    if key.kind == "bool":
        return "True" if value in (True, "True", "true", "1", 1) else "False"
    text = str(value).strip()
    if key.kind == "int":
        if text == "":
            return ""
        number = int(text)
        if key.name == "MaxPlayers" and not 1 <= number <= 20:
            raise ValueError("Max players must be from 1 to 20.")
        return str(number)
    if key.kind == "float":
        number = float(text or key.default)
        if number != number or number in (float("inf"), float("-inf")):
            raise ValueError(f"{key.label} must be a number.")
        if key.name == "GameSaveFrequency" and number <= 0:
            raise ValueError("Autosave must be more than 0 minutes.")
        return f"{number:.6f}"
    if any(c in text for c in '"\r\n') or "//" in text:
        raise ValueError(f'{key.label} cannot contain quotes or "//". Unreal would cut the value short.')
    return text


class ServerIni:
    """Keeps line order, comments, other sections and unknown keys as they were."""

    def __init__(self, text: str = ""):
        self.lines = text.replace("\r\n", "\n").split("\n") if text else []

    @classmethod
    def load(cls, path: Path) -> "ServerIni":
        return cls(fileio.read_text(path)) if Path(path).exists() else cls()

    def save(self, path: Path) -> None:
        fileio.write_text(path, "\n".join(self.lines).rstrip("\n") + "\n")

    def _section(self) -> tuple[int, int] | None:
        start = None
        for i, line in enumerate(self.lines):
            s = line.strip()
            if s.startswith("[") and s.endswith("]"):
                if start is not None:
                    return start, i
                if s[1:-1].strip().lower() == SECTION.lower():
                    start = i
        return None if start is None else (start, len(self.lines))

    def _find(self, name: str) -> int | None:
        """Unreal lets the last duplicate win, so that is the line to use."""
        span, found = self._section(), None
        if span:
            for i in range(span[0] + 1, span[1]):
                line = self.lines[i].strip()
                if line and line[0] not in ";#" and "=" in line:
                    if line.split("=", 1)[0].strip().lower() == name.lower():
                        found = i
        return found

    def get(self, name: str, default: str | None = None) -> str:
        i = self._find(name)
        if i is None:
            if default is not None:
                return default
            key = BY_NAME.get(name.lower())
            return key.default if key else ""
        value = self.lines[i].split("=", 1)[1].strip()
        if len(value) >= 2 and value[0] == value[-1] == '"':
            value = value[1:-1]
        return value

    def get_bool(self, name: str) -> bool:
        return self.get(name).strip().lower() in ("true", "1", "yes", "on")

    def set(self, name: str, value: str) -> None:
        i = self._find(name)
        if i is not None:
            self.lines[i] = f"{name}={value}"
            return
        span = self._section()
        if span is None:
            if self.lines and self.lines[-1].strip():
                self.lines.append("")
            self.lines += [f"[{SECTION}]", f"{name}={value}"]
            return
        at = span[1]
        while at > span[0] + 1 and not self.lines[at - 1].strip():
            at -= 1
        self.lines.insert(at, f"{name}={value}")

    def warnings(self) -> list[str]:
        out = []
        if not self.get("AdminPassword"):
            out.append("The admin password is empty, so any player can become admin.")
        try:
            if float(self.get("ShutdownIfEmptyFor") or 300) < 0:
                out.append("The prospect never closes when empty. Anything since the last autosave is lost if the "
                           "server stops, so send /ReturnToLobby first.")
        except ValueError:
            out.append("ShutdownIfEmptyFor is not a number.")
        if self.get("CreateProspect"):
            out.append("CreateProspect is set, but current Icarus versions ignore it and stay in the lobby.")
        return out
