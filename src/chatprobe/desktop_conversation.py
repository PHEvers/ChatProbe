"""Transcrição selecionável em balões, com visualização ampliada."""

import tkinter as tk

from src.chatprobe.desktop_graphics import rounded_image
from tkinter import font, ttk
from unicodedata import combining, normalize

from src.chatprobe.browser.timing import local_time


SPEAKERS = {"user": "Cliente", "bot": "Chatbot", "detail": "Encerramento"}


def search_text(value):
    return "".join(char for char in normalize("NFKD", value.casefold()) if not combining(char))


class ConversationView(ttk.Frame):
    def __init__(self, parent, *, expandable=True, searchable=False):
        super().__init__(parent, style="Rounded.TFrame" if searchable else "TFrame",
                         padding=(10, 8) if searchable else 0)
        self.messages = []
        self.raw_messages = ()
        self.show_times = True
        self.show_events = True
        self.auto_scroll = True
        self.searchable = searchable
        self.matches = []
        self.match_index = 0
        self.message_ranges = []
        self.bubble_offsets = []
        if searchable:
            self.build_search()
        self.palette = None
        self.expanded = None
        self.allow_expand = expandable
        self.bubbles = []
        self.body_font = font.nametofont("TkDefaultFont", root=self)
        self.text = tk.Text(self, width=24, height=6, wrap="word", padx=12, pady=10,
                            state="disabled", relief="flat", font="TkDefaultFont")
        self.caption_font = font.Font(root=self, family=self.body_font.actual("family"), size=9)
        self.canvas = tk.Canvas(self, width=24, height=40, highlightthickness=1, takefocus=True, relief="flat")
        self.selectable = False
        self.scroll = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.scroll.pack(side="right", fill="y")
        self.canvas.configure(yscrollcommand=lambda first, last: self.update_scroll(self.canvas, first, last))
        self.canvas.pack(fill="both", expand=True)
        self.text.configure(yscrollcommand=lambda first, last: self.update_scroll(self.text, first, last))
        if searchable:
            self.end_button = ttk.Button(self, text="↓", width=2, command=self.scroll_to_end,
                                         style="Arrow.Compact.TButton")
            self.canvas.bind("<End>", lambda _: self.scroll_to_end())
            for widget in (self.canvas, self.text):
                widget.bind("<Control-f>", self.focus_search)
        self.canvas.bind("<Configure>", self.draw_bubbles)
        self.canvas.bind("<MouseWheel>", self.scroll_bubbles)
        self.canvas.bind("<Button-4>", self.scroll_bubbles)
        self.canvas.bind("<Button-5>", self.scroll_bubbles)
        self.canvas.bind("<Button-1>", lambda event: self.canvas.focus_set())
        self.canvas.bind("<Button-3>", self.open_copy_menu)
        self.canvas.bind("<Control-a>", self.select_from_bubbles)
        self.canvas.bind("<Control-c>", lambda event: self.copy())
        for widget in (self.canvas, self.text):
            widget.bind("<Control-Shift-t>", self.toggle_selection)
        self.text.bind("<Control-a>", self.select_all)
        self.text.bind("<Configure>", self.resize)
        self.text.bind("<Button-3>", self.open_copy_menu)
        self.copy_menu = tk.Menu(self, tearoff=False)
        self.copy_menu.add_command(label="Copiar seleção", command=lambda: self.text.event_generate("<<Copy>>"))
        self.copy_menu.add_command(label="Copiar conversa completa", command=self.copy)
        self.copy_menu.add_command(label="Texto simples", command=self.toggle_selection)
        self.copy_menu.add_command(label="Ir ao início", command=self.scroll_to_start)
        self.copy_menu.add_command(label="Ir ao final", command=self.scroll_to_end)
        self.canvas.bind("<Up>", lambda _: self.canvas.yview_scroll(-1, "units"))
        self.canvas.bind("<Down>", lambda _: self.canvas.yview_scroll(1, "units"))
        self.canvas.bind("<Prior>", lambda _: self.canvas.yview_scroll(-1, "pages"))
        self.canvas.bind("<Next>", lambda _: self.canvas.yview_scroll(1, "pages"))

    def build_search(self):
        bar = ttk.Frame(self, style="Panel.TFrame")
        bar.columnconfigure(1, weight=1)
        bar.pack(fill="x", pady=(0, 8))
        self.query = tk.StringVar()
        self.search_count = ttk.Label(bar, width=8, anchor="center", style="PanelMuted.TLabel")
        ttk.Label(bar, text="Buscar", style="PanelMuted.TLabel").grid(row=0, column=0, padx=(0, 7))
        self.search_entry = ttk.Entry(bar, textvariable=self.query, width=12)
        self.search_entry.grid(row=0, column=1, sticky="ew")
        self.search_count.grid(row=0, column=2)
        self.search_previous = ttk.Button(bar, text="‹", width=2, style="Arrow.Compact.TButton",
                                         state="disabled", command=lambda: self.move_match(-1))
        self.search_next = ttk.Button(bar, text="›", width=2, style="Arrow.Compact.TButton",
                                     state="disabled", command=lambda: self.move_match(1))
        self.search_previous.grid(row=0, column=3, padx=(2, 2))
        self.search_next.grid(row=0, column=4)
        for widget in (self.search_count, self.search_previous, self.search_next):
            widget.grid_remove()
        self.query.trace_add("write", self.search_changed)
        self.search_entry.bind("<Return>", lambda _: self.move_match(1))
        self.search_entry.bind("<Shift-Return>", lambda _: self.move_match(-1))
        self.search_entry.bind("<Escape>", lambda _: self.query.set(""))
        display = ttk.Menubutton(bar, text="Visualização")
        display.grid(row=0, column=5, padx=(5, 0))
        menu = tk.Menu(display, tearoff=False)
        menu.add_command(label="Alternar conversa / texto simples", command=self.toggle_selection)
        menu.add_command(label="Ir ao início", command=self.scroll_to_start)
        menu.add_command(label="Ir ao final", command=self.scroll_to_end)
        self.display_vars = {}
        for key, label in (("show_times", "Exibir horários"), ("show_events", "Exibir eventos"),
                           ("auto_scroll", "Acompanhar novas mensagens")):
            variable = tk.BooleanVar(master=self, value=True)
            self.display_vars[key] = variable
            menu.add_checkbutton(label=label, variable=variable,
                                 command=lambda key=key: self.change_display(key))
        display.configure(menu=menu)

    def change_display(self, key):
        setattr(self, key, self.display_vars[key].get())
        self.set_messages(self.raw_messages, follow=True)

    def scroll_to_start(self):
        self.shown_widget().yview_moveto(0)

    def shown_widget(self):
        return self.text if self.selectable else self.canvas

    def focus_search(self, event=None):
        self.search_entry.focus_set()
        self.search_entry.select_range(0, "end")
        return "break"

    def find_matches(self):
        term = search_text(self.query.get().strip())
        self.matches = [index for index, (_, message, _) in enumerate(self.messages)
                        if term and term in search_text(message)]
        self.match_index = 0

    def search_changed(self, *args):
        self.find_matches()
        self.display_matches()

    def move_match(self, offset):
        if self.matches:
            self.match_index = (self.match_index + offset) % len(self.matches)
            self.display_matches()
        return "break"

    def display_matches(self, *, jump=True):
        if not self.searchable:
            return
        count = len(self.matches)
        query = self.query.get().strip()
        for widget in (self.search_count, self.search_previous, self.search_next):
            widget.grid() if query else widget.grid_remove()
        self.search_count.configure(text=f"{self.match_index + 1}/{count}" if count else "Nenhum" if query else "")
        for button in (self.search_previous, self.search_next):
            button.state(["!disabled" if count > 1 else "disabled"])
        self.text.tag_remove("search_match", "1.0", "end")
        for index in self.matches:
            self.text.tag_add("search_match", *self.message_ranges[index])
        self.text.tag_raise("search_match")
        self.text.tag_raise("sel")
        self.draw_bubbles()
        if jump and count:
            index = self.matches[self.match_index]
            if self.selectable:
                self.text.see(self.message_ranges[index][0])
            elif index < len(self.bubble_offsets):
                height = float(self.canvas.cget("scrollregion").split()[-1])
                self.canvas.yview_moveto(max(0, self.bubble_offsets[index] - 8) / height)

    def update_scroll(self, widget, first, last):
        if widget is not (self.text if self.selectable else self.canvas):
            return
        self.scroll.set(first, last)
        if self.searchable:
            if float(last) < .995 and self.messages:
                self.end_button.place(relx=1, rely=1, x=-23, y=-8, anchor="se")
            else:
                self.end_button.place_forget()

    def scroll_to_end(self):
        (self.text if self.selectable else self.canvas).yview_moveto(1)

    def scroll_bubbles(self, event):
        delta = -1 if event.num == 4 else 1 if event.num == 5 else -int(event.delta / 120)
        self.canvas.yview_scroll(delta * 3, "units")
        return "break"

    def toggle_selection(self, event=None):
        self.selectable = not self.selectable
        for widget in (self.text, self.canvas):
            widget.pack_forget()
        shown = self.text if self.selectable else self.canvas
        self.scroll.configure(command=shown.yview)
        shown.pack(fill="both", expand=True)
        shown.focus_set()
        self.copy_menu.entryconfigure(2, label="Voltar aos balões" if self.selectable else "Selecionar texto")
        if self.searchable and self.matches:
            self.display_matches()
        elif not self.selectable:
            self.draw_bubbles()
        return "break"

    def select_from_bubbles(self, event=None):
        self.toggle_selection()
        return self.select_all()

    def draw_bubbles(self, event=None):
        canvas = self.canvas
        if not self.palette or self.selectable:
            return
        width = canvas.winfo_width()
        if width < 70:
            return
        yview = canvas.yview()
        canvas.delete("all")
        previous_images = getattr(self, "bubble_images", {})
        self.bubble_images = {}
        y = 14
        self.bubble_offsets = []
        matches = set(self.matches)
        active = self.matches[self.match_index] if self.matches else None
        if not self.messages and self.searchable:
            canvas.create_text(width / 2, 44, anchor="n", width=width - 28,
                               text="As mensagens do teste aparecem aqui.", fill=self.palette["muted"],
                               font=self.body_font, justify="center")
        for number, (role, message, timestamp) in enumerate(self.messages):
            name = "Cliente simulado" if self.searchable and role == "user" else SPEAKERS[role]
            parts = timestamp.split()
            time = parts[1] if len(parts) > 1 and self.searchable else timestamp
            heading = f"{name} · {time}" if time else name
            desired = max(self.caption_font.measure(heading),
                          max(self.body_font.measure(line[:180]) for line in message.split("\n")))
            limit = max(48, min(desired + 28, int(width * (.94 if role == "detail" else .78))))
            left = width - limit - 14 if role == "user" else 14
            right = left + limit
            self.bubble_offsets.append(y)
            anchor = "ne" if role == "user" else "nw"
            caption = canvas.create_text(right if role == "user" else left, y, anchor=anchor,
                                         text=heading, font=self.caption_font, width=limit,
                                         justify="right" if role == "user" else "left",
                                         fill=self.palette.get(f"{role}_speaker", self.palette["muted"]))
            top = canvas.bbox(caption)[3] + 5
            text_id = canvas.create_text(left + 13, top + 10, anchor="nw", width=limit - 26,
                                         text=message, font=self.body_font, fill=self.palette["text"])
            bottom = canvas.bbox(text_id)[3] + 10
            fill = self.palette.get(f"{role}_message", self.palette["surface"])
            radius = min(16, limit // 3, (bottom - top) // 3)
            outline = self.palette["active"] if number == active else self.palette["accent"] if number in matches else None
            key = (limit, bottom - top, radius, fill, outline, 2 if number == active else 1)
            if key not in self.bubble_images:
                self.bubble_images[key] = previous_images.get(key) or rounded_image(canvas, *key)
            shape = canvas.create_image(left, top, image=self.bubble_images[key], anchor="nw")
            canvas.tag_lower(shape, text_id)
            y = bottom + 13
        canvas.configure(scrollregion=(0, 0, width, max(y + 2, 74)))
        canvas.yview_moveto(yview[0] if yview else 0)

    def resize(self, event=None):
        width = (event.width if event else self.text.winfo_width()) - 30
        if width < 60:
            return
        margin = 8
        for tag, role, desired in self.bubbles:
            bubble_width = min(max(110, desired + 14), round(width * 0.78))
            if role == "user":
                left, right = width - bubble_width, margin
            elif role == "bot":
                left, right = margin, width - bubble_width
            else:
                left, right = margin, margin
            self.text.tag_configure(tag, lmargin1=left, lmargin2=left, rmargin=right)

    def apply_palette(self, palette):
        self.palette = palette
        self.canvas.configure(background=palette["field"], highlightbackground=palette["border"],
                              highlightcolor=palette["accent"], yscrollincrement=18)
        self.draw_bubbles()
        self.text.configure(background=palette["field"], foreground=palette["text"],
                            highlightbackground=palette["border"], highlightcolor=palette["accent"],
                            highlightthickness=0, selectbackground=palette["selection_text"],
                            selectforeground="#ffffff")
        self.copy_menu.configure(background=palette["surface"], foreground=palette["text"],
                                 activebackground=palette["selected"], activeforeground=palette["text"])
        self.text.tag_configure("separator", spacing3=9)
        self.text.tag_configure("search_match", background=palette["selected"], foreground=palette["text"])
        for role in SPEAKERS:
            background = palette.get(f"{role}_message", palette["surface"])
            foreground = palette.get(f"{role}_speaker", palette["muted"])
            self.text.tag_configure(role, background=background, spacing2=2, spacing3=3)
            if "lmargincolor" in self.text.tag_configure(role):
                self.text.tag_configure(role, lmargincolor=palette["field"], rmargincolor=palette["field"])
            self.text.tag_configure(f"{role}_speaker", foreground=foreground,
                                    font=(self.body_font.actual("family"), 9),
                                    justify="right" if role == "user" else "left", spacing1=3)
        self.text.tag_raise("sel")
        if self.expanded is not None:
            self.expanded.apply_palette(palette)

    def show(self, turns=(), detail="", *, follow=False):
        messages = []
        for turn in turns:
            messages.append(("user", turn["message"], local_time(turn.get("sent_at"))))
            timestamps = turn.get("reply_received_at", [])
            for index, reply in enumerate(turn["replies"]):
                if reply:
                    received = timestamps[index] if index < len(timestamps) else None
                    messages.append(("bot", reply, local_time(received)))
        if detail:
            messages.append(("detail", detail, ""))
        self.set_messages(messages, follow=follow)

    def set_messages(self, messages, *, follow=False):
        self.raw_messages = tuple(messages)
        messages = [(role, text, stamp if self.show_times else "") for role, text, stamp in messages
                    if role != "detail" or self.show_events]
        if messages == self.messages:
            return
        position, end = self.shown_widget().yview()
        follow_bottom = follow and self.auto_scroll and end >= .98
        self.messages = messages
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        if self.bubbles:
            self.text.tag_delete(*(tag for tag, _, _ in self.bubbles))
        self.bubbles = []
        self.message_ranges = []
        for number, (role, message, timestamp) in enumerate(messages):
            heading = f"{SPEAKERS[role]} · {timestamp}" if timestamp else SPEAKERS[role]
            longest = max([heading, *message.split("\n")], key=len)
            tag = f"bubble_{number}"
            self.bubbles.append((tag, role, self.body_font.measure(longest[:150])))
            self.text.insert("end", heading + ":\n\n", (f"{role}_speaker",))
            start = self.text.index("end-1c")
            self.text.insert("end", message)
            self.message_ranges.append((start, self.text.index("end-1c")))
            self.text.insert("end", "\n")
            self.text.insert("end", "\n", ("separator",))
        self.resize()
        self.text.tag_raise("sel")
        self.text.configure(state="disabled")
        self.text.yview_moveto(1 if follow_bottom else position if follow else 0)
        if self.searchable and self.query.get().strip():
            self.find_matches()
            self.display_matches(jump=not follow)
        else:
            self.draw_bubbles()
            self.canvas.yview_moveto(1 if follow_bottom else position if follow else 0)
        if self.expanded is not None:
            self.expanded.set_messages(self.raw_messages, follow=follow)

    def select_all(self, event=None):
        self.text.tag_add("sel", "1.0", "end-1c")
        return "break"

    def copy(self):
        if not self.messages:
            return
        text = "\n\n".join(
            f"{'CLIENTE' if role == 'user' else 'CHATBOT'}:\n\n{message}"
            for role, message, _ in self.raw_messages if role in {"user", "bot"}
        )
        self.clipboard_clear()
        self.clipboard_append(text)

    def open_copy_menu(self, event):
        self.copy_menu.entryconfigure(0, state="normal" if self.text.tag_ranges("sel") else "disabled")
        self.copy_menu.entryconfigure(1, state="normal" if self.messages else "disabled")
        try:
            self.copy_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.copy_menu.grab_release()

    def expand(self):
        if self.expanded is not None:
            self.expanded.winfo_toplevel().lift()
            return
        if not self.allow_expand:
            return
        parent = self.winfo_toplevel()
        popup = tk.Toplevel(parent)
        popup.title("Conversa")
        popup.transient(parent)
        popup.geometry(f"{min(1000, parent.winfo_screenwidth() - 100)}x"
                       f"{min(740, parent.winfo_screenheight() - 120)}+38+38")
        self.expanded = ConversationView(popup, expandable=False, searchable=self.searchable)
        self.expanded.pack(fill="both", expand=True, padx=14, pady=14)
        if self.palette:
            self.expanded.apply_palette(self.palette)
            popup.configure(background=self.palette["canvas"])
        for key in ("show_times", "show_events", "auto_scroll"):
            value = getattr(self, key)
            setattr(self.expanded, key, value)
            if self.searchable:
                self.expanded.display_vars[key].set(value)
        self.expanded.set_messages(self.raw_messages)
        if self.selectable:
            self.expanded.toggle_selection()
        if self.searchable:
            self.expanded.query.set(self.query.get())
        position = self.shown_widget().yview()[0]
        child = self.expanded
        self.update_idletasks()
        child.shown_widget().yview_moveto(position)

        def close(event=None):
            self.expanded = None
            popup.destroy()

        actions = ttk.Frame(popup)
        actions.pack(fill="x", padx=14, pady=(0, 12))
        ttk.Button(actions, text="Copiar conversa", command=self.copy).pack(side="left")
        ttk.Button(actions, text="Alternar seleção de texto", command=self.expanded.toggle_selection).pack(
            side="left", padx=6)
        ttk.Button(actions, text="Fechar", command=close).pack(side="right")
        popup.bind("<Escape>", close)
        popup.protocol("WM_DELETE_WINDOW", close)
        return self.expanded
