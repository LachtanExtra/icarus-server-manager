"""Look and feel: worn field equipment, amber on charcoal, clipped corners."""

from __future__ import annotations

import ctypes
import random
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

BG, RAIL, PANEL, RAISED, INPUT = "#0D1012", "#090B0D", "#15191C", "#20262A", "#0A0D0F"
LINE, LINE_HI = "#2B3338", "#48545B"
TEXT, MUTED, FAINT = "#DDDCD2", "#929C9E", "#5F6A6E"
RED, GREEN, CYAN = "#E2553D", "#9BB85A", "#62B7BF"


class _State:
    scale = 1.0
    accent = "#F2A51E"
    fonts: dict = {}


def S(px: float) -> int:
    return max(1, round(px * _State.scale))


def accent() -> str:
    return _State.accent


def font(name: str):
    return _State.fonts[name]


def blend(a: str, b: str, t: float) -> str:
    pa, pb = ([int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in (a, b))
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(pa, pb))


def enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass


def dark_title_bar(win) -> None:
    try:
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        on = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(on), 4)
    except (AttributeError, OSError):
        pass


def setup(root: tk.Tk, accent_color: str) -> None:
    _State.scale = root.winfo_fpixels("1i") / 96
    try:
        root.winfo_rgb(accent_color)
        if len(accent_color) == 7 and accent_color[0] == "#":
            _State.accent = accent_color
    except tk.TclError:
        pass
    have = set(tkfont.families(root))
    pick = lambda *names: next((n for n in names if n in have), "Segoe UI")
    head = pick("Bahnschrift SemiBold Condensed", "Bahnschrift Condensed", "Bahnschrift", "Arial Narrow")
    body = pick("Bahnschrift", "Segoe UI")
    mono = pick("Consolas", "Courier New")
    f = lambda family, size, weight="normal": tkfont.Font(root, family=family, size=-S(size), weight=weight)
    _State.fonts = {"hero": f(head, 44), "title": f(head, 28), "head": f(head, 18), "nav": f(head, 18),
                    "button": f(head, 16), "stat": f(head, 24), "body": f(body, 14), "small": f(body, 12.5),
                    "mono": f(mono, 13)}
    a = _State.accent
    root.configure(bg=BG)
    root.option_add("*Font", _State.fonts["body"])
    for k, v in {"background": INPUT, "foreground": TEXT, "selectBackground": a, "selectForeground": BG,
                 "borderWidth": 0}.items():
        root.option_add(f"*TCombobox*Listbox.{k}", v)
    st = ttk.Style(root)
    st.theme_use("clam")
    flat = dict(bordercolor=LINE, lightcolor=LINE, darkcolor=LINE, relief="flat")
    st.configure("TCombobox", fieldbackground=INPUT, background=RAISED, foreground=TEXT, arrowcolor=a,
                 padding=S(6), arrowsize=S(14), insertcolor=a, **{**flat, "lightcolor": INPUT, "darkcolor": INPUT})
    st.map("TCombobox", fieldbackground=[("disabled", PANEL), ("readonly", INPUT)],
           foreground=[("disabled", FAINT)], selectbackground=[("readonly", INPUT)],
           selectforeground=[("readonly", TEXT)], bordercolor=[("focus", a)], background=[("active", LINE)])
    st.configure("Treeview", background=INPUT, fieldbackground=INPUT, foreground=TEXT, rowheight=S(30),
                 borderwidth=0, font=_State.fonts["body"], **{**flat, "bordercolor": INPUT, "lightcolor": INPUT,
                                                             "darkcolor": INPUT})
    st.map("Treeview", background=[("selected", blend(INPUT, a, 0.24))], foreground=[("selected", TEXT)])
    st.configure("Treeview.Cell", padding=(S(8), 0))
    st.configure("Treeview.Heading", background=RAISED, foreground=MUTED, font=_State.fonts["small"],
                 padding=(S(8), S(6)), **{**flat, "bordercolor": INPUT, "lightcolor": RAISED, "darkcolor": RAISED})
    st.map("Treeview.Heading", background=[("active", LINE)])
    st.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    for o in ("Vertical", "Horizontal"):
        st.configure(f"{o}.TScrollbar", background=LINE, troughcolor=INPUT, arrowcolor=MUTED, arrowsize=S(12), gripcount=0,
                     **{**flat, "bordercolor": INPUT, "lightcolor": LINE, "darkcolor": LINE})
        st.map(f"{o}.TScrollbar", background=[("active", LINE_HI), ("disabled", INPUT)],
               arrowcolor=[("disabled", INPUT)])


def clipped(w: int, h: int, cut: int, inset: int = 0) -> list[int]:
    a, b, c, d = inset, inset, w - 1 - inset, h - 1 - inset
    return [a + cut, b, c, b, c, d - cut, c - cut, d, a, d, a, b + cut]


def hazard(canvas: tk.Canvas, x: int, y: int, w: int, h: int, color: str, step: int, seed: int = 4,
           wear: bool = True) -> None:
    """Hazard tape with the paint scraped off in places."""
    canvas.create_rectangle(x, y, x + w, y + h, fill=color, width=0, tags="art")
    cx = x - h
    while cx < x + w:
        pts = [(cx, y + h), (cx + h, y), (cx + h + step // 2, y), (cx + step // 2, y + h)]
        flat = [v for px, py in pts for v in (min(max(px, x), x + w), py)]
        canvas.create_polygon(flat, fill=RAIL, width=0, tags="art")
        cx += step
    if wear:
        rnd = random.Random(seed)
        for _ in range(w // S(16)):
            px, ln = x + rnd.randrange(max(1, w)), rnd.randrange(S(3), S(26))
            py = y + rnd.randrange(max(1, h))
            canvas.create_line(px, py, min(px + ln, x + w), py, fill=rnd.choice((RAIL, BG, blend(color, RAIL, 0.6))),
                               tags="art")


# ------------------------------------------------------------------- controls
class Button(tk.Canvas):
    def __init__(self, parent, text: str, command, kind: str = "plain", width: int | None = None, small=False):
        self.text, self.command, self.kind = text, command, kind
        self.enabled, self.hover, self.down, self.focused = True, False, False, False
        self.f = font("button")
        w = S(width) if width else self.f.measure(text) + S(24 if small else 34)
        super().__init__(parent, width=w, height=S(30 if small else 38), bg=parent["bg"], highlightthickness=0,
                         takefocus=1, cursor="hand2")
        self.bind("<Configure>", lambda _: self.draw())
        for seq, attr, val in (("<Enter>", "hover", True), ("<Leave>", "hover", False), ("<FocusIn>", "focused", True),
                               ("<FocusOut>", "focused", False), ("<Button-1>", "down", True)):
            self.bind(seq, lambda _, a=attr, v=val: (setattr(self, a, v), self.draw()))
        self.bind("<ButtonRelease-1>", self._release)
        for key in ("<Return>", "<space>"):
            self.bind(key, lambda _: self._fire())

    def _release(self, e):
        was, self.down = self.down, False
        self.draw()
        if was and 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height():
            self._fire()

    def _fire(self):
        if self.enabled:
            self.command()

    def enable(self, on: bool, text: str | None = None) -> None:
        if on == self.enabled and text in (None, self.text):
            return
        self.enabled, self.text = on, text or self.text
        self.configure(cursor="hand2" if on else "arrow", takefocus=1 if on else 0)
        self.draw()

    def draw(self) -> None:
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        base = {"primary": accent(), "danger": RED}.get(self.kind, LINE_HI)
        if not self.enabled:
            fill, line, ink = PANEL, LINE, FAINT
        elif self.kind == "primary":
            fill = blend(base, "#ffffff", 0.18) if self.hover else base
            line, ink = fill, "#14100A"
        else:
            fill = blend(RAISED, base, 0.35 if self.hover else 0.08)
            line, ink = base, TEXT
        if self.down and self.enabled:
            fill = blend(fill, BG, 0.25)
        self.create_polygon(clipped(w, h, S(9)), fill=fill, outline=line)
        if self.focused and self.enabled:
            self.create_polygon(clipped(w, h, S(7), S(3)), fill="", outline=ink)
        self.create_text(w // 2, h // 2, text=self.text, font=self.f, fill=ink)


class Toggle(tk.Canvas):
    def __init__(self, parent, variable: tk.BooleanVar, command=None):
        super().__init__(parent, width=S(46), height=S(24), bg=parent["bg"], highlightthickness=0, takefocus=1,
                         cursor="hand2")
        self.var, self.command = variable, command
        for seq in ("<Button-1>", "<space>", "<Return>"):
            self.bind(seq, self._flip)
        for seq in ("<Configure>", "<FocusIn>", "<FocusOut>"):
            self.bind(seq, lambda _: self.draw())
        trace = variable.trace_add("write", lambda *_: self.draw())
        self.bind("<Destroy>", lambda _: variable.trace_remove("write", trace))

    def _flip(self, _):
        self.focus_set()
        self.var.set(not self.var.get())
        if self.command:
            self.command()

    def draw(self) -> None:
        self.delete("all")
        w, h, on = S(46), S(24), self.var.get()
        focus = self.focus_get() is self if self.winfo_exists() else False
        self.create_polygon(clipped(w, h, S(6)), fill=blend(INPUT, accent(), 0.3) if on else INPUT,
                            outline=accent() if on or focus else LINE_HI)
        x = w - S(22) if on else S(4)
        self.create_polygon([v + (x if i % 2 == 0 else S(4)) for i, v in enumerate(clipped(S(19), h - S(8), S(4)))],
                            fill=accent() if on else MUTED, width=0)


def label(parent, text="", style="body", color=TEXT, wrap: int | str | None = None, **kw) -> tk.Label:
    lb = tk.Label(parent, text=text, font=font(style), fg=color, bg=parent["bg"], anchor="w", justify="left", **kw)
    if wrap == "auto":  # follow the width the layout gives it
        lb.bind("<Configure>", lambda e: lb.configure(wraplength=max(S(100), e.width - S(4))))
    elif wrap:
        lb.configure(wraplength=S(wrap))
    return lb


def entry(parent, variable, secret=False, mono=False, width=20) -> tk.Entry:
    return tk.Entry(parent, textvariable=variable, bg=INPUT, fg=TEXT, insertbackground=accent(), relief="flat",
                    highlightthickness=1, highlightbackground=LINE, highlightcolor=accent(), width=width,
                    disabledbackground=PANEL, disabledforeground=FAINT, selectbackground=accent(), selectforeground=BG,
                    show="\u2022" if secret else "", font=font("mono" if mono else "body"), bd=S(5))


def combo(parent, variable, values, readonly=True, width=20) -> ttk.Combobox:
    c = ttk.Combobox(parent, textvariable=variable, values=values, width=width, font=font("body"),
                     state="readonly" if readonly else "normal")
    c.bind("<MouseWheel>", lambda _: "break")  # scrolling a form must not change values
    c.bind("<<ComboboxSelected>>", lambda _: c.selection_clear(), add="+")
    return c


class AutoScrollbar(ttk.Scrollbar):
    """Only there when there is something to scroll."""

    def __init__(self, parent, target):
        super().__init__(parent, orient="vertical", command=target.yview)
        self.target = target
        target.configure(yscrollcommand=self.set)

    def set(self, first, last):
        super().set(first, last)
        if float(first) <= 0 and float(last) >= 1:
            self.pack_forget()
        elif not self.winfo_manager():
            self.pack(side="right", fill="y", before=self.target)


class Panel(tk.Frame):
    """A bordered plate with a marked header. Put content in `.body`."""

    def __init__(self, parent, title: str = "", pad: int = 16):
        super().__init__(parent, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        if title:
            head = tk.Canvas(self, height=S(38), bg=PANEL, highlightthickness=0)
            head.pack(fill="x")
            self.head, self.title = head, title
            head.bind("<Configure>", lambda _: self._draw())
        self.body = tk.Frame(self, bg=PANEL)
        self.body.pack(fill="both", expand=True, padx=S(pad), pady=(S(8 if title else pad), S(pad)))

    def _draw(self) -> None:
        c, w, h = self.head, self.head.winfo_width(), S(38)
        c.delete("all")
        c.create_polygon(0, 0, w, 0, w, h - 1, 0, h - 1, fill=RAISED, width=0)
        c.create_polygon(0, 0, S(12), 0, S(5), h - 1, 0, h - 1, fill=accent(), width=0)
        c.create_text(S(22), h // 2, text=self.title, font=font("head"), fill=TEXT, anchor="w")
        for i in range(3):
            x = w - S(14 + i * 9)
            c.create_line(x, S(12), x - S(8), h - S(12), fill=LINE_HI, width=S(3))
        c.create_line(0, h - 1, w, h - 1, fill=LINE)


class Notice(tk.Frame):
    """A message strip with a coloured edge."""

    def __init__(self, parent, text="", color=None):
        super().__init__(parent, bg=RAISED)
        self.bar = tk.Frame(self, bg=color or accent(), width=S(4))
        self.bar.pack(side="left", fill="y")
        self.label = label(self, text)
        self.label.pack(side="left", fill="x", expand=True, padx=S(12), pady=S(9))
        self.label.bind("<Configure>", lambda e: self.label.configure(wraplength=max(S(120), e.width - S(4))))

    def set(self, text: str, color: str | None = None) -> None:
        self.label.configure(text=text)
        self.bar.configure(bg=color or accent())


class Table(tk.Frame):
    def __init__(self, parent, columns: list[tuple[str, str, int]], on_select=None, on_open=None, height=4, empty=""):
        super().__init__(parent, bg=INPUT, highlightthickness=1, highlightbackground=LINE)
        self.tree = ttk.Treeview(self, columns=[c[0] for c in columns], show="headings", selectmode="browse",
                                 height=height)
        self.widths = {key: width for key, _, width in columns}
        for key, title, width in columns:
            self.tree.heading(key, text=title, anchor="w")
            self.tree.column(key, width=S(width), minwidth=S(40), anchor="w", stretch=False)
        self.tree.bind("<Configure>", self._fit)
        self.tree.pack(side="left", fill="both", expand=True)
        AutoScrollbar(self, self.tree)
        self.tree.tag_configure("bad", foreground=RED)
        self.tree.tag_configure("live", foreground=accent())
        self.tree.tag_configure("good", foreground=GREEN)
        self.empty = label(self, empty, color=MUTED)
        self.empty.configure(bg=INPUT, justify="center")
        self.items: dict[str, object] = {}
        if on_select:
            self.tree.bind("<<TreeviewSelect>>", lambda _: on_select())
        if on_open:
            self.tree.bind("<Double-1>", lambda e: self.tree.identify_row(e.y) and on_open())

    def _fit(self, e) -> None:
        """Share the width in proportion, so no column falls off the edge."""
        total = sum(self.widths.values())
        for key, width in self.widths.items():
            self.tree.column(key, width=int(e.width * width / total))

    def fill(self, rows: list[tuple[str, tuple, object, str]]) -> None:
        """Rows are (id, values, item, tag). The selection survives a refresh."""
        keep, top = self.tree.selection(), self.tree.yview()[0]
        self.tree.delete(*self.tree.get_children())
        self.items = {}
        for iid, values, item, tag in rows:
            self.tree.insert("", "end", iid=iid, values=values, tags=(tag,) if tag else ())
            self.items[iid] = item
        keep = [i for i in keep if i in self.items]
        if keep:
            self.tree.selection_set(keep)
        self.tree.yview_moveto(top)
        if rows:
            self.empty.place_forget()
        else:
            self.empty.place(relx=0.5, rely=0.55, anchor="center")

    @property
    def selected(self):
        sel = self.tree.selection()
        return self.items.get(sel[0]) if sel else None


class Console(tk.Frame):
    """A read-only log view that only follows new lines when already at the end."""

    def __init__(self, parent, height=8, limit=2000, sideways=False):
        super().__init__(parent, bg=INPUT, highlightthickness=1, highlightbackground=LINE)
        self.limit = limit
        self.text = tk.Text(self, height=height, bg=INPUT, fg=MUTED, font=font("mono"), relief="flat", wrap="none",
                            state="disabled", padx=S(10), pady=S(8), bd=0, highlightthickness=0,
                            selectbackground=accent(), selectforeground=BG, width=20)
        if sideways:
            # Always there: the text only measures its visible lines, so a bar that
            # hides itself would flicker as lines of different lengths pass by.
            bar = ttk.Scrollbar(self, orient="horizontal", command=self.text.xview)
            self.text.configure(xscrollcommand=bar.set)
            bar.pack(side="bottom", fill="x")
        self.text.pack(side="left", fill="both", expand=True)
        AutoScrollbar(self, self.text)
        for name, color in (("error", RED), ("warn", _State.accent), ("good", GREEN), ("time", FAINT), ("hi", TEXT)):
            self.text.tag_configure(name, foreground=color)

    def add(self, parts: list[tuple[str, str]]) -> None:
        end = self.text.yview()[1] >= 0.999
        self.text.configure(state="normal")
        for text, tag in parts:
            self.text.insert("end", text, tag)
        extra = int(self.text.index("end-1c").split(".")[0]) - self.limit
        if extra > 0:
            self.text.delete("1.0", f"{extra + 1}.0")
        self.text.configure(state="disabled")
        if end:
            self.text.yview_moveto(1)  # unlike see(), this keeps the sideways position

    def clear(self) -> None:
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")


class Scroll(tk.Frame):
    """A vertically scrolling page. Put content in `.body`."""

    def __init__(self, parent):
        super().__init__(parent, bg=BG)
        self.canvas = tk.Canvas(self, bg=BG, highlightthickness=0)
        self.canvas.pack(side="left", fill="both", expand=True)
        AutoScrollbar(self, self.canvas)
        self.body = tk.Frame(self.canvas, bg=BG)
        win = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda _: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(win, width=e.width - S(12)))
        self.bind_all("<MouseWheel>", self._wheel, add="+")
        self.body.bind_class("Entry", "<FocusIn>", self._reveal, add="+")

    def _mine(self, widget) -> bool:
        return str(widget).startswith(str(self.body)) and self.winfo_ismapped()

    def _wheel(self, e):
        if self._mine(e.widget) and not isinstance(e.widget, (tk.Text, ttk.Treeview, ttk.Combobox)):
            if self.body.winfo_height() > self.canvas.winfo_height():
                self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")

    def _reveal(self, e):
        """Keep the field with keyboard focus on screen."""
        if not self._mine(e.widget):
            return
        y = e.widget.winfo_rooty() - self.body.winfo_rooty()
        top, height = self.canvas.canvasy(0), self.canvas.winfo_height()
        if not top <= y <= top + height - S(50):
            self.canvas.yview_moveto(max(0, y - height // 2) / max(1, self.body.winfo_height()))


# ------------------------------------------------------------------- dialogs
class Dialog(tk.Toplevel):
    def __init__(self, parent, title: str, kind: str = ""):
        super().__init__(parent, bg=PANEL)
        self.withdraw()
        self.title(title)
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self.result = None
        tape = tk.Canvas(self, height=S(8), bg=PANEL, highlightthickness=0)
        tape.pack(fill="x")
        tape.bind("<Configure>", lambda e: (tape.delete("all"), hazard(tape, 0, 0, e.width, S(8), RED if kind == "danger"
                                                                       else accent(), S(26))))
        label(self, title, "title").pack(fill="x", padx=S(24), pady=(S(16), S(6)))
        self.body = tk.Frame(self, bg=PANEL)
        self.body.pack(fill="both", expand=True, padx=S(24))
        self.error = label(self, "", color=RED, wrap=460)
        self.buttons = tk.Frame(self, bg=PANEL)
        self.buttons.pack(fill="x", padx=S(24), pady=(S(18), S(22)), side="bottom")
        self.error.pack(fill="x", padx=S(24), pady=(S(6), 0), side="bottom")
        self.bind("<Escape>", lambda _: self.destroy())

    def fail(self, text: str) -> None:
        self.error.configure(text=text)

    def close_with(self, value) -> None:
        self.result = value
        self.destroy()

    def show(self, focus=None):
        self.update_idletasks()
        top = self.master.winfo_toplevel()
        x = top.winfo_rootx() + (top.winfo_width() - self.winfo_reqwidth()) // 2
        y = top.winfo_rooty() + (top.winfo_height() - self.winfo_reqheight()) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self.deiconify()
        dark_title_bar(self)
        self.grab_set()
        (focus or self).focus_set()
        self.wait_window()
        return self.result


def message(parent, title: str, text: str, kind: str = "") -> None:
    d = Dialog(parent, title, kind)
    label(d.body, text, wrap=460).pack(fill="x")
    ok = Button(d.buttons, "Close", d.destroy)
    ok.pack(side="right")
    d.show(ok)


def confirm(parent, title: str, text: str, action: str, kind: str = "primary") -> bool:
    d = Dialog(parent, title, kind)
    label(d.body, text, wrap=460).pack(fill="x")
    Button(d.buttons, action, lambda: d.close_with(True), kind).pack(side="right")
    no = Button(d.buttons, "Cancel", d.destroy)
    no.pack(side="right", padx=S(10))
    return bool(d.show(no))


def ask_text(parent, title: str, text: str, action: str, initial: str = "", check=None) -> str | None:
    d = Dialog(parent, title)
    label(d.body, text, color=MUTED, wrap=460).pack(fill="x", pady=(0, S(10)))
    var = tk.StringVar(value=initial)
    e = entry(d.body, var, width=46)
    e.pack(fill="x")
    e.select_range(0, "end")

    def go(_=None):
        try:
            d.close_with(check(var.get()) if check else var.get())
        except Exception as err:
            d.fail(str(err))

    e.bind("<Return>", go)
    Button(d.buttons, action, go, "primary").pack(side="right")
    Button(d.buttons, "Cancel", d.destroy).pack(side="right", padx=S(10))
    return d.show(e)
