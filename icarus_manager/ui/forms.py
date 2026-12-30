"""Settings forms that know which fields have unsaved changes."""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog

from . import theme as t
from .theme import S


class Form:
    def __init__(self, on_change=None):
        self.vars: dict[str, tk.Variable] = {}
        self.loaded: dict[str, object] = {}
        self.helps: dict[str, tk.Label] = {}
        self.on_change = on_change

    def variable(self, key: str, boolean: bool = False) -> tk.Variable:
        var = tk.BooleanVar() if boolean else tk.StringVar()
        self.vars[key] = var
        self.loaded[key] = var.get()
        var.trace_add("write", lambda *_: self.on_change and self.on_change())
        return var

    def load(self, values: dict[str, object]) -> None:
        for key, value in values.items():
            if key in self.vars:
                value = value if isinstance(value, bool) else str(value)
                self.loaded[key] = value
                self.vars[key].set(value)

    def changed(self) -> dict[str, object]:
        return {k: v.get() for k, v in self.vars.items() if v.get() != self.loaded[k]}

    def dirty(self) -> bool:
        return bool(self.changed())

    def mark_saved(self) -> None:
        self.loaded = {k: v.get() for k, v in self.vars.items()}

    # ---- rows ----------------------------------------------------------
    def row(self, parent, key, title, help="", kind="text", values=None, width=24):
        """One labelled setting: name and help on the left, control on the right."""
        box = tk.Frame(parent, bg=parent["bg"])
        box.pack(fill="x", pady=S(7))
        if kind == "bool":
            t.Toggle(box, self.variable(key, True)).pack(side="right", padx=(S(14), 0))
        elif kind in ("folder", "file"):
            side = tk.Frame(box, bg=parent["bg"])
            var = self.variable(key)
            t.Button(side, "Browse", lambda: self._browse(var, kind), small=True).pack(side="right", padx=(S(8), 0))
            t.entry(side, var, mono=True, width=38).pack(side="right", fill="x", expand=True)
            side.pack(side="right", padx=(S(14), 0))
        elif kind == "choice":
            t.combo(box, self.variable(key), values, width=width).pack(side="right", padx=(S(14), 0))
        elif kind == "secret":
            side = tk.Frame(box, bg=parent["bg"])
            var = self.variable(key)
            e = t.entry(side, var, secret=True, width=width - 6)
            show = t.Button(side, "Show", lambda: None, width=58, small=True)

            def flip():
                hidden = bool(e["show"])
                e.configure(show="" if hidden else "\u2022")
                show.enable(True, "Hide" if hidden else "Show")
            show.command = flip
            show.pack(side="right", padx=(S(8), 0))
            e.pack(side="right")
            side.pack(side="right", padx=(S(14), 0))
        else:
            t.entry(box, self.variable(key), width=10 if kind == "number" else width).pack(side="right",
                                                                                           padx=(S(14), 0))
        words = tk.Frame(box, bg=parent["bg"])
        words.pack(side="left", fill="x", expand=True)
        t.label(words, title).pack(fill="x")
        if help or kind == "folder":
            self.helps[key] = t.label(words, help, "small", t.MUTED, wrap="auto")
            self.helps[key].pack(fill="x")

    @staticmethod
    def _browse(var, kind):
        start = var.get() or None
        picked = filedialog.askdirectory(initialdir=start) if kind == "folder" else \
            filedialog.askopenfilename(filetypes=[("Programs", "*.exe"), ("All files", "*.*")])
        if picked:
            var.set(picked.replace("/", "\\"))
