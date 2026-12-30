"""Launching, watching and closing the server."""

from __future__ import annotations

import re
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import a2s, backups, steam, winproc
from .serverini import ServerIni
from .settings import Settings

OFFLINE, STARTING, LOBBY, PROSPECT, CLOSING, STOPPING = "OFFLINE", "STARTING", "LOBBY", "PROSPECT", "CLOSING", "STOPPING"


class ServerError(Exception):
    pass


def _quoted(name: str, value: str) -> str:
    """Unreal wants -Key="a b". Python's own quoting gives "-Key=a b", which
    Unreal cuts at the first space."""
    if '"' in value or "\n" in value:
        raise ServerError(f"{name} cannot contain quotes.")
    return f'-{name}="{value}"' if re.search(r"\s", value) else f"-{name}={value}"


def launch_arguments(s: Settings) -> str:
    args = []
    if s.server_name.strip():
        if len(s.server_name.strip()) > 64:
            raise ServerError("The server name can have 64 characters at most.")
        args.append(f'-SteamServerName="{s.server_name.strip()}"')
        if '"' in s.server_name:
            raise ServerError("The server name cannot contain quotes.")
    for label, port in (("PORT", s.port), ("QueryPort", s.query_port)):
        if not 1 <= port <= 65535:
            raise ServerError(f"{label} must be from 1 to 65535.")
        args.append(f"-{label}={port}")
    for name, value in (("MULTIHOME", s.multihome), ("UserDir", s.user_dir), ("saveddirsuffix", s.saved_dir_suffix),
                        ("ABSLOG", s.abs_log)):
        if value.strip():
            args.append(_quoted(name, value.strip()))
    if s.log_file.strip():
        args.append(_quoted("LOG", s.log_file.strip()))
    if s.log_window:
        args.append("-log")
    if s.boot_mode == "resume":
        args.append("-ResumeProspect")
    elif s.boot_mode == "load":
        if not s.boot_prospect:
            raise ServerError("Choose the prospect to load.")
        args.append(_quoted("LoadProspect", s.boot_prospect))
    if s.extra_args.strip():
        args.append(s.extra_args.strip())
    return " ".join(args)


def apply_boot_mode(s: Settings) -> None:
    """Make ServerSettings.ini agree with the chosen start.

    There is no "create" start. Icarus accepts -CreateProspect but then logs
    "OnResGenerateProspects was not bound to a response handler" and stays in
    its lobby (seen in 3.0.33 and 3.1.2). A player creates the world there.
    """
    if s.boot_mode == "config":
        return
    ini = ServerIni.load(s.ini_file)
    before = list(ini.lines)
    wanted = {"ResumeProspect": "True" if s.boot_mode in ("resume", "load") else "False",
              "LoadProspect": "", "CreateProspect": ""}
    for key, value in wanted.items():
        if ini.get(key).lower() != value.lower():
            ini.set(key, value)
    if ini.lines != before:
        ini.save(s.ini_file)


@dataclass
class Snapshot:
    state: str = OFFLINE
    pid: int = 0
    started: float = 0.0
    memory: int = 0
    info: a2s.ServerInfo | None = None
    map: str = ""
    prospect: str = ""
    last_save: float = 0.0
    build: str = ""
    closing_until: float = 0.0
    message: str = ""
    names: list[str] = field(default_factory=list)


class LogTail:
    """Follows Icarus.log and works out whether a prospect is open."""

    def __init__(self, s: Settings):
        self.s = s
        self.reset()

    def reset(self) -> None:
        self.path: Path | None = None
        self.offset, self.rest, self.utf16 = 0, b"", False
        self.in_lobby: bool | None = None
        self.map = ""
        self.lobby_since = 0.0

    def poll(self, not_before: float) -> list[str]:
        path = self.s.server_log
        try:
            stat = path.stat()
        except OSError:
            return []
        if stat.st_mtime < not_before - 5:
            return []  # still the log of the previous run
        if path != self.path or stat.st_size < self.offset:
            self.reset()
            self.path = path
        lines = []
        with open(path, "rb") as f:
            if self.offset == 0:
                self.utf16 = f.read(2) == b"\xff\xfe"
            f.seek(self.offset)
            while chunk := f.read(4 << 20):
                self.offset += len(chunk)
                data = self.rest + chunk
                sep = b"\n\0" if self.utf16 else b"\n"
                cut = data.rfind(sep)
                cut = 0 if cut < 0 else cut + len(sep)
                self.rest = data[cut:]
                text = data[:cut].decode("utf-16-le" if self.utf16 else "utf-8", "replace").lstrip("\ufeff")
                for line in text.splitlines():
                    self._read(line)
                    lines.append(line)
                lines = lines[-self.s.log_lines:]
        return lines

    def _read(self, line: str) -> None:
        if "LoadMap" not in line and not re.search(self.s.lobby_pattern, line):
            return
        if re.search(self.s.lobby_pattern, line):
            self.in_lobby, self.map, self.lobby_since = True, "Lobby", time.time()
        elif m := re.search(self.s.map_pattern, line):
            self.in_lobby, self.map = False, m[1]


class ServerManager:
    """All server control. Runs its own watcher thread; the interface only reads
    `snapshot` and gets events through `on_event(kind, text)`."""

    def __init__(self, settings: Settings, on_event: Callable[[str, str], None]):
        self.s = settings
        self.on_event = on_event
        self.snapshot = Snapshot()
        self.log: deque[str] = deque(maxlen=max(100, settings.log_lines))
        self.log_count = 0
        self.tail = LogTail(settings)
        self.updating: subprocess.Popen | None = None
        self.busy = ""
        self._lock = threading.RLock()
        self._expected = False
        self._close_request: dict | None = None
        self._crashes: list[float] = []
        self._last_backup = time.time()
        self._backed_up: dict[str, float] = {}
        self._wake, self._quit = threading.Event(), threading.Event()
        self._thread: threading.Thread | None = None

    # ---- watcher -------------------------------------------------------
    def start_watching(self) -> None:
        self._thread = threading.Thread(target=self._watch, daemon=True)
        self._thread.start()

    def shutdown_watching(self) -> None:
        self._quit.set()
        self._wake.set()

    def refresh(self) -> None:
        self._wake.set()

    def _watch(self) -> None:
        last_error = ""
        while not self._quit.is_set():
            try:
                self.poll()
                last_error = ""
            except Exception as e:  # the watcher must survive anything
                if str(e) != last_error:
                    last_error = str(e)
                    self.on_event("error", f"Monitoring problem: {e}")
            self._wake.wait(max(1, self.s.poll_seconds))
            self._wake.clear()

    def processes(self) -> list[winproc.Process]:
        if self.s.is_network_path:
            return []
        return winproc.find({self.s.server_process, Path(self.s.server_exe).name}, self.s.root)

    def is_running(self) -> bool:
        return bool(self.processes())

    def _prospect_name(self) -> str:
        try:
            return ServerIni.load(self.s.ini_file).get("LastProspectName")
        except OSError:
            return ""

    def _last_save(self, name: str) -> float:
        try:
            return (self.s.prospects / f"{name}.json").stat().st_mtime if name else 0.0
        except OSError:
            return 0.0

    def poll(self) -> Snapshot:
        procs = self.processes()
        main = next((p for p in procs if p.name.casefold() == self.s.server_process.casefold()),
                    procs[0] if procs else None)
        info = a2s.query(self.s.query_host, self.s.query_port)
        snap = Snapshot(build=steam.installed_build(self.s), info=info, names=info.player_names if info else [])
        if main:
            for line in self.tail.poll(main.started):
                self._log_line(line)
            snap.pid, snap.started, snap.memory = main.pid, main.started, main.memory
            snap.prospect = self._prospect_name()
            snap.map = self.tail.map
            lobby, session = self.tail.in_lobby, info.session if info else ""
            # If either source says a world is open, treat it as open: stopping
            # the server then would lose progress.
            if session.startswith("_"):
                lobby, snap.prospect = False, session[1:]
            elif lobby is None and session == "Lobby":
                lobby = True
            snap.state = STARTING if lobby is None else LOBBY if lobby else PROSPECT
            snap.last_save = self._last_save(snap.prospect)
        elif info:
            # A server on another machine: visible through Steam queries only.
            snap.prospect = info.session[1:] if info.session.startswith("_") else ""
            snap.state = PROSPECT if snap.prospect else LOBBY

        with self._lock:
            if self.busy:
                snap.state = STOPPING if self.busy == "stopping" else snap.state
            elif self._close_request and main:
                self._advance_close(snap)
            elif not main:
                self._close_request = None
                if self._expected:
                    self._expected = False
                    self._on_crash()
            elif not self._expected:
                self._expected = True  # started outside this app; adopt it
            self.snapshot = snap
        if snap.state == PROSPECT and main:
            self._auto_backup()
        return snap

    def _log_line(self, line: str) -> None:
        self.log.append(line)
        self.log_count += 1
        if m := re.search(self.s.join_pattern, line):
            self.on_event("join", m[1])

    def _auto_backup(self) -> None:
        if not self.s.auto_backup or time.time() - self._last_backup < max(5, self.s.auto_backup_minutes) * 60:
            return
        self._last_backup = time.time()
        now = {p.name: p.stat().st_mtime for p in self.s.prospects.glob("*.json")} if self.s.prospects.is_dir() else {}
        if now and now != self._backed_up:
            self._backed_up = now
            path = backups.create(self.s, "auto")
            if path:
                self.on_event("info", f"Automatic backup saved: {path.name}")

    def _on_crash(self) -> None:
        self.tail.reset()
        self.on_event("error", "The server stopped without being asked to.")
        if not self.s.auto_restart:
            return
        now = time.time()
        self._crashes = [t for t in self._crashes if now - t < 1800] + [now]
        if len(self._crashes) > self.s.auto_restart_limit:
            self.on_event("error", f"Not restarting: it stopped {len(self._crashes)} times in 30 minutes.")
            return
        try:
            self._launch(restart=True)
            self.on_event("info", "Server restarted automatically.")
        except Exception as e:
            self.on_event("error", f"Automatic restart failed: {e}")

    # ---- launch --------------------------------------------------------
    def launch(self) -> None:
        with self._lock:
            if self.busy:
                raise ServerError(f"The server is {self.busy}. Wait for that to finish.")
            self.busy = "launching"
        try:
            if self.is_running():
                raise ServerError("The server is already running.")
            if not self.s.server_name.strip() and "steamservername" not in self.s.extra_args.lower():
                raise ServerError("Give the server a name first. Without one, the game lists it as a 17-digit number.")
            launch_arguments(self.s)  # check the options before doing anything slow
            if self.s.backup_before_launch:
                backups.create(self.s, "launch")
            if self.s.update_before_launch:
                self._update()
            self._launch()
        finally:
            self.busy = ""
            self.refresh()

    def _launch(self, restart: bool = False) -> None:
        s = self.s
        if s.is_network_path:
            raise ServerError("The server folder is a network path. Launching it from here would run the server on "
                              "this PC. Run this app on the server machine instead.")
        if not s.exe.is_file():
            raise ServerError(f"{s.exe} was not found. Check the server folder, or install the server under Update.")
        # After a crash, go back to the world that was open, not the one first chosen.
        boot = replace(s, boot_mode="resume") if restart and s.boot_mode != "config" else s
        arguments = launch_arguments(boot)
        apply_boot_mode(boot)
        self.tail.reset()
        subprocess.Popen(f'"{s.exe}" {arguments}', cwd=str(s.root), env=winproc.clean_environment(),
                         creationflags=subprocess.CREATE_NEW_PROCESS_GROUP, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self._expected = True
        self._last_backup = time.time()
        self.on_event("info", "Launch sequence started.")

    # ---- close ---------------------------------------------------------
    def request_close(self, then_launch: bool = False) -> str:
        """Stop once the prospect is saved. Returns "stopping" or "waiting"."""
        with self._lock:
            if self.busy:
                raise ServerError(f"The server is {self.busy}. Wait for that to finish.")
            if not self.is_running():
                raise ServerError("The server is not running on this machine.")
            state = self.snapshot.state
            self._close_request = {"since": time.time(), "relaunch": then_launch, "lobby_at": 0.0,
                                   "until": time.time() + max(1, self.s.close_wait_minutes) * 60}
        self.refresh()
        return "stopping" if state == LOBBY else "waiting"

    def cancel_close(self) -> None:
        with self._lock:
            self._close_request = None
        self.on_event("info", "Safe shutdown cancelled. The server stays up.")
        self.refresh()

    def _advance_close(self, snap: Snapshot) -> None:
        req = self._close_request
        if snap.state == LOBBY:
            # The save lands within a couple of seconds of the prospect closing.
            req["lobby_at"] = req["lobby_at"] or time.time()
            opened_lobby = max(self.tail.lobby_since, req["lobby_at"])
            if time.time() - opened_lobby >= 5:
                self._close_request = None
                self.busy = "stopping"
                threading.Thread(target=self._finish_close, args=(req["relaunch"],), daemon=True).start()
                snap.state = STOPPING
                return
        else:
            req["lobby_at"] = 0.0
        if time.time() > req["until"]:
            self._close_request = None
            self.on_event("error", "Safe shutdown gave up: the prospect is still open. The server is still running.")
            return
        snap.state, snap.closing_until = CLOSING, req["until"]

    def _finish_close(self, relaunch: bool) -> None:
        try:
            self._stop_processes()
            self.on_event("info", "Server closed. The prospect was saved first.")
            if relaunch:
                self.busy = "launching"
                self._launch()
        except Exception as e:
            self.on_event("error", str(e))
        finally:
            self.busy = ""
            self.refresh()

    def stop_now(self) -> None:
        with self._lock:
            if self.busy:
                raise ServerError(f"The server is {self.busy}. Wait for that to finish.")
            self._close_request, self.busy = None, "stopping"
        try:
            self._stop_processes()
            self.on_event("info", "Server stopped.")
        finally:
            self.busy = ""
            self.refresh()

    def _stop_processes(self) -> None:
        self._expected = False
        for force in (False, True):
            for p in self.processes():
                winproc.stop(p.pid, force)
            deadline = time.time() + (10 if force else max(1, self.s.close_grace_seconds))
            while time.time() < deadline:
                if not self.processes():
                    self.tail.reset()
                    return
                time.sleep(0.5)
        self._expected = True
        raise ServerError("Windows would not stop the server. Try running this app as administrator.")

    # ---- update --------------------------------------------------------
    def update(self) -> str:
        with self._lock:
            if self.busy:
                raise ServerError(f"The server is {self.busy}. Wait for that to finish.")
            if self.is_running():
                raise ServerError("Close the server before updating it.")
            self.busy = "updating"
        try:
            return self._update()
        finally:
            self.busy = ""
            self.refresh()

    def _update(self) -> str:
        if self.s.is_network_path:
            raise ServerError("The server folder is a network path. Run this app on the server machine to update it.")
        if self.s.backup_before_update:
            backups.create(self.s, "update")
        try:
            return steam.update(self.s, lambda line: self.on_event("steam", line), self._track_update)
        finally:
            self.updating = None

    def _track_update(self, proc: subprocess.Popen) -> None:
        self.updating = proc

    def cancel_update(self) -> None:
        if self.updating:
            self.updating.terminate()

    # ---- guards --------------------------------------------------------
    def require_stopped(self, action: str) -> None:
        """Save files must not change under a running server."""
        if self.busy or self.is_running():
            raise ServerError(f"Close the server first. {action} while it runs can corrupt the world.")


def describe_time(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M") if timestamp else "-"
