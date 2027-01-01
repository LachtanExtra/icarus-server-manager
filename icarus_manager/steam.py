"""Installing and updating the server with Valve's SteamCMD."""

from __future__ import annotations

import io
import json
import re
import subprocess
import threading
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable

from . import winproc
from .settings import Settings

STEAMCMD_URL = "https://steamcdn-a.akamaihd.net/client/installer/steamcmd.zip"


class SteamError(Exception):
    pass


GAME_ID = 1149460  # servers are listed under the game, not the server tool


def listing(s: Settings) -> str:
    """What Steam's server list says about this server, in words."""
    def get(url):
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.read().decode("utf-8")
    try:
        address = get("https://api.ipify.org").strip()
        found = json.loads(get(f"https://api.steampowered.com/ISteamApps/GetServersAtAddress/v0001?addr={address}"))
    except (OSError, ValueError) as e:
        raise SteamError(f"Steam could not be asked: {e}") from e
    return describe_listing(found, s.port)


def describe_listing(reply: dict, port: int) -> str:
    rows = [r for r in reply.get("response", {}).get("servers", []) if r.get("appid") == GAME_ID]
    row = next((r for r in rows if r.get("gameport") == port), None)
    if row is None:
        others = f" It does list {len(rows)} other Icarus server(s) at your address." if rows else ""
        return f"Steam does not list a server on port {port} yet.{others} Listing can take a minute after a launch."
    text = f'Steam lists this server as "{row.get("name")}", {row.get("players")} of {row.get("max")} players'
    version = re.search(r"G_s:(\d+(?:\.\d+)*)", row.get("gamedata", ""))
    text += f", version {version[1]}." if version else "."
    if re.fullmatch(r"\d{17}", str(row.get("name"))):
        text += " That number is used because the server has no name. Set one and restart the server."
    return text


def install_steamcmd(s: Settings) -> Path:
    target = Path(s.steamcmd_path)
    with urllib.request.urlopen(STEAMCMD_URL, timeout=60) as r:
        data = r.read()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        exe = z.read("steamcmd.exe")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(exe)
    return target


def update_command(s: Settings) -> list[str]:
    root = str(s.root).rstrip("\\/")
    cmd = [s.steamcmd_path, "+force_install_dir", root, "+login", "anonymous", "+app_update", str(s.app_id)]
    if s.beta_branch.strip():
        cmd += ["-beta", s.beta_branch.strip()]
        if s.beta_password.strip():
            cmd += ["-betapassword", s.beta_password.strip()]
    if s.validate_on_update:
        cmd.append("validate")
    return cmd + ["+quit"]


_one_at_a_time = threading.Lock()  # two SteamCMDs in one folder get in each other's way


def _run(cmd: list[str], on_line: Callable[[str], None], on_start=None) -> tuple[int, str]:
    with _one_at_a_time:
        return _run_now(cmd, on_line, on_start)


def _run_now(cmd: list[str], on_line: Callable[[str], None], on_start) -> tuple[int, str]:
    if not Path(cmd[0]).is_file():
        raise SteamError(f"SteamCMD was not found at {cmd[0]}.")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                            cwd=str(Path(cmd[0]).parent), env=winproc.clean_environment(),
                            creationflags=winproc.CREATE_NO_WINDOW)
    if on_start:
        on_start(proc)
    lines = []
    with proc:
        for raw in proc.stdout:
            line = re.sub(r"\x1b\[[0-9;]*m", "", raw.decode("utf-8", "replace")).rstrip()
            lines.append(line)
            if line:
                on_line(line)
    return proc.returncode, "\n".join(lines)


def update(s: Settings, on_line: Callable[[str], None], on_start=None) -> str:
    """Run the update. SteamCMD's exit code is unreliable, so read its verdict."""
    s.root.mkdir(parents=True, exist_ok=True)
    code, text = 0, ""
    for attempt in range(2):
        code, text = _run(update_command(s), on_line, on_start)
        if re.search(rf"Success! App '{s.app_id}'", text):
            return installed_build(s) or "unknown"
        # The first run after SteamCMD updates itself often stops with this.
        if attempt == 0 and re.search(r"Missing configuration", text):
            on_line("SteamCMD has just updated itself. Trying once more.")
            continue
        break
    error = re.search(r"(?im)^.*(?:Error!|ERROR|FAILED).*$", text)
    raise SteamError(error[0].strip() if error else f"SteamCMD stopped with code {code} before finishing.")


def manifest(s: Settings) -> Path | None:
    name = f"appmanifest_{s.app_id}.acf"
    places = [s.root / "steamapps" / name]
    if s.root.parent.name.lower() == "common":  # installed by the Steam client
        places.append(s.root.parent.parent / name)
    return next((p for p in places if p.is_file()), None)


def installed_build(s: Settings) -> str:
    path = manifest(s)
    m = re.search(r'"buildid"\s+"(\d+)"', path.read_text("utf-8", "replace")) if path else None
    return m[1] if m else ""


def installed_branch(s: Settings) -> str:
    path = manifest(s)
    found = re.findall(r'(?i)"betakey"\s+"([^"]*)"', path.read_text("utf-8", "replace")) if path else []
    return found[-1] if found and found[-1] else "public"


def parse_latest(text: str, app_id: int, branch: str = "public") -> str:
    """Find depots > branches > <branch> > buildid in app_info_print output."""
    start = re.search(rf'(?m)^\s*"{app_id}"\s*$', text)
    if not start:
        return ""
    stack, pending = [], None
    for m in re.finditer(r'"((?:\\.|[^"\\])*)"|([{}])', text[start.end():]):
        if m[2] == "{":
            stack.append(pending)
            pending = None
        elif m[2] == "}":
            if stack:
                stack.pop()
            if not stack:
                break
            pending = None
        elif pending is None:
            pending = m[1]
        else:
            if stack[1:] == ["depots", "branches", branch] and pending == "buildid":
                return m[1]
            pending = None
    return ""


BUILD_URL = "https://api.steamcmd.net/v1/info/{}"  # a public mirror of Steam's app data; only the app id is sent


def parse_web(reply: dict, app_id: int, branch: str = "public") -> str:
    try:
        return str(reply["data"][str(app_id)]["depots"]["branches"][branch]["buildid"])
    except (KeyError, TypeError):
        return ""


def ask_steamcmd(s: Settings, branch: str) -> str:
    """Steam's own answer. It takes longer than the web's, but is current."""
    cmd = [s.steamcmd_path, "+login", "anonymous", "+app_info_update", "1", "+app_info_print", str(s.app_id), "+quit"]
    # SteamCMD can quit before the answer arrives. It is cached by the next run.
    for _ in range(3):
        timers = []

        def limit(proc):
            timers.append(threading.Timer(60, proc.kill))
            timers[0].start()
        try:
            build = parse_latest(_run(cmd, lambda _: None, limit)[1], s.app_id, branch)
        finally:
            for timer in timers:
                timer.cancel()
        if build:
            return build
    return ""


def latest_build(s: Settings) -> str:
    """The newest build anyone knows of.

    The web answers in a second but can be days behind, so only a build that is
    newer than the installed one is taken from it without asking Steam too.
    """
    branch, web, steam = s.beta_branch.strip() or "public", "", ""
    try:
        with urllib.request.urlopen(BUILD_URL.format(s.app_id), timeout=10) as r:
            web = parse_web(json.loads(r.read()), s.app_id, branch)
    except (OSError, ValueError):
        pass
    # Build numbers only grow, but those of another branch say nothing about this one.
    here = installed_build(s) if installed_branch(s) == branch else ""
    if web and here and int(web) > int(here):
        return web
    have = Path(s.steamcmd_path).is_file()
    if have:
        try:
            steam = ask_steamcmd(s, branch)
        except OSError:
            pass
    if steam or web:
        return max(filter(None, (web, steam, here)), key=int)
    if not have:
        raise SteamError("The build service did not answer, and SteamCMD is not installed to ask instead.")
    raise SteamError(f'Steam did not return a build number for the "{branch}" branch. Try again in a minute.')
