"""The pages of the app."""

from __future__ import annotations

import os
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog

from .. import backups, catalog, console, mods, players, prospects, server, steam
from ..serverini import KEYS, ServerIni, format_value
from ..settings import Settings
from . import theme as t
from .app import duration, uptime
from .forms import Form
from .theme import S


def open_folder(app, path: Path) -> None:
    if not Path(path).is_dir():
        app.problem(server.ServerError(f"{path} does not exist yet."))
        return
    os.startfile(path)


def size_text(n: int) -> str:
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{max(1, round(n / 1024))} KB"


class Page(tk.Frame):
    title = ""

    def __init__(self, parent, app):
        super().__init__(parent, bg=t.BG)
        self.app, self.s, self.m = app, app.s, app.manager
        self.build()

    def build(self):
        raise NotImplementedError

    def heading(self, text: str, sub: str = "") -> tk.Frame:
        """Page title. Returns the frame on its right, for buttons."""
        bar = tk.Frame(self, bg=t.BG)
        bar.pack(fill="x", pady=(0, S(14)))
        tools = tk.Frame(bar, bg=t.BG)
        tools.pack(side="right")
        t.label(bar, text, "title").pack(anchor="w")
        if sub:
            t.label(bar, sub, "body", t.MUTED).pack(anchor="w")
        return tools

    def buttons(self, parent, *specs) -> list[t.Button]:
        out = []
        for text, command, *kind in specs:
            b = t.Button(parent, text, command, *(kind or ["plain"]))
            b.pack(side="left", padx=(0, S(8)))
            out.append(b)
        return out

    def on_show(self, **_):
        pass

    def on_tick(self, snap):
        pass


# ==================================================================== overview
BOOT = [("config", "Use the config file"), ("resume", "Resume the last prospect"), ("load", "Load a prospect"),
        ("lobby", "Open the lobby, for a new prospect")]

LOBBY_STEPS = ("In Icarus, choose Join Session, switch the list to dedicated servers, and look for {name}. "
               "Once inside, you can create or open a prospect.")


class Overview(Page):
    def build(self):
        self.columnconfigure(0, weight=3, uniform="c")
        self.columnconfigure(1, weight=2, uniform="c")
        self.rowconfigure(2, weight=1)

        self.news = t.Notice(self)
        self.b_news = t.Button(self.news, "Update and restart", self.update_now, "primary")  # the longest text sets the width
        self.b_news.pack(side="right", padx=S(8), pady=S(6), before=self.news.label)

        status = t.Panel(self, "Server")
        status.grid(row=1, column=0, sticky="nsew", padx=(0, S(14)), pady=(0, S(14)))
        b = status.body
        self.world = t.label(b, "", "title")
        self.world.pack(fill="x")
        self.who = t.label(b, "", color=t.MUTED, wrap="auto")
        self.who.pack(fill="x", pady=(0, S(12)))
        grid = tk.Frame(b, bg=t.PANEL)
        grid.pack(fill="x")
        self.stats = {}
        for i, (key, name) in enumerate((("players", "Prospectors"), ("uptime", "Uptime"), ("saved", "Last save"),
                                         ("memory", "Memory"), ("ping", "Ping"), ("build", "Build"))):
            cell = tk.Frame(grid, bg=t.PANEL)
            cell.grid(row=i // 3, column=i % 3, sticky="w", pady=S(6))
            grid.columnconfigure(i % 3, weight=1, uniform="s")
            t.label(cell, name, "small", t.MUTED).pack(anchor="w")
            self.stats[key] = t.label(cell, "-", "stat")
            self.stats[key].pack(anchor="w")

        self.wait = tk.Frame(b, bg=t.PANEL)
        self.wait_text = t.Notice(self.wait, "", t.RED)
        self.wait_text.pack(fill="x", pady=(S(10), S(8)))
        row = tk.Frame(self.wait, bg=t.PANEL)
        row.pack(fill="x")
        self.buttons(row, ("Copy /ReturnToLobby", lambda: self.app.copy("/ReturnToLobby", "/ReturnToLobby")),
                     ("Send to game", self.send_lobby), ("Keep running", self.m.cancel_close))

        self.actions = tk.Frame(b, bg=t.PANEL)
        self.actions.pack(fill="x", side="bottom", pady=(S(14), 0))
        self.b_close, self.b_restart, self.b_kill = self.buttons(
            self.actions, ("Safe shutdown", lambda: self.close(False), "primary"),
            ("Safe restart", lambda: self.close(True)), ("Stop now", self.kill, "danger"))
        self.b_listing = t.Button(self.actions, "Check listing", self.check_listing)
        self.b_listing.pack(side="right")

        launch = t.Panel(self, "Launch")
        launch.grid(row=1, column=1, sticky="nsew", pady=(0, S(14)))
        b = launch.body
        self.boot = tk.StringVar()
        t.label(b, "Server name, as shown in the game", "small", t.MUTED).pack(anchor="w")
        self.server_name = tk.StringVar()
        t.entry(b, self.server_name).pack(fill="x", pady=(S(3), S(10)))
        t.label(b, "On start", "small", t.MUTED).pack(anchor="w")
        c = t.combo(b, self.boot, [x[1] for x in BOOT])
        c.pack(fill="x", pady=(S(3), S(10)))
        c.bind("<<ComboboxSelected>>", lambda _: self.boot_changed(), add="+")
        self.options = tk.Frame(b, bg=t.PANEL)
        self.options.pack(fill="x")
        self.b_launch = t.Button(b, "Launch server", self.launch, "primary")
        self.b_launch.pack(fill="x", side="bottom")
        row = tk.Frame(b, bg=t.PANEL)
        row.pack(fill="x", side="bottom", pady=(0, S(10)))
        self.auto_update = tk.BooleanVar(value=self.s.update_before_launch)
        t.Toggle(row, self.auto_update, self.auto_update_changed).pack(side="left", padx=(0, S(10)))
        t.label(row, "Check for updates before launch.", "small", t.MUTED).pack(side="left")
        self.plan = t.label(b, "", "small", t.MUTED, wrap="auto")
        self.plan.pack(fill="x", side="bottom", pady=(0, S(8)))
        self.world_choice = tk.StringVar()

        logs = tk.Frame(self, bg=t.BG)
        logs.grid(row=2, column=0, columnspan=2, sticky="nsew")
        logs.columnconfigure(0, weight=3, uniform="l")
        logs.columnconfigure(1, weight=2, uniform="l")
        logs.rowconfigure(0, weight=1)
        p1, p2 = t.Panel(logs, "Server log", 10), t.Panel(logs, "Events", 10)
        p1.grid(row=0, column=0, sticky="nsew", padx=(0, S(14)))
        p2.grid(row=0, column=1, sticky="nsew")
        self.log, self.events = t.Console(p1.body, 6, self.s.log_lines, sideways=True), t.Console(p2.body, 6, 500)
        self.events.text.configure(wrap="word")
        self.log.pack(fill="both", expand=True)
        self.events.pack(fill="both", expand=True)
        self.seen = 0

    def on_show(self, **_):
        self.server_name.set(self.s.server_name)
        self.boot.set(dict(BOOT)[self.s.boot_mode])
        self.auto_update.set(self.s.update_before_launch)
        self.show_options()

    def auto_update_changed(self):
        self.s.update_before_launch = self.auto_update.get()
        self.s.save()

    def update_now(self):
        page = self.app.pages["update"]
        if not Path(self.s.steamcmd_path).is_file():
            self.app.show("update")  # it says what is missing and installs it
        elif self.m.snapshot.pid:
            if self.app.attempt(self.m.request_close, True, True) == "stopping":
                self.app.note("The server is in the lobby, so it can update straight away.")
        else:
            self.app.show("update")
            page.update_server()

    def boot_changed(self):
        self.s.boot_mode = next(k for k, v in BOOT if v == self.boot.get())
        self.s.save()
        self.show_options()

    def show_options(self):
        for w in self.options.winfo_children():
            w.destroy()
        o, mode = self.options, self.s.boot_mode
        small = lambda text: t.label(o, text, "small", t.MUTED).pack(anchor="w")
        if mode == "load":
            names = [p.stem for p in sorted(self.s.prospects.glob("*.json"))] if self.s.prospects.is_dir() else []
            small("Prospect")
            self.world_choice.set(self.s.boot_prospect if self.s.boot_prospect in names else "")
            t.combo(o, self.world_choice, names).pack(fill="x", pady=(S(3), 0))
        else:
            text = {"config": "ServerSettings.ini decides. Nothing in it is changed.",
                    "resume": "Opens the prospect that ran last.",
                    "lobby": "Join the server in game, then create the prospect there. Icarus servers cannot create "
                             "one by themselves."}[mode]
            if mode == "resume":
                last = ServerIni.load(self.s.ini_file).get("LastProspectName") if self.s.ini_file.exists() else ""
                text = f"Opens {last}." if last else "No last prospect is recorded yet, so this opens the lobby."
            t.label(o, text, color=t.MUTED, wrap="auto").pack(fill="x")

    def store_options(self):
        s = self.s
        s.server_name = self.server_name.get().strip()
        if s.boot_mode == "load":
            s.boot_prospect = self.world_choice.get()
        s.save()

    def launch(self):
        self.store_options()
        self.app.run("server", self.m.launch, lambda _: self.app.current == "overview" and self.on_show())

    def check_listing(self):
        if t.confirm(self, "Check the server list?", "This looks up your public IP address with ipify.org, then asks "
                     "Steam which servers it lists there. Run it from the server's own network.", "Check"):
            self.app.run("listing", lambda: steam.listing(self.s),
                         lambda text: (self.app.note(text), t.message(self, "Steam server list", text)))

    def close(self, restart):
        if self.app.attempt(self.m.request_close, restart) == "stopping":
            self.app.note("The server is in the lobby, so it can close straight away.")

    def kill(self):
        snap = self.m.snapshot
        lost = f" since the last save at {server.describe_time(snap.last_save)}" if snap.last_save else ""
        text = "Everyone is disconnected at once." if snap.state == server.LOBBY else \
            f"Icarus does not save when it is stopped. Everything done{lost} will be lost."
        if t.confirm(self, "Stop the server now?", text, "Stop now", "danger"):
            self.app.run("server", self.m.stop_now)

    def send_lobby(self):
        s = self.s
        self.app.run("relay", lambda: console.relay("/ReturnToLobby", s.relay_process, s.relay_chat_key,
                                                    s.relay_delay_ms),
                     lambda _: self.app.note("Sent /ReturnToLobby to the game."))

    def add_event(self, stamp, kind, text):
        self.events.add([(stamp + "  ", "time"), (text + "\n", "error" if kind == "error" else
                                                  "good" if kind in ("join", "ready") else
                                                  "warn" if kind == "warn" else "hi")])

    def on_tick(self, snap):
        running, busy = bool(snap.pid), self.m.busy
        if snap.state == server.PROSPECT or (snap.state == server.CLOSING and snap.prospect):
            world = snap.prospect or snap.map
        else:
            world = {"OFFLINE": "No signal", "LOBBY": "Waiting in the lobby"}.get(snap.state, "Stand by")
        self.world.configure(text=world, fg=t.TEXT if snap.state != server.OFFLINE else t.FAINT)
        names, listed = [n for n in snap.names if n], snap.info
        self.who.configure(fg=t.accent() if listed and listed.unnamed else t.MUTED)
        self.who.configure(text=f"This server has no name, so the game lists it as {listed.name}. Set a name and "
                           "restart it." if listed and listed.unnamed else
                           "Online: " + ", ".join(names) if names else
                           LOBBY_STEPS.format(name=listed.name if listed else self.s.server_name)
                           if snap.state == server.LOBBY else
                           "Nobody is online." if snap.state != server.OFFLINE else
                           f"Server folder: {self.s.root}" if self.s.exe.exists() else
                           f"{self.s.server_exe} was not found in {self.s.root}. Set the folder under Settings, or "
                           "install the server under Update.")
        info = snap.info
        values = {"players": f"{info.players} / {info.max_players}" if info else "-", "uptime": uptime(snap.started),
                  "saved": f"{duration(time.time() - snap.last_save)} ago" if snap.last_save else "-",
                  "memory": f"{snap.memory / 2**30:.1f} GB" if snap.memory else "-",
                  "ping": f"{info.ping_ms} ms" if info else "-", "build": snap.build or "-"}
        for k, v in values.items():
            self.stats[k].configure(text=v, fg=t.TEXT if v != "-" else t.FAINT)
        closing = snap.state == server.CLOSING
        if closing:
            left = duration(snap.closing_until - time.time())
            self.wait_text.set("The server closes by itself once the prospect is saved. Type /ReturnToLobby in the "
                               f"game chat as admin, or wait until everyone has left. Giving up in {left}.", t.RED)
            if not self.wait.winfo_ismapped():
                self.wait.pack(fill="x")
        elif self.wait.winfo_manager():
            self.wait.pack_forget()
        can = running and not busy and not closing
        build = self.app.pages["update"].available() if "update" in self.app.pages else ""
        if build and busy != "updating":
            self.news.set(f"A new server version is out (build {build}). Players with the new version may not be able to "
                          "join until you update." + (" Update it on the server machine." if self.s.is_network_path
                                                      else ""))
            self.b_news.enable(not busy and not closing and not self.s.is_network_path,
                               "Update and restart" if running else "Update now")
            self.news.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, S(14)))
        else:
            self.news.grid_remove()
        self.b_close.enable(can)
        self.b_restart.enable(can)
        self.b_kill.enable(running and not busy)
        self.b_launch.enable(not running and not busy, {"launching": "Launching...", "updating": "Updating..."}.get(
            busy, "Server is running" if running else "Launch server"))
        at = server.parse_time(self.s.daily_restart_time) if self.s.daily_restart else None
        self.plan.configure(fg=t.accent() if self.m.restart_waiting else t.MUTED, text="" if not at else
                            "Daily restart is due. Waiting until nobody is online and the world is saved."
                            if self.m.restart_waiting else
                            f"Restarts daily at {at[0]:02}:{at[1]:02}, once nobody is online.")
        new = self.m.log_count - self.seen
        if new > 0:
            self.seen = self.m.log_count
            for line in list(self.m.log)[-new:]:
                low = line.lower()
                tag = "error" if "error:" in low or "fatal" in low else "warn" if "warning:" in low else \
                    "hi" if "loadmap:" in low or "join succeeded" in low else ""
                self.log.add([(line + "\n", tag)])


# =================================================================== prospects
class ProspectsPage(Page):
    def build(self):
        tools = self.heading("Prospects", "The worlds saved on this server.")
        self.buttons(tools, ("New prospect", self.new, "primary"), ("Import", self.import_file),
                     ("Open folder", lambda: open_folder(self.app, self.s.prospects)), ("Refresh", self.on_show))
        self.error = t.Notice(self, "", t.RED)
        self.table = t.Table(self, [("name", "Name", 200), ("type", "World or mission", 210), ("diff", "Difficulty", 90),
                                    ("hard", "Hardcore", 80), ("people", "Prospectors", 95), ("time", "Played", 90),
                                    ("saved", "Last saved", 140), ("size", "Size", 80)], self.selected, self.edit,
                             empty="No prospects here yet.\nStart a new one, or import a prospect file.")
        self.table.pack(fill="both", expand=True)
        self.detail = t.Panel(self, "Selected prospect")
        self.detail.pack(fill="x", pady=(S(14), 0))
        self.name = t.label(self.detail.body, "", "stat")
        self.name.pack(fill="x")
        self.facts = t.label(self.detail.body, "", color=t.MUTED, wrap="auto")
        self.facts.pack(fill="x", pady=(0, S(12)))
        row = tk.Frame(self.detail.body, bg=t.PANEL)
        row.pack(fill="x")
        self.acts = self.buttons(row, ("Launch this", self.launch, "primary"), ("Edit", self.edit),
                                 ("Rename", self.rename), ("Duplicate", self.duplicate), ("Export", self.export),
                                 ("Restore", self.restore), ("Delete", self.delete, "danger"))
        self.selected()

    def on_show(self, **_):
        self.app.run("prospects", lambda: prospects.list_prospects(self.s.prospects), self.fill)

    def fill(self, worlds):
        live = self.m.snapshot.prospect if self.m.snapshot.state in (server.PROSPECT, server.CLOSING) else ""
        self.table.fill([(p.name, (p.name, p.type_name, p.difficulty, "Yes" if p.hardcore else "No", len(p.members),
                                   duration(p.elapsed), p.saved_at, size_text(p.size)), p,
                          "bad" if p.error else "live" if p.name == live else "") for p in worlds])
        self.selected()

    def selected(self):
        p = self.table.selected
        for b in self.acts:
            b.enable(p is not None)
        if p is None:
            self.name.configure(text="Nothing selected")
            self.facts.configure(text="Pick a prospect above to launch, edit or restore it.", fg=t.MUTED)
            return
        self.name.configure(text=p.name)
        people = ", ".join(m.character or m.account or m.steam_id for m in p.members) or "nobody yet"
        self.facts.configure(text=p.error or f"{p.type_name} ({p.type_id}). Drop point {p.drop_point}. "
                                              f"State: {p.state or 'unknown'}. Prospectors: {people}.",
                             fg=t.RED if p.error else t.MUTED)

    def new(self):
        self.s.boot_mode = "lobby"
        self.s.save()
        self.app.show("overview")

    def launch(self):
        p = self.table.selected
        if self.m.snapshot.pid:
            t.message(self, "The server is already running",
                      f'Close it first, or return to the lobby and load it from there with "/LoadProspect {p.name}".')
            return
        self.s.boot_mode, self.s.boot_prospect = "load", p.name
        self.s.save()
        self.app.show("overview")
        self.app.run("server", self.m.launch)

    def change(self, action: str, work, note: str):
        """Every change to a world: server stopped, backup first, then refresh."""
        def job():
            self.m.require_stopped(action)
            backups.create(self.s, "edit")
            return work()
        self.app.run("edit", job, lambda _: (self.app.note(note), self.on_show()))

    def edit(self):
        p = self.table.selected
        if p is None:
            return
        self.app.run("open", lambda: prospects.blob_values(prospects.unpack_blob(prospects.load_document(p.path))),
                     lambda values: self.edit_dialog(p, values))

    def edit_dialog(self, p, values):
        d = t.Dialog(self, f"Edit {p.name}")
        f = Form()
        f.row(d.body, "difficulty", "Difficulty", "Extreme is only meant for outposts and open worlds.", "choice",
              catalog.DIFFICULTIES, 14)
        f.row(d.body, "hardcore", "Hardcore", "Nobody can respawn after dying.", "bool")
        f.row(d.body, "drop", "Drop point", "The number must exist on this map.", "number")
        f.row(d.body, "privacy", "Lobby privacy", "Only matters if you host this world from the game.", "choice",
              prospects.PRIVACY, 14)
        f.load({"difficulty": values.get("Difficulty") or p.difficulty, "hardcore": bool(values.get("NoRespawns")),
                "drop": p.drop_point, "privacy": values.get("LobbyPrivacy") or ""})

        def save():
            c = f.changed()
            if not c:
                return d.destroy()
            if "drop" in c and not (c["drop"].strip().isdigit() and int(c["drop"]) < 1000):
                return d.fail("The drop point must be a whole number from 0 to 999.")
            args = {"difficulty": c.get("difficulty"), "hardcore": c.get("hardcore"), "privacy": c.get("privacy"),
                    "drop_point": int(c["drop"]) if "drop" in c else None}
            d.close_with(args)
        t.Button(d.buttons, "Save changes", save, "primary").pack(side="right")
        t.Button(d.buttons, "Cancel", d.destroy).pack(side="right", padx=S(10))
        if args := d.show():
            self.change("Editing a prospect", lambda: prospects.edit_prospect(p.path, **args), f"{p.name} updated.")

    def rename(self):
        p = self.table.selected
        new = t.ask_text(self, f"Rename {p.name}", "The name is changed in the file and inside the world. Loadouts that "
                         "players already took into this prospect still point to the old name.", "Rename", p.name,
                         prospects.check_name)
        if new and new != p.name:
            def work():
                prospects.rename_prospect(p.path, new)
                ini = ServerIni.load(self.s.ini_file)
                changed = [k for k in ("LastProspectName", "LoadProspect") if ini.get(k) == p.name]
                for k in changed:
                    ini.set(k, new)
                if changed:
                    ini.save(self.s.ini_file)
                if self.s.boot_prospect == p.name:
                    self.s.boot_prospect = new
                    self.s.save()
            self.change("Renaming a prospect", work, f"{p.name} is now {new}.")

    def duplicate(self):
        p = self.table.selected
        new = t.ask_text(self, f"Duplicate {p.name}", "Name for the copy.", "Duplicate", f"{p.name}_copy",
                         lambda n: prospects.check_name(n, self.s.prospects))
        if new:
            self.app.run("edit", lambda: prospects.duplicate_prospect(p.path, new),
                         lambda _: (self.app.note(f"{p.name} copied to {new}."), self.on_show()))

    def import_file(self):
        source = filedialog.askopenfilename(title="Import a prospect", filetypes=[("Prospects", "*.json *.backup*"),
                                                                                  ("All files", "*.*")])
        if not source:
            return
        done = lambda path: (self.app.note(f"{path.stem} imported."), self.on_show())
        try:
            done(prospects.import_prospect(Path(source), self.s.prospects))
        except FileExistsError as e:
            if t.confirm(self, f"Replace {e}?", "A prospect with this name is already on the server. It is backed up "
                         "before it is replaced.", "Replace", "danger"):
                self.change("Replacing a prospect", lambda: prospects.import_prospect(
                    Path(source), self.s.prospects, True), f"{e} replaced.")
        except Exception as e:
            self.app.problem(e)

    def export(self):
        p = self.table.selected
        folder = filedialog.askdirectory(title=f"Export {p.name} to")
        if folder and (path := self.app.attempt(prospects.export_prospect, p.path, Path(folder))):
            self.app.note(f"{p.name} exported to {path.parent}.")

    def restore(self):
        p = self.table.selected
        found = [("The game", x.stat().st_mtime, x, "") for x in prospects.game_backups(p.path)]
        found += [(REASONS.get(a.reason, a.reason), a.created.timestamp(), a.path, p.name)
                  for a in backups.list_archives(self.s) if p.name in a.prospects]
        if not found:
            t.message(self, "Nothing to restore", f"There are no older copies of {p.name}.")
            return
        d = t.Dialog(self, f"Restore {p.name}", "danger")
        t.label(d.body, "The current world is backed up first, then replaced by the copy you pick.", color=t.MUTED,
                wrap=520).pack(fill="x", pady=(0, S(10)))
        table = t.Table(d.body, [("when", "Saved", 180), ("by", "Made by", 180), ("file", "File", 260)], height=9)
        table.pack(fill="both")
        table.fill([(str(i), (server.describe_time(when), by, path.name), (path, name), "")
                    for i, (by, when, path, name) in enumerate(sorted(found, key=lambda x: -x[1]))])
        t.Button(d.buttons, "Restore this copy", lambda: d.close_with(table.selected) if table.selected else
                 d.fail("Pick a copy first."), "danger").pack(side="right")
        t.Button(d.buttons, "Cancel", d.destroy).pack(side="right", padx=S(10))
        if picked := d.show():
            path, name = picked

            def work():
                self.m.require_stopped("Restoring a prospect")
                if name:
                    backups.restore_prospect(self.s, path, name)
                else:
                    backups.restore_file(self.s, path, p.path)
            self.app.run("edit", work, lambda _: (self.app.note(f"{p.name} restored."), self.on_show()))

    def delete(self):
        p = self.table.selected
        if t.confirm(self, f"Delete {p.name}?", "The prospect is removed from the server. A copy stays under Backups.",
                     "Delete", "danger"):
            def work():
                self.m.require_stopped("Deleting a prospect")
                saved = backups.create(self.s, "delete")
                if not saved:
                    raise server.ServerError("The backup could not be made, so nothing was deleted.")
                p.path.unlink()
            self.app.run("edit", work, lambda _: (self.app.note(f"{p.name} deleted. A copy is under Backups."),
                                                  self.on_show()))


# ================================================================= prospectors
class ProspectorsPage(Page):
    def build(self):
        tools = self.heading("Prospectors", "Everyone recorded in a prospect, plus admins and bans.")
        self.tab_a, self.tab_b = self.buttons(tools, ("Roster", lambda: self.tab("roster")),
                                              ("Character files", lambda: self.tab("files")))
        self.roster, self.files = tk.Frame(self, bg=t.BG), tk.Frame(self, bg=t.BG)
        self.build_roster(self.roster)
        self.build_files(self.files)
        self.view = "roster"
        self.roster.pack(fill="both", expand=True)

    def tab(self, name):
        self.view = name
        self.roster.pack_forget()
        self.files.pack_forget()
        (self.roster if name == "roster" else self.files).pack(fill="both", expand=True)
        for b, on in ((self.tab_a, name == "roster"), (self.tab_b, name == "files")):
            b.kind = "primary" if on else "plain"
            b.draw()

    def on_show(self, **_):
        self.tab(self.view)
        self.load()

    def load(self, ask=True):
        s, names = self.s, list(self.m.snapshot.names)
        self.app.run("roster", lambda: players.roster(
            prospects.list_prospects(s.prospects), players.read_list(s.admin_file), players.read_list(s.ban_file), names,
            players.known_names() if s.steam_names else {}), lambda people: self.fill(people, ask))

    # ---- roster ----
    def build_roster(self, parent):
        self.table = t.Table(parent, [("name", "Steam name", 170), ("char", "Characters", 210), ("id", "SteamID", 175),
                                      ("role", "Role", 120), ("worlds", "Prospects", 170), ("seen", "Last seen", 170)],
                             self.selected, empty="Nobody has played here yet.")
        self.table.pack(fill="both", expand=True)
        panel = t.Panel(parent, "Selected prospector")
        panel.pack(fill="x", pady=(S(14), 0))
        self.who = t.label(panel.body, "", "stat")
        self.who.pack(fill="x", pady=(0, S(10)))
        row = tk.Frame(panel.body, bg=t.PANEL)
        row.pack(fill="x")
        self.b_admin, self.b_kick, self.b_ban, self.b_id = self.buttons(
            row, ("Make admin", self.toggle_admin, "primary"), ("Kick", lambda: self.command("KickPlayer")),
            ("Ban", self.ban, "danger"), ("Copy SteamID", lambda: self.app.copy(self.table.selected.steam_id, "SteamID")))
        t.Button(row, "Add admin by SteamID", self.add_admin).pack(side="right")
        t.label(panel.body, "Admins listed here are logged in as admin when they join, with no password. Changes apply "
                "after a server restart.", "small", t.MUTED, wrap="auto").pack(fill="x", pady=(S(10), 0))

    def fill(self, people, ask=True):
        """Show what the files say at once, then ask Steam and show the roster again."""
        ids = [p.steam_id for p in people if p.steam_id]
        ask = ask and self.s.steam_names and bool(ids)
        rows = []
        for i, p in enumerate(people):
            role = ", ".join(x for x, on in (("Online", p.online), ("Admin", p.admin), ("Banned", p.banned)) if on)
            rows.append((p.steam_id or f"new{i}", (p.account or ("Checking..." if ask else "Unknown"), ", ".join(p.characters),
                         p.steam_id or "Not recorded yet", role, ", ".join(p.prospects),
                         "Now" if p.online else server.describe_time(p.last_seen)), p,
                         "bad" if p.banned else "good" if p.online else "live" if p.admin else ""))
        self.table.fill(rows)
        self.selected()
        if ask:
            self.app.run("names", lambda: players.look_up_names(ids), lambda _: self.load(ask=False))

    def selected(self):
        p = self.table.selected
        self.who.configure(text=p.label if p else "Nobody selected")
        known = bool(p and p.steam_id)
        self.b_admin.enable(known, "Remove admin" if p and p.admin else "Make admin")
        self.b_id.enable(known)
        self.b_kick.enable(bool(p))
        self.b_ban.enable(bool(p), "Unban" if p and p.banned else "Ban")

    def toggle_admin(self):
        p = self.table.selected
        self.app.attempt(players.set_admin, self.s.admin_file, p.steam_id, not p.admin)
        self.app.note(f"{p.label} {'removed from' if p.admin else 'added to'} the admin list.")
        self.on_show()

    def add_admin(self):
        def check(text):
            players.set_admin(self.s.admin_file, text.strip(), True)
            return text.strip()
        if sid := t.ask_text(self, "Add an admin", "Enter the 17-digit SteamID64.", "Add admin", check=check):
            self.app.note(f"{sid} added to the admin list.")
            self.on_show()

    def command(self, name):
        p = self.table.selected
        self.app.show("rcon", command=name, values={"player": p.steam_id or p.account})

    def ban(self):
        p = self.table.selected
        if not p.banned:
            return self.command("BanPlayer")
        if self.m.snapshot.pid:
            return self.command("UnbanPlayer")
        if self.app.attempt(players.remove_ban, self.s.ban_file, p.steam_id):
            self.app.note(f"{p.label} removed from the ban list.")
        self.on_show()

    # ---- character files ----
    def build_files(self, parent):
        t.Notice(parent, "Characters are stored on each player's own PC, never on the server. Open a PlayerData folder "
                 "from the PC where the character is played. Close Icarus first, and expect Steam Cloud to ask which "
                 "version to keep.").pack(fill="x", pady=(0, S(14)))
        bar = tk.Frame(parent, bg=t.BG)
        bar.pack(fill="x", pady=(0, S(14)))
        self.buttons(bar, ("Open this PC's characters", self.open_local, "primary"), ("Choose a folder", self.open_other))
        self.file_info = t.label(bar, "No character file open", color=t.MUTED)
        self.file_info.pack(side="left", padx=S(10))
        self.scroll = t.Scroll(parent)
        self.scroll.pack(fill="both", expand=True)
        self.save_bar = tk.Frame(parent, bg=t.BG)
        t.Button(self.save_bar, "Save characters", self.save_file, "primary").pack(side="right")
        self.char_file = None

    def open_local(self):
        found = players.default_player_folders()
        if not found:
            t.message(self, "No characters here", "Icarus has not saved any characters on this PC. Copy a player's "
                      "folder here and use Choose a folder.")
        else:
            self.open_file(found[0] if len(found) == 1 else max(found, key=lambda p: (p / "Characters.json").stat().st_mtime))

    def open_other(self):
        if folder := filedialog.askdirectory(title="Folder with Characters.json"):
            self.open_file(Path(folder))

    def open_file(self, folder):
        f = self.app.attempt(players.CharacterFile, folder)
        if not f:
            return
        self.char_file, self.char_forms = f, []
        for w in self.scroll.body.winfo_children():
            w.destroy()
        self.file_info.configure(text=str(folder))
        for c in f.characters:
            p = t.Panel(self.scroll.body, f"{c.get('CharacterName', 'Unnamed')}, slot {c.get('ChrSlot', '?')}")
            p.pack(fill="x", pady=(0, S(12)))
            t.label(p.body, f"Last prospect: {c.get('LastProspectId') or 'none'}. Talents learned: "
                    f"{len(c.get('Talents') or [])}.", color=t.MUTED).pack(fill="x")
            form = Form()
            form.row(p.body, "XP", "Experience", "", "number")
            form.row(p.body, "XP_Debt", "Experience debt", "Lost to deaths. 0 clears it.", "number")
            form.row(p.body, "IsDead", "Dead", "Turn off to revive.", "bool")
            form.row(p.body, "IsAbandoned", "Abandoned", "Turn off to bring back a character left on a prospect.", "bool")
            form.load({"XP": c.get("XP", 0), "XP_Debt": c.get("XP_Debt", 0), "IsDead": bool(c.get("IsDead")),
                       "IsAbandoned": bool(c.get("IsAbandoned"))})
            self.char_forms.append((c, form))
        self.money = Form()
        if f.profile is not None:
            p = t.Panel(self.scroll.body, "Account currencies")
            p.pack(fill="x", pady=(0, S(12)))
            for key, count in f.currencies().items():
                self.money.row(p.body, key, players.CURRENCIES.get(key, key), "", "number")
                self.money.load({key: count})
        self.save_bar.pack(fill="x", pady=(S(12), 0), before=self.scroll, side="bottom")

    def save_file(self):
        def number(name, text):
            if not str(text).strip().isdigit() or int(text) > 2_000_000_000:
                raise ValueError(f"{name} must be a whole number from 0 to 2,000,000,000.")
            return int(text)

        def work():
            edits = [(c, {k: v if isinstance(v, bool) else number(k, v) for k, v in form.changed().items()})
                     for c, form in self.char_forms]
            money = {k: number(players.CURRENCIES.get(k, k), v) for k, v in self.money.changed().items()}
            if not money and not any(e for _, e in edits):
                raise ValueError("Nothing has changed.")
            for c, e in edits:
                c.update(e)
            for k, v in money.items():
                self.char_file.set_currency(k, v)
            return self.char_file.save()
        if kept := self.app.attempt(work):
            for _, form in self.char_forms:
                form.mark_saved()
            self.money.mark_saved()
            self.app.note(f"Characters saved. The old files are in {kept}.")


# ======================================================================== rcon
class RconPage(Page):
    def build(self):
        self.heading("RCON commands", "Build a command, then send it through the game chat.")
        t.Notice(self, "Icarus has no RCON network port. Its RCON commands only work when typed in the in-game chat. "
                 "Send to game types them for you if Icarus is running on this PC. On the server machine, copy the "
                 "command instead.").pack(fill="x", pady=(0, S(14)))
        body = tk.Frame(self, bg=t.BG)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(1, weight=1)
        left = t.Panel(body, "Commands", 10)
        left.grid(row=0, column=0, rowspan=2, sticky="ns", padx=(0, S(14)))
        self.list = t.Table(left.body, [("name", "Command", 190), ("where", "Works in", 120)], self.pick, height=12)
        self.list.pack(fill="both", expand=True)
        where = {"both": "Everywhere", "prospect": "Open prospect", "lobby": "Lobby"}
        self.list.fill([(c.name, (c.name, where[c.where]), c, "") for c in console.COMMANDS])
        self.form = t.Panel(body, "Command")
        self.form.grid(row=0, column=1, sticky="new")
        self.info = t.label(self.form.body, "", color=t.MUTED, wrap="auto")
        self.info.pack(fill="x", pady=(0, S(10)))
        self.fields = tk.Frame(self.form.body, bg=t.PANEL)
        self.fields.pack(fill="x")
        self.preview = tk.Label(self.form.body, bg=t.INPUT, fg=t.accent(), font=t.font("mono"), anchor="w",
                                padx=S(12), pady=S(10))
        self.preview.pack(fill="x", pady=S(12))
        row = tk.Frame(self.form.body, bg=t.PANEL)
        row.pack(fill="x")
        self.buttons(row, ("Copy command", self.copy, "primary"), ("Send to game", self.send))
        log = t.Panel(body, "Sent", 10)
        log.grid(row=1, column=1, sticky="nsew", pady=(S(14), 0))
        self.history = t.Console(log.body, 4)
        self.history.pack(fill="both", expand=True)
        self.vars: dict[str, tk.StringVar] = {}
        self.shown = ""

    def on_show(self, command=None, values=None, **_):
        name = command or (self.list.tree.selection() or ("AdminLogin",))[0]
        self.list.tree.selection_set(name)
        self.list.tree.see(name)
        self.shown = ""
        self.pick(values)

    def pick(self, given=None):
        c = self.list.selected
        if not c or c.name == self.shown:
            return  # the list reports a selection again after on_show has handled it
        self.shown, given = c.name, given or {}
        for w in self.fields.winfo_children():
            w.destroy()
        self.info.configure(text=c.help)
        self.vars = {}
        for param in c.params:
            key = param.rstrip("?")
            var = self.vars[key] = tk.StringVar(value=given.get(key, ""))
            title = {"player": "SteamID or name", "type": "World or mission", "reason": "Reason (optional)",
                     "name": "Save name"}.get(key, key.capitalize())
            t.label(self.fields, title, "small", t.MUTED).pack(anchor="w", pady=(S(4), S(2)))
            if key == "password":
                var.set(ServerIni.load(self.s.ini_file).get("AdminPassword"))
                w = t.entry(self.fields, var, secret=True)
            elif key == "player":
                w = t.combo(self.fields, var, self.people(), readonly=False)
            elif key == "prospect":
                names = [p.stem for p in self.s.prospects.glob("*.json")] if self.s.prospects.is_dir() else []
                w = t.combo(self.fields, var, sorted(names), readonly=False)
            elif key == "type":
                w = t.combo(self.fields, var, [f"{i}  ({n})" for i, n in catalog.ALL], readonly=False)
            elif key == "difficulty":
                var.set(var.get() or "Medium")
                w = t.combo(self.fields, var, catalog.DIFFICULTIES)
            elif key == "hardcore":
                var.set(var.get() or "False")
                w = t.combo(self.fields, var, ["False", "True"])
            else:
                w = t.entry(self.fields, var)
            w.pack(fill="x")
            var.trace_add("write", lambda *_: self.update_preview())
        self.update_preview()

    def people(self):
        known = {m.steam_id: m.character or m.account for p in prospects.list_prospects(self.s.prospects)
                 for m in p.members if m.steam_id}
        if self.s.steam_names:
            known.update({i: name for i, name in players.known_names().items() if i in known})
        return [n for n in self.m.snapshot.names if n] + [f"{i}  ({n})" for i, n in known.items()]

    def command(self) -> str:
        values = {k: v.get() for k, v in self.vars.items()}
        for k in ("player", "type"):
            if k in values and "  (" in values[k]:
                values[k] = values[k].split("  (")[0]
        if values.get("difficulty") in catalog.DIFFICULTIES:
            values["difficulty"] = str(catalog.DIFFICULTIES.index(values["difficulty"]) + 1)
        if "type" in values and values.get("name", "").strip():
            prospects.check_name(values["name"], new_world=True)
        return console.build(self.list.selected.name, values)

    def update_preview(self):
        try:
            self.preview.configure(text=console.mask(self.command()), fg=t.accent())
        except Exception as e:
            self.preview.configure(text=str(e), fg=t.MUTED)

    def record(self, how, text):
        self.history.add([(time.strftime("%H:%M:%S  "), "time"), (f"{how}  ", "good"), (console.mask(text) + "\n", "hi")])

    def copy(self):
        if text := self.app.attempt(self.command):
            self.app.copy(text, console.mask(text))
            self.record("Copied", text)

    def send(self):
        text = self.app.attempt(self.command)
        if text:
            s = self.s
            self.app.run("relay", lambda: console.relay(text, s.relay_process, s.relay_chat_key, s.relay_delay_ms),
                         lambda _: self.record("Typed", text))


# =============================================================== configuration
class SaveBar(tk.Frame):
    def __init__(self, parent, save, reload):
        super().__init__(parent, bg=t.BG)
        self.save = t.Button(self, "Save changes", save, "primary")
        self.save.pack(side="right")
        self.undo = t.Button(self, "Undo", reload)
        self.undo.pack(side="right", padx=S(10))
        self.text = t.label(self, "", color=t.MUTED)
        self.text.pack(side="left", fill="x", expand=True)
        self.update(0)

    def update(self, n):
        self.text.configure(text=f"{n} unsaved change{'s' if n != 1 else ''}" if n else "Everything is saved",
                            fg=t.accent() if n else t.MUTED)
        self.save.enable(bool(n))
        self.undo.enable(bool(n))


LAUNCH_FIELDS = [
    ("server_name", "Server name", "Shown in the game's server list. Up to 64 characters.", "text"),
    ("port", "Game port", "UDP. Forward this on your router.", "number"),
    ("query_port", "Query port", "UDP. Also used by this app to see who is online.", "number"),
    ("multihome", "Bind to IP", "Only for machines with several addresses.", "text"),
    ("log_window", "Show a log window", "Opens the server's own console window.", "bool"),
    ("log_file", "Log file name", "Relative to Saved\\Logs. Empty uses Icarus.log.", "text"),
    ("abs_log", "Log file, full path", "Overrides the name above.", "text"),
    ("user_dir", "User folder", "Moves Saved somewhere else (-UserDir).", "text"),
    ("saved_dir_suffix", "Saved folder suffix", "Uses Saved_<suffix> instead of Saved.", "text"),
    ("extra_args", "Extra arguments", "Added to the end exactly as typed.", "text"),
]


def store(settings: Settings, values: dict) -> None:
    """Check every value against its type before changing anything."""
    ready = {}
    for key, value in values.items():
        kind = type(getattr(settings, key))
        try:
            ready[key] = value if kind is bool else kind(str(value).strip())
        except ValueError:
            raise ValueError(f"{key.replace('_', ' ').capitalize()} must be a whole number.") from None
    for key, value in ready.items():
        setattr(settings, key, value)


class ConfigPage(Page):
    def build(self):
        tools = self.heading("Configuration", "Read by the server when it starts.")
        self.buttons(tools, ("Open in Notepad", self.open_ini))
        self.bar = SaveBar(self, self.save, self.reload)
        self.bar.pack(side="bottom", fill="x", pady=(S(12), 0))
        self.warn = t.Notice(self, "")
        self.scroll = t.Scroll(self)
        self.scroll.pack(fill="both", expand=True)
        body = self.scroll.body
        body.columnconfigure((0, 1), weight=1, uniform="c")
        self.form = Form(self.changed)
        a, b = t.Panel(body, "ServerSettings.ini"), t.Panel(body, "Launch parameters")
        a.grid(row=0, column=0, sticky="nsew", padx=(0, S(14)))
        b.grid(row=0, column=1, sticky="nsew")
        for k in KEYS:
            kind = {"int": "number", "float": "number"}.get(k.kind, k.kind)
            self.form.row(a.body, "ini." + k.name, k.label, k.help, kind, width=20)
        for key, title, help, kind in LAUNCH_FIELDS:
            self.form.row(b.body, key, title, help, kind, width=20)
        t.label(b.body, "Command line", "small", t.MUTED).pack(anchor="w", pady=(S(12), S(3)))
        self.line = tk.Label(b.body, bg=t.INPUT, fg=t.accent(), font=t.font("mono"), anchor="w", justify="left",
                             padx=S(10), pady=S(10))
        self.line.pack(fill="x")
        self.line.bind("<Configure>", lambda e: self.line.configure(wraplength=e.width - S(24)))
        self.ready = True

    def on_show(self, **_):
        if not self.form.dirty():
            self.reload()

    def reload(self):
        ini = self.app.attempt(ServerIni.load, self.s.ini_file) or ServerIni()
        self.form.load({**{"ini." + k.name: ini.get_bool(k.name) if k.kind == "bool" else self.tidy(ini.get(k.name))
                           for k in KEYS}, **{f[0]: getattr(self.s, f[0]) for f in LAUNCH_FIELDS}})
        notes = ini.warnings() if self.s.ini_file.exists() else [
            f"{self.s.ini_file} does not exist yet. Saving creates it."]
        if notes:
            self.warn.set("\n".join(notes))
            self.warn.pack(fill="x", pady=(0, S(14)), before=self.scroll)
        else:
            self.warn.pack_forget()
        self.changed()

    @staticmethod
    def tidy(text):
        return text.rstrip("0").rstrip(".") if text.replace(".", "", 1).lstrip("-").isdigit() and "." in text else text

    def changed(self):
        if not getattr(self, "ready", False):
            return
        self.bar.update(len(self.form.changed()))
        try:
            draft = Settings(path=self.s.path, **{k: getattr(self.s, k) for k in (
                "server_dir", "config_dir", "saved_dir", "boot_mode", "boot_prospect")})
            store(draft, {f[0]: self.form.vars[f[0]].get() for f in LAUNCH_FIELDS})
            self.line.configure(text=f"{self.s.server_exe} {server.launch_arguments(draft)}", fg=t.accent())
        except Exception as e:
            self.line.configure(text=str(e), fg=t.RED)

    def save(self):
        changes = self.form.changed()
        ini_changes = {k[4:]: v for k, v in changes.items() if k.startswith("ini.")}

        def work():
            formatted = {k.name: format_value(k, ini_changes[k.name]) for k in KEYS if k.name in ini_changes}
            draft = Settings(path=self.s.path, server_dir=self.s.server_dir)
            launch = {k: v for k, v in changes.items() if not k.startswith("ini.")}
            store(draft, launch)
            server.launch_arguments(draft)
            if formatted:
                # Read the file again: the server may have written to it meanwhile.
                ini = ServerIni.load(self.s.ini_file)
                for k, v in formatted.items():
                    ini.set(k, v)
                backups.create(self.s, "config")
                ini.save(self.s.ini_file)
            store(self.s, launch)
            self.app.save_settings()
            return True
        if ini_changes and self.m.snapshot.pid and not t.confirm(
                self, "The server is running", "It reads this file only when it starts, and may write over your changes "
                "before then. Saving while it is stopped is safer.", "Save anyway"):
            return
        if self.app.attempt(work):
            self.app.note("Configuration saved." + (" Restart the server to use it." if self.m.snapshot.pid else ""))
            self.reload()

    def open_ini(self):
        if not self.s.ini_file.exists():
            self.app.problem(server.ServerError(f"{self.s.ini_file} does not exist yet."))
        else:
            os.startfile(self.s.ini_file)


# ====================================================================== update
class UpdatePage(Page):
    def build(self):
        self.heading("Update", "Installs and updates the server through Valve's SteamCMD.")
        p = t.Panel(self, "Icarus dedicated server")
        p.pack(fill="x", pady=(0, S(14)))
        row = tk.Frame(p.body, bg=t.PANEL)
        row.pack(fill="x")
        self.values = {}
        for key, name in (("here", "Installed build"), ("latest", "Latest build")):
            cell = tk.Frame(row, bg=t.PANEL)
            cell.pack(side="left", padx=(0, S(50)))
            t.label(cell, name, "small", t.MUTED).pack(anchor="w")
            self.values[key] = t.label(cell, "-", "stat")
            self.values[key].pack(anchor="w")
        self.verdict = t.label(p.body, "", color=t.MUTED, wrap="auto")
        self.verdict.pack(fill="x", pady=(S(8), S(12)))
        row = tk.Frame(p.body, bg=t.PANEL)
        row.pack(fill="x")
        self.b_update, self.b_check, self.b_cancel, self.b_steam = self.buttons(
            row, ("Update server", self.update_server, "primary"), ("Check for updates", self.check),
            ("Cancel update", self.cancel, "danger"), ("Install SteamCMD", self.install))
        log = t.Panel(self, "SteamCMD output", 10)
        log.pack(fill="both", expand=True)
        self.log = t.Console(log.body)
        self.log.pack(fill="both", expand=True)
        self.latest, self.latest_error = "", ""
        self.base = ""  # the installed build that `latest` was compared with
        self.asked = (None, 0.0)  # what was asked for, and when
        self.announced = ""

    def what(self):
        return self.s.app_id, self.s.beta_branch

    def available(self) -> str:
        """The newer build, if there is one."""
        here = self.m.snapshot.build
        known = self.asked[0] == self.what() and here and here == self.base
        return self.latest if known and self.latest != here else ""

    def due(self, every, retry) -> bool:
        if self.asked[0] != self.what():
            self.latest = ""
            return True
        age, moved = time.time() - self.asked[1], self.latest and self.m.snapshot.build != self.base
        return age > (every if self.latest and not moved else retry)

    def on_show(self, **_):
        if self.due(600, 30):
            self.check(loud=False)

    def keep_checking(self, snap):
        """Called every second, on any page."""
        if self.s.check_updates and snap.build and not self.m.busy and "server" not in self.app.jobs and \
                self.due(3600, 300):
            self.check(loud=False)

    def on_tick(self, snap):
        have = Path(self.s.steamcmd_path).is_file()
        jobs, updating = self.app.jobs, self.m.updating is not None
        idle = not {"server", "steam"} & jobs and not self.m.busy
        self.b_update.enable(have and idle and not snap.pid, "Update server" if snap.build else "Install server")
        self.b_check.enable("steam" not in jobs and not updating)
        self.b_cancel.enable(updating)
        self.b_steam.enable(not have and "steam" not in jobs, "SteamCMD is installed" if have else "Install SteamCMD")
        self.values["here"].configure(text=snap.build or "Not found")
        self.values["latest"].configure(text=self.latest or ("Checking..." if "steam" in jobs else "Unknown"))
        if "steam" in jobs:
            text = "Working with Steam. This can take a minute."
        elif updating:
            text = "Updating. Prospects and settings are not touched."
        elif self.latest and snap.build:
            text = "The server is up to date." if not self.available() else \
                "An update is available." + (" Close the server to install it." if snap.pid else "")
        elif self.latest_error:
            text = self.latest_error
        else:
            text = f"Installs to {self.s.root}."
        if not have and "steam" not in jobs:
            text += f" SteamCMD was not found at {self.s.steamcmd_path}. Install it, or set its path under Settings."
        self.verdict.configure(text=text, fg=t.accent() if "available" in text else t.MUTED)

    def steam_line(self, text):
        self.log.add([(text + "\n", "error" if "error" in text.lower() else "good" if "Success" in text else "")])

    def update_server(self):
        self.log.clear()
        self.app.run("server", self.m.update)

    def updated(self, build):
        """After any update, also one during a launch or a restart."""
        if build.isdigit():  # Steam has just installed its latest build, so there is nothing to ask
            self.latest, self.latest_error, self.base = build, "", build
            self.asked = (self.what(), time.time())
        else:
            self.asked = (None, 0.0)

    def check(self, loud=True):
        """Runs by itself when the page opens. Then a failure shows on the page, not in a dialog."""
        base = self.m.snapshot.build

        def ask():
            try:
                return steam.latest_build(self.s), ""
            except (steam.SteamError, OSError) as e:
                if loud:
                    raise
                return "", str(e)

        def answer(result):
            if started < self.asked[1]:
                return  # an update has finished since, and knows better
            (self.latest, self.latest_error), self.base = result, base
            if (new := self.available()) and new != self.announced:
                self.announced = new
                self.m.on_event("update", new)
        if "steam" not in self.app.jobs:
            started = time.time()
            self.asked = (self.what(), started)
            self.app.run("steam", ask, answer)

    def cancel(self):
        if t.confirm(self, "Cancel the update?", "The server may not start until an update has finished.",
                     "Cancel update", "danger"):
            self.m.cancel_update()

    def install(self):
        if t.confirm(self, "Install SteamCMD?", f"Downloads SteamCMD from Valve (under 1 MB) and saves it as "
                     f"{self.s.steamcmd_path}. It fetches the rest of itself on first use.", "Download"):
            self.app.run("steam", lambda: steam.install_steamcmd(self.s), lambda p: self.app.note(f"Installed {p}."))


# ======================================================================== mods
class ModsPage(Page):
    def build(self):
        tools = self.heading("Mods", "Pak files the server loads when it starts. Players usually need the same ones.")
        self.buttons(tools, ("Add mods", self.add, "primary"), ("Open folder", self.open), ("Refresh", self.on_show))
        self.table = t.Table(self, [("name", "Name", 420), ("state", "Status", 190), ("when", "Changed", 150),
                                    ("size", "Size", 90)], self.selected, self.flip,
                             empty="No mods installed.\nAdd a .pak file, or a .zip that holds one.")
        self.table.pack(fill="both", expand=True)
        row = tk.Frame(self, bg=t.BG)
        row.pack(fill="x", pady=(S(14), 0))
        self.b_flip, self.b_remove = self.buttons(row, ("Turn off", self.flip), ("Remove", self.remove, "danger"))
        self.hint = t.label(row, "", "small", t.MUTED)
        self.hint.pack(side="right")
        self.shown = None
        self.selected()

    def on_show(self, **_):
        self.app.run("mods", lambda: mods.list_mods(self.s), self.fill)

    def status(self, mod) -> str:
        tail, running = self.m.tail, bool(self.m.snapshot.pid)
        loaded = running and mod.name.casefold() in tail.mods
        if running and tail.paks_seen:
            return ("Loaded" if loaded else "Loads after a restart") if mod.enabled else \
                "Off after a restart" if loaded else "Off"
        return "On" if mod.enabled else "Off"

    def fill(self, found):
        self.found, self.shown = found, self.key()
        self.table.fill([(m.path.name, (m.name, self.status(m), server.describe_time(m.modified), size_text(m.size)), m,
                          "live" if self.status(m) == "Loaded" else "") for m in found])
        self.selected()

    def key(self):
        return self.m.snapshot.pid, self.m.tail.paks_seen, len(self.m.tail.mods)

    def on_tick(self, snap):
        if self.shown is not None and self.key() != self.shown:
            self.fill(self.found)
        self.hint.configure(text="Close the server to turn mods off or remove them."
                            if self.m.busy or snap.state != server.OFFLINE else
                            "A game update can break mods. Turn them off if the server stops starting.")

    def selected(self):
        m = self.table.selected
        self.b_flip.enable(m is not None, "Turn on" if m and not m.enabled else "Turn off")
        self.b_remove.enable(m is not None)

    def open(self):
        if self.s.exe.is_file():
            self.s.mods.mkdir(parents=True, exist_ok=True)
        open_folder(self.app, self.s.mods)

    def job(self, work, note):
        def run():
            if self.m.in_use():
                raise mods.ModError("Close the server first. It keeps its mod files open while it runs.")
            return work()
        self.app.run("edit", run, lambda _: (self.app.note(note), self.on_show()))

    def add(self):
        picked = filedialog.askopenfilenames(title="Add mods", filetypes=[("Mods", "*.pak *.zip"), ("All files", "*.*")])
        if picked:
            self.install([Path(p) for p in picked])

    def install(self, paths):
        if not self.s.exe.is_file():
            self.app.problem(mods.ModError(f"There is no Icarus server in {self.s.root}. Check the folder in Settings."))
            return
        sources = self.app.attempt(lambda: [f for p in paths for f in mods.read_sources(p)])
        if not sources:
            return
        note = "Mods added. They load when the server next starts."
        again = mods.existing(self.s, sources)
        if not again:
            self.app.run("edit", lambda: mods.install(self.s, sources), lambda _: (self.app.note(note), self.on_show()))
        elif t.confirm(self, "Replace these mods?", ", ".join(again) + " already installed. The old files are replaced.",
                       "Replace", "danger"):
            self.job(lambda: mods.install(self.s, sources), note)

    def flip(self):
        if m := self.table.selected:
            self.job(lambda: mods.set_enabled(m, not m.enabled), f"{m.name} is {'off' if m.enabled else 'on'}.")

    def remove(self):
        m = self.table.selected
        if t.confirm(self, "Remove this mod?", f"{m.path.name} is deleted for good. Worlds that use it may lose items. To "
                     "keep the file, turn it off instead.", "Remove mod", "danger"):
            self.job(lambda: mods.remove(m), f"{m.name} removed.")


# ===================================================================== backups
REASONS = {"manual": "Manual", "auto": "Automatic", "launch": "Before launch", "update": "Before update",
           "edit": "Before an edit", "delete": "Before a delete", "config": "Before a config change",
           "pre-restore": "Before a restore"}


class BackupsPage(Page):
    def build(self):
        tools = self.heading("Backups", "Prospects, server settings, and the admin and ban lists.")
        self.buttons(tools, ("Back up now", self.create, "primary"),
                     ("Open folder", lambda: open_folder(self.app, self.s.backups)), ("Refresh", self.on_show))
        self.table = t.Table(self, [("worlds", "Prospects", 380), ("when", "Made", 160), ("why", "Reason", 190),
                                    ("size", "Size", 90)], self.selected, empty="No backups yet.")
        self.table.pack(fill="both", expand=True)
        row = tk.Frame(self, bg=t.BG)
        row.pack(fill="x", pady=(S(14), 0))
        self.acts = self.buttons(row, ("Restore a prospect", self.restore, "primary"),
                                 ("Restore settings and lists", self.restore_config), ("Delete backup", self.delete,
                                                                                       "danger"))
        self.info = t.label(row, "", "small", t.MUTED)
        self.info.pack(side="right")

    def on_show(self, **_):
        s = self.s
        self.info.configure(text=f"Automatic: every {s.auto_backup_minutes} minutes while a prospect is open, newest "
                                 f"{s.auto_backup_keep} kept" if s.auto_backup else "Automatic backups are off")
        self.app.run("backups", lambda: backups.list_archives(s), self.fill)

    def fill(self, archives):
        self.table.fill([(a.path.name, (", ".join(a.prospects) or "Settings only", a.created.strftime("%Y-%m-%d %H:%M"),
                                        REASONS.get(a.reason, a.reason), size_text(a.size)), a, "") for a in archives])
        self.selected()

    def selected(self):
        a = self.table.selected
        self.acts[0].enable(bool(a and a.prospects))
        self.acts[1].enable(bool(a))
        self.acts[2].enable(bool(a))

    def create(self):
        def done(path):
            self.app.note(f"Backup saved: {path.name}" if path else "There is nothing to back up yet.",
                          "info" if path else "error")
            self.on_show()
        self.app.run("edit", lambda: backups.create(self.s), done)

    def restore(self):
        a = self.table.selected
        d = t.Dialog(self, "Restore a prospect", "danger")
        t.label(d.body, f"From {a.created:%Y-%m-%d %H:%M}. The current files are backed up first.", color=t.MUTED,
                wrap=460).pack(fill="x", pady=(0, S(10)))
        var = tk.StringVar(value=a.prospects[0])
        t.combo(d.body, var, a.prospects, width=40).pack(fill="x")
        t.Button(d.buttons, "Restore", lambda: d.close_with(var.get()), "danger").pack(side="right")
        t.Button(d.buttons, "Cancel", d.destroy).pack(side="right", padx=S(10))
        if name := d.show():
            self.do("Restoring a prospect", lambda: backups.restore_prospect(self.s, a.path, name), f"{name} restored.")

    def restore_config(self):
        a = self.table.selected
        if t.confirm(self, "Restore settings and lists?", "ServerSettings.ini, the admin list and the ban list go back "
                     f"to {a.created:%Y-%m-%d %H:%M}. The current ones are backed up first.", "Restore", "danger"):
            self.do("Restoring settings", lambda: backups.restore_config(self.s, a.path), "Settings and lists restored.")

    def do(self, action, work, note):
        def job():
            self.m.require_stopped(action)
            return work()
        self.app.run("edit", job, lambda _: (self.app.note(note), self.on_show()))

    def delete(self):
        a = self.table.selected
        if t.confirm(self, "Delete this backup?", f"{a.path.name} is deleted for good.", "Delete backup", "danger"):
            self.app.attempt(a.path.unlink)
            self.on_show()


# ==================================================================== settings
SETTINGS = [
    ("Folders", [
        ("server_dir", "Server folder", "The folder that holds IcarusServer.exe.", "folder"),
        ("config_dir", "Config folder", "", "folder"),
        ("saved_dir", "Saved folder", "", "folder"),
        ("backup_dir", "Backup folder", "", "folder"),
        ("steamcmd_path", "SteamCMD", "Path to steamcmd.exe.", "file")]),
    ("Automation", [
        ("auto_restart", "Restart after a crash", "Resumes the prospect that was open.", "bool"),
        ("auto_restart_limit", "Crash limit", "Stops trying after this many crashes in 30 minutes.", "number"),
        ("daily_restart", "Restart every day", "Only when nobody is online and the world has been saved. This app must "
         "be open.", "bool"),
        ("daily_restart_time", "Restart time", "This PC's clock, 24 hours, such as 05:00.", "number"),
        ("daily_restart_hours", "Keep trying for (hours)", "If players are online then, it waits this long for them to "
         "leave.", "number"),
        ("daily_restart_update", "Update during the restart", "Only if a new version is out.", "bool"),
        ("backup_before_launch", "Back up before launch", "", "bool"),
        ("check_updates", "Look for new server versions", "Every hour. Overview tells you when one is out.", "bool"),
        ("update_before_launch", "Update at launch", "Also on a safe restart. Only if a new version is out.", "bool"),
        ("auto_backup", "Automatic backups", "Only while a prospect is open and has been saved.", "bool"),
        ("auto_backup_minutes", "Minutes between backups", "At least 5.", "number"),
        ("auto_backup_keep", "Automatic backups to keep", "Other backups are never removed.", "number"),
        ("close_wait_minutes", "Safe shutdown wait (minutes)", "How long to wait for the prospect to close.", "number"),
        ("close_grace_seconds", "Exit wait (seconds)", "Before Windows ends the process.", "number")]),
    ("Steam", [
        ("app_id", "App ID", "2089300 is the Icarus dedicated server.", "number"),
        ("beta_branch", "Beta branch", "Empty for the public version.", "text"),
        ("beta_password", "Beta password", "", "secret"),
        ("validate_on_update", "Check all files when updating", "Slower, but repairs damaged files.", "bool"),
        ("backup_before_update", "Back up before update", "", "bool")]),
    ("Windows notifications", [
        ("notify_server", "Server ready", "When players can join.", "bool"),
        ("notify_players", "Prospectors", "When somebody joins or leaves.", "bool"),
        ("notify_problems", "Problems", "Crashes, failed restarts and high memory use.", "bool"),
        ("notify_updates", "New version", "When a server update is out.", "bool"),
        ("memory_alert_gb", "Memory warning (GB)", "0 turns this warning off.", "number")]),
    ("Game chat relay", [
        ("relay_process", "Game program", "Icarus on this PC.", "text"),
        ("relay_chat_key", "Chat key", "The key that opens chat in the game. None if it is already open.", "choice"),
        ("relay_delay_ms", "Pause between steps (ms)", "Raise this if the game misses letters.", "number")]),
    ("Monitoring", [
        ("query_host", "Query address", "Use the server's IP to watch it from another PC.", "text"),
        ("poll_seconds", "Check every (seconds)", "", "number"),
        ("steam_names", "Look up Steam names", "Asks Steam for the public names of your players. Icarus only records "
         "character names.", "bool"),
        ("log_lines", "Log lines to keep", "Applies after a restart of this app.", "number"),
        ("server_exe", "Launch program", "Relative to the server folder.", "text"),
        ("server_process", "Server process", "The process this app watches and stops.", "text"),
        ("lobby_pattern", "Lobby log pattern", "Regular expression that means the lobby is open.", "text"),
        ("map_pattern", "Map log pattern", "Regular expression. Group 1 is the map name.", "text"),
        ("join_pattern", "Join log pattern", "Regular expression. Group 1 is the player name.", "text")]),
    ("Appearance", [("accent", "Accent colour", "A hex value such as #F2A51E. Applies after a restart of this app.",
                     "text")]),
]


class SettingsPage(Page):
    def build(self):
        self.heading("Settings", f"Saved in {self.s.path}")
        self.bar = SaveBar(self, self.save, self.reload)
        self.bar.pack(side="bottom", fill="x", pady=(S(12), 0))
        scroll = t.Scroll(self)
        scroll.pack(fill="both", expand=True)
        self.form = Form(lambda: self.bar.update(len(self.form.changed())))
        self.keys = []
        for title, rows in SETTINGS:
            p = t.Panel(scroll.body, title)
            p.pack(fill="x", pady=(0, S(14)))
            for key, name, help, kind in rows:
                keys = ["Enter", "T", "Y", "/", "Tab", "`", "None"] if key == "relay_chat_key" else None
                self.form.row(p.body, key, name, help, kind, keys, width=34 if kind == "text" else 24)
                self.keys.append(key)

    def on_show(self, **_):
        if not self.form.dirty():
            self.reload()

    def reload(self):
        self.form.load({k: getattr(self.s, k) for k in self.keys})
        for key, path in (("config_dir", self.s.config), ("saved_dir", self.s.saved), ("backup_dir", self.s.backups)):
            self.form.helps[key].configure(text=f"In use: {path}" + ("" if getattr(self.s, key) else
                                                                    ". Leave empty to follow the server folder."))

    def save(self):
        import re
        changes = self.form.changed()

        def work():
            for key in ("lobby_pattern", "map_pattern", "join_pattern"):
                if key in changes:
                    try:
                        groups = re.compile(changes[key]).groups
                    except re.error as e:
                        raise ValueError(f"The {key.replace('_', ' ')} is not a valid regular expression: {e}") from None
                    if key != "lobby_pattern" and not groups:
                        raise ValueError(f"The {key.replace('_', ' ')} needs a group in brackets.")
            if "accent" in changes and not re.fullmatch(r"#[0-9A-Fa-f]{6}", changes["accent"].strip()):
                raise ValueError("The accent colour must look like #F2A51E.")
            for key in changes:
                if type(getattr(self.s, key)) is int and not str(changes[key]).strip().isdigit():
                    raise ValueError(f"{key.replace('_', ' ').capitalize()} must be a whole number.")
            if "daily_restart_time" in changes and not server.parse_time(changes["daily_restart_time"]):
                raise ValueError("The restart time must look like 05:00.")
            store(self.s, changes)
            self.app.save_settings()
            return True
        if self.app.attempt(work):
            self.reload()
            self.bar.update(0)
            self.app.note("Settings saved.")


PAGES = [("overview", "Overview", Overview), ("prospects", "Prospects", ProspectsPage),
         ("prospectors", "Prospectors", ProspectorsPage), ("rcon", "RCON", RconPage),
         ("config", "Configuration", ConfigPage), ("update", "Update", UpdatePage),
         ("mods", "Mods", ModsPage), ("backups", "Backups", BackupsPage), ("settings", "Settings", SettingsPage)]
