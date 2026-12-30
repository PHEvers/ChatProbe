"""Cabeçalho, navegação e indicadores compartilhados da interface desktop."""

import tkinter as tk
from tkinter import ttk
from textwrap import shorten

from src.chatprobe.browser.version import RELEASE_LABEL
from src.chatprobe.desktop_graphics import icon_image


def update_tree_rows(tree, rows):
    """Keep existing rows, including their selection and scroll position."""
    existing = tree.get_children()
    removed = set(existing).difference(rows)
    if removed:
        tree.delete(*removed)
    for key, (text, tags) in rows.items():
        if not tree.exists(key):
            tree.insert("", "end", iid=key, text=text, tags=tags)
        elif tree.item(key, "text") != text or tuple(tree.item(key, "tags")) != tags:
            tree.item(key, text=text, tags=tags)
    order = tuple(rows)
    if tree.get_children() != order:
        tree.set_children("", *order)


ICONS = {
    "setup": ("....######....", "......##......", "......##......", ".....#..#.....",
              "....#....#....", "...#.####.#...", "..#........#..", "..##########.."),
    "model": ("..#.##.##.#...", "..##########..", ".##........##.", "..#..####..#..",
              "..#..####..#..", ".##........##.", "..##########..", "...#.##.##.#.."),
    "scenario": ("..........##..", ".........####.", "..######.##...", "..#....###....",
                 "..#...###..#..", "..#..##....#..", "..#........#..", "..##########.."),
    "conversation": ("..............", ".#########....", ".#.......#....", ".#....#######.",
                     ".#....#.....#.", ".######.....#.", "..##..#######.", "..........##.."),
    "library": ("..............", ".#####.#####..", ".#...#.#...#..", ".#...#.#...#..",
                ".#.###.#.###..", ".#...#.#...#..", ".#...#.#...#..", ".#...#.#...#..",
                ".#...#.#...#..", ".#####.#####.."),
    "play": ("..............", "...##.........", "...#.##.......", "...#...##.....", "...#.....##...",
             "...#.......#..", "...#.....##...", "...#...##.....", "...#.##.......", "...##........."),
    "history": ("....######....", "...#......#...", "..#....#...#..", ".#.....#....#.",
                ".#.....#....#.", ".#.....###..#.", ".#..........#.", "..#........#..",
                "...#......#...", "....######...."),
    "queue": ("..............", ".##..########.", "..............", "..............", ".##..########.",
              "..............", "..............", ".##..########.", "..............", ".............."),
    "settings": ("..............", "....#.........", ".###########..", "....#.........", "..............",
                 ".........#....", ".###########..", ".........#....", "..............", ".............."),
}


class TokenMeter(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent, padding=(6, 2))
        self.usage = None
        self.limit = 0
        self.palette = None
        ttk.Label(self, text="Tokens · últimos 60 s", style="Subtitle.TLabel").pack(anchor="w")
        self.value = ttk.Label(self, text="Consultando…", style="Meter.TLabel")
        self.value.pack(anchor="w")
        self.track = tk.Canvas(self, width=142, height=12, borderwidth=0, highlightthickness=0)
        self.track.pack(fill="x", pady=(2, 0))
        self.track.bind("<Configure>", self.draw)

    def set_usage(self, usage, estimated, limit):
        self.usage, self.limit = usage, limit
        if usage is None:
            caption = "Indisponível"
        else:
            used = f"{usage:,}".replace(",", ".")
            budget = f"{limit:,}".replace(",", ".") if limit else "sem limite"
            caption = f"{'≈ ' if estimated else ''}{used} / {budget}"
        self.value.configure(text=caption)
        self.draw()

    def apply_palette(self, palette):
        self.palette = palette
        self.track.configure(background=palette["canvas"])
        self.draw()

    def draw(self, event=None):
        if not self.palette:
            return
        self.track.delete("all")
        left, right = 4, max(self.track.winfo_width() - 4, 4)
        self.track.create_line(left, 6, right, 6, width=7, capstyle="round", fill=self.palette["border"])
        if self.limit and self.usage:
            ratio = self.usage / self.limit
            tone = "error" if ratio >= 1 else "warning" if ratio >= .8 else "accent"
            self.track.create_line(left, 6, left + (right - left) * min(ratio, 1), 6,
                                   width=7, capstyle="round", fill=self.palette[tone])


RESULT_TONES = {
    "completed": "success", "error": "error", "rate_limited": "warning",
    "interrupted": "warning", "paused": "warning", "stopped": "warning",
}


class ResultStrip(tk.Canvas):
    """Marcadores de estado que também selecionam um resultado."""

    def __init__(self, parent, choose):
        super().__init__(parent, height=12, width=8, borderwidth=0, highlightthickness=0)
        self.choose = choose
        self.statuses = []
        self.index = -1
        self.palette = None
        self.bind("<Configure>", self.draw)
        self.bind("<Button-1>", self.select)

    def apply_palette(self, palette):
        self.palette = palette
        self.configure(background=palette["surface"])
        self.draw()

    def update_results(self, statuses, index):
        self.statuses, self.index = statuses, index
        self.configure(cursor="hand2" if statuses else "")
        self.draw()

    def draw(self, event=None):
        self.delete("all")
        width = self.winfo_width()
        if self.palette is None or width < 20 or not self.statuses:
            return
        count = min(len(self.statuses), max(1, width // 15))
        start = min(max(0, self.index - count // 2), len(self.statuses) - count)
        spacing = width / count
        for offset, status in enumerate(self.statuses[start:start + count]):
            index = start + offset
            tag = f"result_{index}"
            left, right = spacing * offset + 4, spacing * (offset + 1) - 4
            color = self.palette[RESULT_TONES.get(status, "muted")]
            if index == self.index:
                self.create_line(left, 6, right, 6, fill=self.palette["text"],
                                 width=9, capstyle="round", tags=(tag,))
            self.create_line(left, 6, right, 6, fill=color, width=6, capstyle="round", tags=(tag,))

    def select(self, event=None):
        tags = self.gettags("current")
        if tags and tags[0].startswith("result_"):
            self.choose(int(tags[0][7:]))


class Navigation(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self.header = ttk.Frame(self, padding=(2, 4))
        self.header.pack(fill="x", pady=(0, 12))
        self.header.columnconfigure(0, weight=1)
        self.masthead = ttk.Frame(self.header)
        self.masthead.grid(row=0, column=1, sticky="e")
        company = ttk.Frame(self.masthead)
        company.pack(side="right", padx=(12, 0))
        ttk.Label(company, text="ChatProbe", style="Brand.TLabel").pack(anchor="e")
        ttk.Label(company, text=RELEASE_LABEL, style="Version.TLabel").pack(anchor="e", pady=(2, 0))
        self.token_meter = TokenMeter(self.masthead)
        self.token_meter.pack(side="left")
        self.buttons = ttk.Frame(self.header)
        self.buttons.grid(row=0, column=0, sticky="w")
        self.header.bind("<Configure>", self.resize_header)
        self.body = ttk.Frame(self)
        self.body.pack(fill="both", expand=True)
        self.body.grid_columnconfigure(0, weight=1)
        self.body.grid_rowconfigure(0, weight=1)
        self.pages = {}
        self.icons = {}
        self.current = None
        self.on_select = None

    def resize_header(self, event):
        scaling = float(self.tk.call("tk", "scaling"))
        stacked = event.width < 850 * max(1, scaling / (4 / 3))
        row = int(stacked)
        if self.buttons.grid_info()["row"] != row:
            self.buttons.grid_configure(row=row, columnspan=2 if stacked else 1,
                                        pady=(5, 0) if stacked else 0)

    def add(self, name, icon):
        page = ttk.Frame(self.body)
        button = ttk.Button(self.buttons, text=name, compound="left", style="Navigation.TButton",
                            command=lambda: self.select(page))
        button.pack(side="left", padx=(0, 4), fill="y")
        self.pages[page] = button
        self.icons[icon] = button

        key = len(self.pages)
        self.winfo_toplevel().bind(f"<Alt-Key-{key}>", lambda event: self.select(page))
        page.grid(row=0, column=0, sticky="nsew")
        if self.current is None:
            self.select(page)
        else:
            page.grid_remove()
        return page

    def apply_palette(self, palette):
        size = max(16, min(40, round(12 * float(self.tk.call("tk", "scaling")))))
        for name, button in self.icons.items():
            default = icon_image(self, name, palette["muted"], size)
            selected = icon_image(self, name, "#ffffff", size)
            button.configure(image=(default, "selected", selected))
            button.navigation_images = (default, selected)

    @staticmethod
    def paint_icon(picture, mask, color):
        for y, row in enumerate(mask):
            for x, pixel in enumerate(row):
                if pixel == "#":
                    picture.put(color, (x, y + 2))

    def select(self, page=None):
        if page is None:
            return self.current
        if page is self.current:
            return page
        if self.current is not None:
            self.current.grid_remove()
            self.pages[self.current].state(["!selected"])
        page.grid()
        self.pages[page].state(["selected"])
        self.current = page
        if self.on_select is not None:
            self.on_select(page)


class SummaryCards(ttk.Frame):
    def __init__(self, parent, labels):
        super().__init__(parent)
        self.values = []
        for column, label in enumerate(labels):
            self.columnconfigure(column, weight=1, uniform="summary")
            card = ttk.Frame(self, style="Rounded.TFrame", padding=(15, 7))
            card.grid(row=0, column=column, sticky="ew", padx=(0, 6) if column < len(labels) - 1 else 0)
            ttk.Label(card, text=label, style="PanelMuted.TLabel").pack(anchor="w")
            value = ttk.Label(card, text="—", style="Summary.TLabel")
            value.pack(anchor="w")
            self.values.append(value)

    def show(self, *values):
        for widget, value in zip(self.values, values):
            widget.configure(text=str(value))


class InlinePanel(ttk.Frame):
    def __init__(self, workspace):
        super().__init__(workspace.master, style="Rounded.TFrame", padding=14)
        self.workspace = workspace
        self.opener = None
        self.on_back = None
        header = ttk.Frame(self, style="Panel.TFrame")
        header.pack(fill="x", pady=(0, 12))
        self.title = ttk.Label(header, style="PanelHeading.TLabel")
        self.title.pack(side="left")
        self.back = ttk.Button(header, text="Voltar", command=self.go_back, style="Compact.TButton")
        self.back.pack(side="right")
        self.body = ttk.Frame(self, style="Panel.TFrame")
        self.body.pack(fill="both", expand=True)

    def open(self, title, *, on_back=None):
        self.close()
        self.opener = self.focus_get()
        self.title.configure(text=title)
        self.on_back = on_back
        self.workspace.pack_forget()
        self.pack(fill="both", expand=True)
        self.back.focus_set()
        return self.body

    def go_back(self):
        (self.on_back or self.close)()

    def close(self):
        if not self.winfo_manager():
            return
        self.pack_forget()
        for child in self.body.winfo_children():
            child.destroy()
        self.workspace.pack(fill="both", expand=True)
        if self.opener and self.opener.winfo_exists():
            self.opener.focus_set()
        self.opener = None
        self.on_back = None


class RecordList(ttk.Frame):
    def __init__(self, parent, *, multiple=False):
        super().__init__(parent)
        self.multiple = multiple
        self.cards = {}
        self.chosen = set()
        self.anchor = None
        self.panel = ScrollPanel(self, fill_width=True)
        self.panel.canvas.configure(width=1, height=1)
        self.panel.pack(fill="both", expand=True)
        self.panel.canvas.bind("<MouseWheel>", self.scroll)

    def scroll(self, event):
        direction = getattr(event, "num", None)
        steps = -1 if direction == 4 else 1 if direction == 5 else -int(event.delta / 120)
        self.panel.canvas.yview_scroll(steps, "units")
        return "break"

    def get_children(self):
        return tuple(self.cards)

    def exists(self, identifier):
        return identifier in self.cards

    def selection(self):
        return tuple(identifier for identifier in self.cards if identifier in self.chosen)

    def selection_set(self, identifiers, *, notify=True):
        if isinstance(identifiers, str):
            identifiers = (identifiers,)
        self.chosen = set(identifiers).intersection(self.cards)
        for identifier, card in self.cards.items():
            card.state(["selected" if identifier in self.chosen else "!selected"])
        if notify:
            self.event_generate("<<TreeviewSelect>>", when="tail")

    def delete(self, *identifiers):
        for identifier in identifiers:
            self.cards.pop(identifier).destroy()
            self.chosen.discard(identifier)
        if self.anchor not in self.cards:
            self.anchor = None

    def insert(self, identifier, text):
        caption = "\n".join(shorten(line, width=48, placeholder="…") for line in text.splitlines())
        card = ttk.Button(self.panel.content, text=caption, style="Record.TButton",
                          command=lambda: self.choose(identifier))
        self.cards[identifier] = card
        card.pack(fill="x", pady=(0, 6))
        card.bind("<FocusIn>", lambda event: self.reveal(card))
        card.bind("<Return>", lambda event: self.choose(identifier, event.state))
        if self.multiple:
            for modifier in ("Control", "Shift"):
                card.bind(f"<{modifier}-Button-1>", lambda event: self.choose(identifier, event.state))
                card.bind(f"<{modifier}-space>", lambda event: self.choose(identifier, event.state))
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            card.bind(sequence, self.scroll)

    def choose(self, identifier, state=0):
        selected = {identifier}
        if self.multiple and state & 1 and self.anchor in self.cards:
            keys = self.get_children()
            start, end = sorted((keys.index(self.anchor), keys.index(identifier)))
            selected = keys[start:end + 1]
        else:
            if self.multiple and state & 4:
                selected = self.chosen.symmetric_difference(selected)
            self.anchor = identifier
        self.cards[identifier].focus_set()
        self.selection_set(selected)
        return "break"

    def reveal(self, card):
        canvas = self.panel.canvas
        top, bottom = card.winfo_y(), card.winfo_y() + card.winfo_height()
        height = max(1, self.panel.content.winfo_height())
        if top < canvas.canvasy(0):
            canvas.yview_moveto(top / height)
        elif bottom > canvas.canvasy(canvas.winfo_height()):
            canvas.yview_moveto((bottom - canvas.winfo_height()) / height)


class ScrollPanel(ttk.Frame):
    """Painel de formulários com rolagem quando a janela fica baixa."""

    def __init__(self, parent, *, fill_width=False):
        super().__init__(parent)
        style = ttk.Style(self)
        self.canvas = tk.Canvas(self, borderwidth=0, highlightthickness=0,
                                background=style.lookup("TFrame", "background"))
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.content = ttk.Frame(self.canvas, padding=(6, 6, 14, 10))
        window = self.canvas.create_window(0, 0, window=self.content, anchor="nw")
        self.canvas.bind("<Configure>", lambda event: self.canvas.itemconfigure(
            window, width=max(80, event.width) if fill_width else min(980, event.width)))
        self.content.bind("<Configure>", self.resize)
        self.bind("<<ThemeChanged>>", self.update_theme)

    def resize(self, event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def update_theme(self, event=None):
        self.canvas.configure(background=ttk.Style(self).lookup("TFrame", "background"))


class ExecutionPanel(ttk.Frame):
    def __init__(self, parent, status, run_status, warning, metrics, quota_status=None):
        super().__init__(parent, style="Rounded.TFrame", padding=(14, 10))
        self.state = tk.StringVar(value="Pronto")
        self.tone = "neutral"
        self.state_label = ttk.Label(self, textvariable=self.state, style="State.TLabel")
        self.state_label.grid(row=0, column=0, sticky="w", padx=(0, 12))
        self.progress = ttk.Progressbar(self, mode="determinate", maximum=100, length=150)
        self.progress.grid(row=0, column=3, sticky="e")
        self.percent = ttk.Label(self, text="0%", style="PanelMuted.TLabel", width=5, anchor="e")
        self.percent.grid(row=0, column=4, sticky="e")
        self.progress.grid_remove()
        self.percent.grid_remove()
        self.detail = ttk.Label(self, textvariable=status, style="Panel.TLabel", wraplength=620)
        self.detail.grid(row=1, column=0, columnspan=5, sticky="ew", pady=(4, 0))
        self.labels = [self.detail]
        statuses = [(run_status, "PanelMuted.TLabel"), (warning, "PanelWarning.TLabel")]
        if quota_status is not None:
            statuses.append((quota_status, "PanelWarning.TLabel"))
        for variable, style in statuses:
            label = ttk.Label(self, textvariable=variable, style=style)
            label.grid(row=len(self.labels) + 1, column=0, columnspan=5, sticky="ew")
            variable.trace_add("write", lambda *args, label=label, variable=variable:
                               self.show_if_text(label, variable))
            self.show_if_text(label, variable)
            self.labels.append(label)
        self.metrics = ttk.Label(self, textvariable=metrics, style="PanelMuted.TLabel", justify="left")
        self.metrics.grid(row=len(statuses)+2, column=0, columnspan=5, sticky="ew", pady=(5, 0))
        self.metrics.grid_remove()
        self.labels.append(self.metrics)
        self.details = ttk.Button(self, text="Detalhes", command=self.toggle_details)
        self.details.grid(row=0, column=2, sticky="e", padx=(0, 8))
        metrics.trace_add("write", lambda *_: self.show_if_text(self.details, metrics))
        self.show_if_text(self.details, metrics)
        self.columnconfigure(1, weight=1)
        self.bind("<Configure>", self.wrap)

    def toggle_details(self):
        if self.metrics.winfo_manager():
            self.metrics.grid_remove()
            self.details.configure(text="Detalhes")
        else:
            self.metrics.grid()
            self.details.configure(text="Ocultar detalhes")

    @staticmethod
    def show_if_text(label, variable):
        if variable.get():
            label.grid()
        else:
            label.grid_remove()

    def wrap(self, event):
        for label in self.labels:
            label.configure(wraplength=max(100, event.width - 24))

    def set_state(self, value, tone="neutral"):
        self.tone = tone
        self.state.set(value)
        self.state_label.configure(style={"neutral": "State.TLabel", "success": "Success.State.TLabel",
                                          "warning": "Warning.State.TLabel", "error": "Error.State.TLabel",
                                          "active": "Active.State.TLabel"}[tone])

    def set_progress(self, ended, total):
        percent = round(100 * ended / total) if total else 0
        for widget in (self.progress, self.percent):
            (widget.grid if total else widget.grid_remove)()
        self.progress.configure(value=percent)
        self.percent.configure(text=f"{percent}%")


class ConsumptionChart(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        ttk.Label(self, text="Consumo nos últimos 15 minutos", style="Section.TLabel").pack(anchor="w")
        self.summary = ttk.Label(self, style="Subtitle.TLabel", wraplength=560)
        self.summary.pack(anchor="w", pady=(4, 8))
        self.canvas = tk.Canvas(self, height=105, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self.draw)
        self.usage, self.limit, self.preventive, self.palette = None, 0, 0, None

    def apply_palette(self, palette):
        self.palette = palette
        self.canvas.configure(background=palette["surface"])
        self.draw()

    def set_usage(self, usage, limit, preventive):
        self.usage, self.limit, self.preventive = usage, limit, preventive
        if usage is None:
            self.summary.configure(text="Métricas locais indisponíveis.")
        else:
            self.summary.configure(text=(
                f"{usage['minute']:,} nos últimos 60 s · Média {usage['mean']:,.0f} TPM · Pico {usage['peak']:,} TPM\n"
                f"{usage['total']:,} em 15 min · {usage['run_total']:,} na execução · "
                f"TPM {limit or '—'} · Preventivo {preventive or '—'} · "
                f"Saldo {max(0, preventive-usage['minute']) if preventive else '—'}\n"
                f"{usage['estimated']} chamadas estimadas · {usage['unknown']} sem métrica"
            ))
        self.draw()

    def draw(self, event=None):
        canvas = self.canvas
        canvas.delete("all")
        if self.usage is None or self.palette is None:
            return
        width, height = max(150, canvas.winfo_width()), max(65, canvas.winfo_height())
        x0, bottom = 14, height - 22
        step = (width - 2 * x0) / 15
        scale = (bottom - 9) / max(1, self.limit, self.usage["peak"])
        for index, count in enumerate(self.usage["bars"]):
            if count:
                x = x0 + step * (index + .5)
                canvas.create_line(x, bottom, x, bottom - count * scale, fill=self.palette["cyan"],
                                   width=max(2, int(step*.55)), capstyle="round")
        for amount, color in ((self.limit, "muted"), (self.preventive, "warning"), (self.usage["mean"], "violet")):
            if amount:
                y = bottom - amount * scale
                canvas.create_line(x0, y, width-x0, y, dash=(4, 3), fill=self.palette[color])
        canvas.create_text(x0, height-8, anchor="w", text="−15 min", fill=self.palette["muted"])
        canvas.create_text(width-x0, height-8, anchor="e", text="Agora", fill=self.palette["muted"])
