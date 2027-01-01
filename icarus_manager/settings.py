"""The manager's own settings. Nothing about the server is hardcoded elsewhere."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from . import fileio

SETTINGS_FILE = "icarus_manager_settings.json"


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def settings_path() -> Path:
    """Beside the exe, or in LOCALAPPDATA when that folder is read-only."""
    override = os.environ.get("ICARUS_MANAGER_SETTINGS")
    if override:
        return Path(override)
    beside = app_dir() / SETTINGS_FILE
    if beside.exists() or os.access(app_dir(), os.W_OK):
        return beside
    return Path(os.environ.get("LOCALAPPDATA", str(app_dir()))) / "IcarusServerManager" / SETTINGS_FILE


@dataclass
class Settings:
    # Paths. An empty value means "work it out from the server folder".
    server_dir: str = r"D:\Icarus"
    config_dir: str = ""  # D:\Icarus\Icarus\Saved\Config\WindowsServer with the folder above
    saved_dir: str = ""
    backup_dir: str = ""
    steamcmd_path: str = r"D:\SteamCMD\steamcmd.exe"
    server_exe: str = "IcarusServer.exe"
    server_process: str = "IcarusServer-Win64-Shipping.exe"

    # Steam
    app_id: int = 2089300
    beta_branch: str = ""
    beta_password: str = ""
    validate_on_update: bool = True
    backup_before_update: bool = True

    # Launch parameters
    server_name: str = ""
    port: int = 17777
    query_port: int = 27015
    multihome: str = ""
    user_dir: str = ""
    saved_dir_suffix: str = ""
    log_window: bool = True
    log_file: str = ""
    abs_log: str = ""
    extra_args: str = ""

    # What to open on the next launch: config, resume, load, lobby
    boot_mode: str = "config"
    boot_prospect: str = ""

    # Automation
    check_updates: bool = True
    update_before_launch: bool = False
    backup_before_launch: bool = True
    auto_restart: bool = False
    auto_restart_limit: int = 3
    daily_restart: bool = False
    daily_restart_time: str = "05:00"
    daily_restart_hours: int = 4
    daily_restart_update: bool = True
    auto_backup: bool = True
    auto_backup_minutes: int = 60
    auto_backup_keep: int = 24
    close_wait_minutes: int = 30
    close_grace_seconds: int = 20

    # Monitoring
    query_host: str = "127.0.0.1"
    poll_seconds: int = 5
    steam_names: bool = True
    log_lines: int = 2000
    lobby_pattern: str = r"LoadMap:.*DedicatedServerEntry"
    map_pattern: str = r"LoadMap:\s*(?:/[^/\s?]+)*/([^/\s?.]+)"
    join_pattern: str = r"Join succeeded:\s*(.+?)\s*$"

    # Windows notifications
    notify_server: bool = True
    notify_players: bool = True
    notify_problems: bool = True
    notify_updates: bool = True
    memory_alert_gb: int = 12

    # Command uplink
    relay_process: str = "Icarus-Win64-Shipping.exe"
    relay_chat_key: str = "Enter"
    relay_delay_ms: int = 250

    # Interface
    accent: str = "#F2A51E"

    path: Path = field(default_factory=settings_path, repr=False, compare=False)

    # ---- derived paths -------------------------------------------------
    @property
    def root(self) -> Path:
        return Path(self.server_dir)

    @property
    def saved(self) -> Path:
        if self.saved_dir.strip():
            return Path(self.saved_dir)
        name = "Saved" + (f"_{self.saved_dir_suffix}" if self.saved_dir_suffix else "")
        if self.user_dir.strip():
            base = Path(self.user_dir)
            return (base if base.is_absolute() else self.root / base) / name
        return self.root / "Icarus" / name

    @property
    def config(self) -> Path:
        return Path(self.config_dir) if self.config_dir.strip() else self.saved / "Config" / "WindowsServer"

    @property
    def ini_file(self) -> Path:
        return self.config / "ServerSettings.ini"

    @property
    def mods(self) -> Path:
        return self.root / "Icarus" / "Content" / "Paks" / "mods"

    @property
    def player_data(self) -> Path:
        return self.saved / "PlayerData" / "DedicatedServer"

    @property
    def prospects(self) -> Path:
        return self.player_data / "Prospects"

    @property
    def admin_file(self) -> Path:
        return self.saved / "AdminWhitelist.txt"

    @property
    def ban_file(self) -> Path:
        return self.saved / "PlayerBanList.txt"

    @property
    def server_log(self) -> Path:
        if self.abs_log.strip():
            return Path(self.abs_log)
        return (self.saved / "Logs" / (self.log_file.strip() or "Icarus.log")).resolve()

    @property
    def backups(self) -> Path:
        return Path(self.backup_dir) if self.backup_dir.strip() else self.root / "ManagerBackups"

    @property
    def exe(self) -> Path:
        return self.root / self.server_exe

    @property
    def is_network_path(self) -> bool:
        return self.server_dir.replace("/", "\\").startswith("\\\\")

    # ---- load and save -------------------------------------------------
    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        s = cls()
        if path:
            s.path = Path(path)
        if s.path.exists():
            data = json.loads(s.path.read_text(encoding="utf-8"))
            for f in fields(cls):
                if f.name == "path" or f.name not in data:
                    continue
                default, value = getattr(s, f.name), data[f.name]
                # A hand-edited file with a wrong type falls back to the default.
                if isinstance(default, bool) != isinstance(value, bool):
                    continue
                if isinstance(value, type(default)):
                    setattr(s, f.name, value)
        if s.boot_mode not in ("config", "resume", "load", "lobby"):
            s.boot_mode = "lobby"  # version 1.0 had "create", which Icarus ignores
        return s

    def save(self) -> None:
        data = asdict(self)
        data.pop("path")
        fileio.write_bytes(self.path, json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"))
