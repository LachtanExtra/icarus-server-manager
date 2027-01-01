"""The main window: header, navigation, page switching, background work."""

from __future__ import annotations

import math
import queue
import random
import sys
import threading
import time
import tkinter as tk
import traceback
from datetime import datetime
from pathlib import Path

from .. import APP_NAME, __version__, notify, server
from ..settings import Settings
from . import theme as t
from .theme import S

STATE_TEXT = {server.OFFLINE: ("Offline", t.FAINT), server.STARTING: ("Starting", t.CYAN),
              server.LOBBY: ("In lobby", t.CYAN), server.PROSPECT: ("Prospect open", t.GREEN),
              server.CLOSING: ("Waiting to close", t.RED), server.STOPPING: ("Stopping", t.RED)}

EVENT_TEXT = {"join": "{} joined.", "leave": "{} left.", "update": "Server build {} is out.",
              "updated": "Server updated to build {}."}


def duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    d, h, m = seconds // 86400, seconds // 3600 % 24, seconds // 60 % 60
    return f"{d}d {h}h" if d else f"{h}h {m:02}m" if h else f"{m}m {seconds % 60:02}s"


class Header(tk.Canvas):
    """A ridge line under a planet, drawn once per window size."""

    def __init__(self, parent):
        super().__init__(parent, height=S(104), bg=t.RAIL, highlightthickness=0)
        self.status, self.detail, self.color = "Offline", "", t.FAINT
        self.bind("<Configure>", lambda _: self.draw())

    def draw(self) -> None:
        self.delete("all")
        w, h = self.winfo_width(), S(104)
        floor, a = h - S(10), t.accent()
        rnd = random.Random(11)
        for _ in range(w // S(11)):
            self.create_rectangle(*(p := (rnd.randrange(w), rnd.randrange(floor)))[:2], p[0] + 1, p[1] + 1,
                                  fill=t.blend(t.RAIL, t.TEXT, rnd.random() * 0.45), width=0)
        cx, cy, r = int(w * 0.62), S(92), S(74)
        for i in range(7, 0, -1):
            g = r + i * S(5)
            self.create_oval(cx - g, cy - g, cx + g, cy + g, fill=t.blend(t.RAIL, a, 0.035 * (8 - i)), width=0)
        self.create_oval(cx - r, cy - r, cx + r, cy + r, fill=t.blend(t.RAIL, a, 0.62), width=0)
        for k in range(5):
            y = cy - r + S(16 + k * 14)
            half = math.sqrt(max(0, r * r - (y - cy) ** 2))
            self.create_line(cx - half, y, cx + half * (0.2 + 0.18 * k), y, fill=t.blend(t.RAIL, a, 0.42), width=S(3))
        for depth, (base, height, color) in enumerate(((58, 30, t.blend(t.RAIL, a, 0.2)),
                                                       (76, 26, t.blend(t.RAIL, a, 0.1)), (90, 16, t.BG))):
            r2, x, pts = random.Random(30 + depth), 0, [0, floor]
            while x <= w + S(40):
                pts += [x, S(base) - r2.randrange(S(height))]
                x += r2.randrange(S(14), S(46))
            self.create_polygon(pts + [w, floor], fill=color, width=0)
        t.hazard(self, 0, floor, w, S(10), a, S(30))
        self.create_text(S(26), S(40), text="ICARUS", font=t.font("hero"), fill=t.TEXT, anchor="w")
        self.create_text(S(28), S(74), text="Server manager", font=t.font("head"), fill=a, anchor="w")
        self.draw_status()

    def set(self, status: str, detail: str, color: str) -> None:
        if (status, detail, color) != (self.status, self.detail, self.color):
            self.status, self.detail, self.color = status, detail, color
            self.draw_status()

    def draw_status(self) -> None:
        self.delete("status")
        w = self.winfo_width()
        width = max(S(190), t.font("title").measure(self.status) + S(58), t.font("small").measure(self.detail) + S(58))
        x, y, h = w - width - S(22), S(18), S(62)
        pts = [v + (x if i % 2 == 0 else y) for i, v in enumerate(t.clipped(width, h, S(12)))]
        self.create_polygon(pts, fill=t.PANEL, outline=t.LINE_HI, tags="status")
        self.create_polygon(x + S(14), y + S(14), x + S(22), y + S(14), x + S(22), y + h - S(14), x + S(14),
                            y + h - S(14), fill=self.color, width=0, tags="status")
        self.create_text(x + S(36), y + S(22), text=self.status, font=t.font("title"), fill=t.TEXT, anchor="w",
                         tags="status")
        self.create_text(x + S(36), y + S(46), text=self.detail, font=t.font("small"), fill=t.MUTED, anchor="w",
                         tags="status")


class NavItem(tk.Canvas):
    def __init__(self, parent, text, command):
        super().__init__(parent, height=S(46), width=S(196), bg=t.RAIL, highlightthickness=0, cursor="hand2",
                         takefocus=1)
        self.text, self.active, self.hover = text, False, False
        self.bind("<Configure>", lambda _: self.draw())
        self.bind("<Enter>", lambda _: (setattr(self, "hover", True), self.draw()))
        self.bind("<Leave>", lambda _: (setattr(self, "hover", False), self.draw()))
        self.bind("<FocusIn>", lambda _: self.draw())
        self.bind("<FocusOut>", lambda _: self.draw())
        for seq in ("<Button-1>", "<Return>", "<space>"):
            self.bind(seq, lambda _: command())

    def draw(self) -> None:
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if self.active:
            self.create_polygon(0, 0, w - S(16), 0, w - S(4), h - 1, 0, h - 1, fill=t.RAISED, width=0)
            self.create_rectangle(0, 0, S(5), h, fill=t.accent(), width=0)
        if self.focus_get() is self:
            self.create_rectangle(S(8), S(5), w - S(20), h - S(6), outline=t.LINE_HI)
        self.create_text(S(24), h // 2, text=self.text, font=t.font("nav"), anchor="w",
                         fill=t.TEXT if self.active or self.hover else t.MUTED)


class App(tk.Tk):
    def __init__(self, settings: Settings):
        t.enable_dpi_awareness()
        super().__init__()
        self.withdraw()
        self.s = settings
        t.setup(self, settings.accent)
        self.title(APP_NAME)
        w = min(S(1320), self.winfo_screenwidth() - S(40))
        h = min(S(860), self.winfo_screenheight() - S(90))
        self.geometry(f"{w}x{h}+{(self.winfo_screenwidth() - w) // 2}+{max(0, (self.winfo_screenheight() - h) // 3)}")
        self.minsize(min(w, S(1120)), min(h, S(700)))
        self._set_icon()

        self.messages: queue.Queue = queue.Queue()
        self.event_log: list[tuple[str, str, str]] = []
        self.jobs: set[str] = set()
        self.manager = server.ServerManager(settings, lambda kind, text: self.messages.put(("event", kind, text)))

        self.header = Header(self)
        self.header.pack(fill="x")
        main = tk.Frame(self, bg=t.BG)
        main.pack(fill="both", expand=True)
        rail = tk.Frame(main, bg=t.RAIL)
        rail.pack(side="left", fill="y")
        self.footer = tk.Label(self, bg=t.RAIL, fg=t.MUTED, font=t.font("small"), anchor="w", padx=S(24), pady=S(6))
        self.footer.pack(fill="x", side="bottom", before=main)
        self.area = tk.Frame(main, bg=t.BG)
        self.area.pack(side="left", fill="both", expand=True, padx=S(20), pady=S(18))

        from .pages import PAGES
        self.pages, self.nav, self.current = {}, {}, ""
        tk.Frame(rail, bg=t.RAIL, height=S(12)).pack()
        for key, title, cls in PAGES:
            item = NavItem(rail, title, lambda k=key: self.show(k))
            item.pack(fill="x", pady=S(1))
            self.nav[key] = item
            self.pages[key] = cls(self.area, self)
        t.label(rail, f"Version {__version__}", "small", t.FAINT).pack(side="bottom", padx=S(24), pady=S(12), fill="x")

        self.tray = None
        self.update_tray()
        self.protocol("WM_DELETE_WINDOW", self.quit_app)
        self.show("overview")
        self.manager.start_watching()
        self.after(100, self._drain)
        self.after(200, self._tick)
        self.deiconify()
        t.dark_title_bar(self)

    def _set_icon(self) -> None:
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
        self.icon_file = str(base / "assets" / "icon.ico")
        try:
            self.iconbitmap(default=self.icon_file)
        except tk.TclError:
            pass

    # ---- notifications -------------------------------------------------
    def update_tray(self) -> None:
        """The tray icon is there only while notifications are on; Windows needs it to show them."""
        wanted = any((self.s.notify_server, self.s.notify_players, self.s.notify_problems, self.s.notify_updates))
        if wanted and not self.tray:
            self.tray = notify.Tray(APP_NAME, self.icon_file, lambda: self.messages.put(("raise",)))
        elif not wanted and self.tray:
            self.tray.close()
            self.tray = None

    def _notify(self, kind: str, text: str) -> None:
        on, title, level = {"ready": (self.s.notify_server, "Server ready", notify.INFO),
                            "join": (self.s.notify_players, "Prospector joined", notify.INFO),
                            "leave": (self.s.notify_players, "Prospector left", notify.INFO),
                            "warn": (self.s.notify_problems, "High memory use", notify.WARNING),
                            "update": (self.s.notify_updates, "New server version", notify.INFO),
                            "error": (self.s.notify_problems, "Server problem", notify.ERROR),
                            }.get(kind, (False, "", 0))
        if on and self.tray:
            self.tray.show(title, text, level)

    def raise_window(self) -> None:
        self.deiconify()
        self.lift()
        self.focus_force()

    # ---- pages ---------------------------------------------------------
    def show(self, key: str, **options) -> None:
        if self.current:
            self.pages[self.current].pack_forget()
            self.nav[self.current].active = False
            self.nav[self.current].draw()
        self.current = key
        self.nav[key].active = True
        self.nav[key].draw()
        page = self.pages[key]
        page.pack(fill="both", expand=True)
        page.on_show(**options)
        page.on_tick(self.manager.snapshot)

    # ---- background work -----------------------------------------------
    def run(self, name: str, work, done=None, quiet: bool = False) -> None:
        """Run `work` off the interface thread. Errors open a dialog."""
        if name in self.jobs:
            return
        self.jobs.add(name)

        def target():
            try:
                self.messages.put(("done", name, done, work()))
            except Exception as e:
                traceback.print_exc()
                self.messages.put(("failed", name, quiet, e))
        threading.Thread(target=target, daemon=True).start()

    def _drain(self) -> None:
        try:
            for _ in range(200):
                kind, *rest = self.messages.get_nowait()
                if kind == "event":
                    self._event(*rest)
                    self._notify(rest[0], EVENT_TEXT.get(rest[0], "{}").format(rest[1] or "A player"))
                elif kind == "raise":
                    self.raise_window()
                else:
                    self.jobs.discard(rest[0])
                    if kind == "done":
                        if rest[1]:
                            rest[1](rest[2])
                    elif not rest[1]:
                        self.problem(rest[2])
                    self.pages[self.current].on_tick(self.manager.snapshot)
        except queue.Empty:
            pass
        finally:
            self.after(80, self._drain)

    def _event(self, kind: str, text: str) -> None:
        if kind == "steam":
            self.pages["update"].steam_line(text)
            return
        if kind == "updated":
            self.pages["update"].updated(text)
        text = EVENT_TEXT.get(kind, "{}").format(text or "A player")
        stamp = datetime.now().strftime("%H:%M:%S")
        self.event_log.append((stamp, kind, text))
        self.pages["overview"].add_event(stamp, kind, text)
        self.footer.configure(text=f"{stamp}   {text}", fg=t.RED if kind == "error" else t.MUTED)

    def note(self, text: str, kind: str = "info") -> None:
        self._event(kind, text)

    def problem(self, error: Exception) -> None:
        text = str(error) or type(error).__name__
        if isinstance(error, PermissionError):
            text = f"Windows refused access to {error.filename or 'a file'}. Check the folder's permissions."
        elif isinstance(error, FileNotFoundError) and error.filename:
            text = f"{error.filename} was not found."
        self.note(text, "error")
        t.message(self, "That did not work", text, "danger")

    def attempt(self, action, *args):
        """Run a quick action now; show a dialog if it fails."""
        try:
            return action(*args)
        except Exception as e:
            self.problem(e)
            return None

    def _tick(self) -> None:
        try:
            snap = self.manager.snapshot
            text, color = STATE_TEXT[snap.state]
            busy = {"updating": "Updating", "launching": "Launching"}.get(self.manager.busy)
            if busy:
                text, color = busy, t.accent()
            if snap.info:
                detail = f"{snap.info.players} of {snap.info.max_players} prospectors"
            elif snap.pid:
                detail = "No answer on the query port yet"
            else:
                detail = "No server process found" if not self.s.is_network_path else "Watching by query only"
            self.header.set(text, detail, color)
            self.pages["update"].keep_checking(snap)
            self.pages[self.current].on_tick(snap)
        finally:
            self.after(1000, self._tick)

    def copy(self, text: str, what: str = "") -> None:
        self.clipboard_clear()
        self.clipboard_append(text)
        self.note(f"Copied {what or 'to the clipboard'}.")

    def save_settings(self) -> None:
        self.s.save()
        self.update_tray()
        self.manager.refresh()

    def quit_app(self) -> None:
        dirty = [title for key, title in (("config", "Configuration"), ("settings", "Settings"))
                 if self.pages[key].form.dirty()]
        if dirty and not t.confirm(self, "Unsaved changes", f"{' and '.join(dirty)} has changes you have not saved.",
                                   "Discard and quit", "danger"):
            return
        if self.manager.updating:
            if not t.confirm(self, "Update in progress", "Quitting now stops the update. The server may not start until "
                             "you run it again.", "Stop update and quit", "danger"):
                return
            self.manager.cancel_update()
        elif self.manager.restarting:
            if not t.confirm(self, "Restart in progress", "If you quit now, the server may stay closed.", "Quit anyway",
                             "danger"):
                return
        elif self.manager.snapshot.state == server.CLOSING:
            if not t.confirm(self, "Shutdown is waiting", "If you quit now, the server keeps running and nothing will "
                             "close it.", "Quit anyway", "danger"):
                return
        self.manager.shutdown_watching()
        self.destroy()

    def destroy(self) -> None:
        if getattr(self, "tray", None):
            self.tray.close()
            self.tray = None
        super().destroy()


def uptime(started: float) -> str:
    return duration(time.time() - started) if started else "-"
