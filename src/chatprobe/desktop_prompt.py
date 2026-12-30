"""Editor de prompts reutilizável, com cópia fiel e edição expandida."""

import tkinter as tk
from tkinter import ttk


def token_estimate(text):
    return (len(text.encode("utf-8")) + 3) // 4


class PromptEditor(ttk.Frame):
    def __init__(self, parent, *, title=True, expandable=True, rows=5, readonly=False, scenario=False, expand_panel=None,
                 panel=False):
        panel_style = "Panel.TFrame" if scenario or panel else "TFrame"
        super().__init__(parent, style=panel_style)
        self.palette = None
        self.scenario = scenario
        self.readonly = readonly
        self.ai_mode = False
        self.title_var = tk.StringVar()
        self.hint = ttk.Label(self, style="Warning.TLabel", wraplength=440)
        self.title_entry = None
        self.expander = None
        self.expanded = None
        self.expand_panel = expand_panel
        self.clear_button = None
        if scenario:
            self.build_scenario_fields(expandable)
        elif title:
            row = ttk.Frame(self)
            row.pack(fill="x", pady=(0, 5))
            ttk.Label(row, text="Título opcional").pack(side="left", padx=(0, 8))
            self.title_entry = ttk.Entry(row, textvariable=self.title_var, width=14)
            self.title_entry.pack(side="left", fill="x", expand=True)
            if expandable:
                self.expander = ttk.Button(row, text="Ampliar editor", command=self.expand)
                self.expander.pack(side="right", padx=(6, 0))
        container = ttk.Frame(self, style=panel_style)
        container.pack(fill="both", expand=True)
        self.text = tk.Text(container, wrap="word", width=18, height=rows, padx=10, pady=8,
                            undo=True, maxundo=-1, relief="flat", font="TkDefaultFont")
        scrollbar = ttk.Scrollbar(container, orient="vertical", command=self.text.yview)
        scrollbar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.text.configure(yscrollcommand=scrollbar.set)
        footer = ttk.Frame(self, style=panel_style)
        footer.bind("<Configure>", self.wrap_stats)
        footer.pack(side="bottom", fill="x", pady=(5, 0), before=container)
        if scenario:
            self.clear_button = ttk.Button(footer, text="Limpar", command=self.clear_prompt, style="Compact.TButton")
            self.clear_button.pack(side="right", padx=(6, 0))
            figures = ttk.Frame(footer, style="Panel.TFrame")
            figures.pack(side="left", fill="x", expand=True)
            self.stats = ttk.Label(figures, style="PanelMuted.TLabel")
            self.stats.grid(row=0, column=0, sticky="w")
            self.estimate = ttk.Label(figures, style="TokenEstimate.TLabel")
            self.estimate.grid(row=0, column=1, padx=(7, 0), sticky="w")
            self.estimate.grid_remove()
            figures.bind("<Configure>", self.arrange_figures)
        else:
            self.stats = ttk.Label(footer, style="PanelMuted.TLabel" if panel else "Subtitle.TLabel")
            self.stats.pack(side="left")
            if expandable and not title:
                self.expander = ttk.Button(footer, text="Ampliar editor", command=self.expand,
                                           style="Quiet.TButton" if panel else "TButton")
                self.expander.pack(side="right")
        self.text.bind("<<Modified>>", self.refresh_stats)
        self.text.bind("<Control-a>", self.select_all)
        self.text.bind("<Control-Shift-e>", lambda event: self.expand() if self.expander else None)
        self.refresh_stats()
        if readonly:
            self.text.configure(state="disabled")
            if self.title_entry:
                self.title_entry.state(["readonly"])

    def build_scenario_fields(self, expandable):
        title_row = ttk.Frame(self, style="Panel.TFrame")
        title_row.pack(fill="x", pady=(0, 3))
        ttk.Label(title_row, text="Título do teste", style="Panel.TLabel").pack(side="left")
        ttk.Label(title_row, text="Opcional", style="PanelMuted.TLabel").pack(side="left", padx=(8, 0))
        self.title_entry = ttk.Entry(self, textvariable=self.title_var, width=14, style="Setup.TEntry")
        self.title_entry.pack(fill="x", pady=(0, 7))
        self.title_hint = ttk.Label(self, text="Ex.: Impressora — Cupom não impresso", style="FieldHint.TLabel")
        self.title_hint.bind("<Button-1>", lambda _: self.title_entry.focus_set())
        self.title_entry.bind("<FocusIn>", lambda _: self.title_hint.place_forget())
        self.title_entry.bind("<FocusOut>", lambda _: self.show_title_hint())
        self.title_var.trace_add("write", self.show_title_hint)
        self.show_title_hint()

        row = ttk.Frame(self, style="Panel.TFrame")
        row.pack(fill="x", pady=(0, 3))
        self.scenario_label = ttk.Label(row, text="Roteiro JSON", style="PanelMuted.TLabel")
        self.scenario_label.pack(side="left")
        if expandable:
            self.expander = ttk.Button(row, text="Ampliar editor", command=self.expand, style="Compact.TButton")
            self.expander.pack(side="right")

    def show_title_hint(self, *args):
        if self.title_var.get() or self.title_entry.focus_get() is self.title_entry:
            self.title_hint.place_forget()
        else:
            self.title_hint.place(in_=self.title_entry, x=9, rely=.5, anchor="w",
                                  relwidth=1, width=-19)

    def clear_prompt(self):
        if self.text.cget("state") == "normal" and self.value():
            self.text.edit_separator()
            self.text.delete("1.0", "end")
            self.text.edit_separator()
            self.refresh_stats()
            self.text.focus_set()

    def arrange_figures(self, event=None):
        if self.ai_mode:
            fits = self.stats.winfo_reqwidth() + self.estimate.winfo_reqwidth() + 7 <= self.stats.master.winfo_width()
            self.estimate.grid(row=0 if fits else 1, column=1 if fits else 0, padx=(7 if fits else 0, 0),
                               sticky="w")
        else:
            self.estimate.grid_remove()

    def wrap_stats(self, event):
        if self.scenario:
            return
        reserved = self.expander.winfo_reqwidth() + 8 if self.expander and self.expander.master is event.widget else 0
        self.stats.configure(wraplength=max(65, event.width - reserved - 4))

    def select_all(self, event=None):
        self.text.tag_add("sel", "1.0", "end-1c")
        return "break"

    def value(self):
        return self.text.get("1.0", "end-1c")

    def set_value(self, text, title=""):
        state = self.text.cget("state")
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text)
        self.text.configure(state=state)
        self.text.edit_reset()
        self.title_var.set(title)
        self.refresh_stats()

    def set_ai_mode(self, enabled):
        self.ai_mode = enabled
        if self.scenario:
            self.scenario_label.configure(text="Prompt inicial" if enabled else "Roteiro JSON")
        self.refresh_stats()

    def refresh_stats(self, event=None):
        if event is not None and not self.text.edit_modified():
            return
        text = self.value()
        if self.text.edit_modified():
            self.text.edit_modified(False)
        estimate = token_estimate(text) if self.ai_mode else 0
        label = f"{len(text):,} caracteres".replace(",", ".")
        if self.scenario:
            self.stats.configure(text=label)
            self.estimate.configure(text=f"~{estimate:,} tokens estimados".replace(",", "."))
            self.arrange_figures()
            self.clear_button.state(["!disabled" if text and self.text.cget("state") == "normal" else "disabled"])
        else:
            if self.ai_mode:
                label += f" · ~{estimate:,} tokens estimados".replace(",", ".")
            self.stats.configure(text=label)
        if estimate >= 8192:
            self.hint.configure(text="Prompt longo. Confira a janela de contexto do modelo selecionado.")
            self.hint.pack(side="bottom", anchor="w", pady=(3, 0), before=self.text.master)
        else:
            self.hint.pack_forget()

    def set_enabled(self, enabled):
        self.text.configure(state="normal" if enabled else "disabled")
        for widget in (self.expander, self.title_entry):
            if widget is not None:
                widget.state(["!disabled" if enabled else "disabled"])
        if self.clear_button is not None:
            self.clear_button.state(["!disabled" if enabled and self.value() else "disabled"])

    def apply_palette(self, palette):
        self.palette = palette
        self.text.configure(background=palette["field"], foreground=palette["text"],
                            insertbackground=palette["text"], selectbackground=palette["selected"],
                            selectforeground=palette["text"], highlightbackground=palette["border"],
                            highlightcolor=palette["accent"], highlightthickness=1)

    def expand(self):
        if self.text.cget("state") == "disabled" and not self.readonly:
            return
        inline = self.expand_panel

        def close(event=None):
            value, title = enlarged.value(), enlarged.title_var.get()
            if value != self.value():
                self.text.edit_separator()
                self.text.delete("1.0", "end")
                self.text.insert("1.0", value)
                self.text.edit_separator()
            self.title_var.set(title)
            self.text.mark_set("insert", enlarged.text.index("insert"))
            self.text.see("insert")
            self.expanded = None
            if inline:
                inline.close()
            else:
                popup.destroy()
            self.text.focus_set()

        if inline:
            container = inline.open("Editor de prompt", on_back=close)
            self.expanded = inline
        else:
            parent = self.winfo_toplevel()
            popup = tk.Toplevel(parent)
            popup.title("Editor de prompt")
            popup.transient(parent)
            width = min(1000, parent.winfo_screenwidth() - 100)
            height = min(750, parent.winfo_screenheight() - 120)
            popup.geometry(f"{width}x{height}+32+32")
            container = self.expanded = popup
        enlarged = PromptEditor(container, title=self.title_entry is not None, expandable=False, readonly=self.readonly)
        enlarged.pack(fill="both", expand=True, padx=0 if inline else 14, pady=(0 if inline else 14, 0))
        enlarged.set_value(self.value(), self.title_var.get())
        enlarged.set_ai_mode(self.ai_mode)
        if self.palette:
            enlarged.apply_palette(self.palette)
        enlarged.text.mark_set("insert", self.text.index("insert"))
        enlarged.text.see("insert")
        if inline:
            enlarged.text.bind("<Escape>", close)
        else:
            if self.palette:
                popup.configure(background=self.palette["canvas"])
            ttk.Button(popup, text="Voltar ao editor", style="Primary.TButton", command=close).pack(
                anchor="e", padx=14, pady=10)
            popup.bind("<Escape>", close)
            popup.protocol("WM_DELETE_WINDOW", close)
            popup.grab_set()
        enlarged.text.focus_set()
        return enlarged
