"""Editor e ordem dos prompts da fila de testes."""

import tkinter as tk
from tkinter import messagebox, ttk
from uuid import uuid4

from src.chatprobe.desktop_layout import update_tree_rows
from src.chatprobe.desktop_prompt import PromptEditor


def prompt_preview(prompt, title="", limit=75):
    preview = " ".join((title or prompt).split(maxsplit=limit))
    return preview if len(preview) <= limit else preview[:limit - 1] + "..."


class NightQueue(ttk.Frame):
    def __init__(self, parent, prompts, save_prompts, set_status, *, titles=(), origins=(), notify=lambda message: None):
        super().__init__(parent)
        self.prompts = prompts
        self.titles = tuple(titles[index] if index < len(titles) else "" for index in range(len(prompts)))
        self.origins = tuple(origins[index] if index < len(origins) else None for index in range(len(prompts)))
        self.save_prompts = save_prompts
        self.set_status, self.notify = set_status, notify
        self.editing = None
        self.running = False
        self.ids = tuple(uuid4().hex for _ in prompts)
        self.selected = set()
        self.states = {}
        self.attempts = {}
        self.runtime_remove = None
        self.undo = None
        self.anchor = None
        self.available_filters = None
        self.search = tk.StringVar()
        self.product_filter = tk.StringVar(value="Todos")
        self.collection_filter = tk.StringVar(value="Todas")
        self.state_filter = tk.StringVar(value="Todos")
        panes = ttk.Panedwindow(self, orient="horizontal")
        panes.pack(fill="both", expand=True)

        queue = self.queue = ttk.Labelframe(panes, text="Prompts na fila", padding=10, style="Card.TLabelframe")
        queue.columnconfigure(0, weight=1)
        queue.rowconfigure(3, weight=1)
        filters = ttk.Frame(queue)
        filters.grid(row=0, columnspan=2, sticky="ew", pady=(0, 5))
        ttk.Label(filters, text="Buscar").pack(side="left")
        ttk.Entry(filters, textvariable=self.search, width=12).pack(side="left", fill="x", expand=True, padx=(6, 0))
        self.filters_menu = ttk.Menubutton(filters, text="Filtros…")
        self.filters_menu.pack(side="right", padx=(4, 0))
        self.actions = ttk.Menubutton(queue, text="Ações da fila")
        self.actions.grid(row=1, column=0, sticky="w")
        menu = tk.Menu(self.actions, tearoff=False)
        for title, action in (("Selecionar todos os visíveis", self.select_all), ("Desmarcar todos", self.clear_checked),
                              ("Remover selecionados", self.remove_checked), ("Limpar finalizados", self.clear_finished),
                              ("Limpar fila", self.clear_queue), ("Desfazer remoção", self.undo_remove)):
            menu.add_command(label=title, command=action)
        self.actions.configure(menu=menu)
        self.count = ttk.Label(queue, style="Subtitle.TLabel")
        self.count.grid(row=2, column=0, sticky="w", pady=(3, 0))
        self.items = ttk.Treeview(queue, show="tree", selectmode="browse", height=5, style="Queue.Treeview")
        self.items.column("#0", width=120, minwidth=30, stretch=True)
        self.items.grid(row=3, column=0, sticky="nsew")
        self.items.bind("<Button-1>", self.check_click)
        self.items.bind("<Control-a>", self.select_all)
        self.items.bind("<Escape>", self.clear_checked)
        self.items.bind("<Delete>", self.remove_checked)
        self.items.bind("<Control-z>", self.undo_remove)
        self.items.bind("<space>", self.check_focused)
        self.items.tag_configure("checked", font=("Segoe UI", 10, "bold"))
        for value in (self.search, self.product_filter, self.collection_filter, self.state_filter):
            value.trace_add("write", lambda *_: self.refresh())
        self.items.bind("<<TreeviewSelect>>", self.select_prompt)
        self.items.bind("<Alt-Up>", lambda event: self.move_prompt(-1))
        self.items.bind("<Alt-Down>", lambda event: self.move_prompt(1))
        scrollbar = ttk.Scrollbar(queue, orient="vertical", command=self.items.yview)
        scrollbar.grid(row=3, column=1, sticky="ns")
        self.items.configure(yscrollcommand=scrollbar.set)
        actions = ttk.Frame(queue)
        actions.grid(row=4, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.up = ttk.Button(actions, text="Subir", command=lambda: self.move_prompt(-1))
        self.down = ttk.Button(actions, text="Descer", command=lambda: self.move_prompt(1))
        self.remove_button = ttk.Button(actions, text="Excluir", command=self.remove_prompt)
        for button in (self.up, self.down, self.remove_button):
            button.pack(side="left", padx=(0, 4))

        self.form = ttk.Labelframe(panes, text="Prompt inicial", padding=10, style="Card.TLabelframe")
        panes.add(self.form, weight=3)
        panes.add(queue, weight=2)
        self.prompt_editor = PromptEditor(self.form, expandable=False, rows=3)
        self.prompt_editor.pack(fill="both", expand=True)
        self.editor = self.prompt_editor.text
        actions = ttk.Frame(self.form)
        actions.pack(side="bottom", fill="x", pady=(8, 0), before=self.prompt_editor)
        self.save_button = ttk.Button(actions, command=self.save_prompt, style="Primary.TButton")
        self.save_button.pack(side="left")
        self.new_button = ttk.Button(actions, text="Novo prompt", command=self.new_prompt)
        self.new_button.pack(side="left", padx=(5, 0))
        self.prompt_editor.expander = ttk.Button(actions, text="Ampliar editor", command=self.prompt_editor.expand)
        self.prompt_editor.expander.pack(side="left", padx=(5, 0))
        self.refresh()
        self.load_prompt(None)

    def refresh(self):
        self.refresh_heading()
        search = self.search.get().strip().casefold()
        product_filter = self.product_filter.get()
        collection_filter = self.collection_filter.get()
        state_filter = self.state_filter.get()
        visible = {}
        products, collections = set(), set()
        for index, (identifier, prompt, title, origin) in enumerate(zip(self.ids, self.prompts, self.titles, self.origins)):
            source = origin if isinstance(origin, dict) else {}
            product, collection = source.get("library_product") or "", source.get("library_collection_name") or ""
            products.add(product)
            collections.add(collection)
            if product_filter not in ("Todos", product) or collection_filter not in ("Todas", collection):
                continue
            if state_filter not in ("Todos", self.states.get(identifier, "Pendente")):
                continue
            if search and search not in " ".join((prompt, title, product, collection)).casefold():
                continue
            visible[identifier] = self.row_display(index)
        update_tree_rows(self.items, visible)
        self.update_count()
        if self.available_filters != (products, collections):
            self.rebuild_filters(products, collections)
            self.available_filters = products, collections

    def refresh_heading(self):
        states = [self.states.get(key, "Pendente") for key in self.ids]
        self.queue.configure(text=(f"Fila ({len(self.prompts)}) · {states.count('Ativo')} ativos · "
                                   f"{states.count('Concluído')} concluídos · {states.count('Erro')} erros"))

    def row_display(self, index):
        identifier = self.ids[index]
        origin = self.origins[index]
        product = origin.get("library_product") if isinstance(origin, dict) else None
        state = self.states.get(identifier, "Pendente")
        checked = identifier in self.selected
        mark = "☑" if checked else "☐" if self.removable(identifier) else "·"
        attempt = self.attempts.get(identifier)
        suffix = " · ".join(filter(None, (product, state, f"Tentativa {attempt}/2" if attempt else None)))
        return f"{mark}  {index + 1}. {prompt_preview(self.prompts[index], self.titles[index], 58)} · {suffix}", (
            ("checked",) if checked else ()
        )

    def refresh_row(self, identifier):
        if self.items.exists(identifier):
            caption, tags = self.row_display(self.ids.index(identifier))
            self.items.item(identifier, text=caption, tags=tags)

    def rebuild_filters(self, products, collections):
        menu = getattr(self, "filters", None)
        if menu is None:
            self.filters = menu = tk.Menu(self.filters_menu, tearoff=False)
            self.filters_menu.configure(menu=menu)
        menu.delete(0, "end")
        for child in menu.winfo_children():
            child.destroy()
        for label, variable, values in (
            ("Produto", self.product_filter, ("Todos", *sorted(products - {""}))),
            ("Coleção", self.collection_filter, ("Todas", *sorted(collections - {""}))),
            ("Status", self.state_filter, ("Todos", "Pendente", "Ativo", "Concluído", "Erro", "Interrompido")),
        ):
            submenu = tk.Menu(menu, tearoff=False)
            for value in values:
                submenu.add_radiobutton(label=value, variable=variable, value=value)
            menu.add_cascade(label=label, menu=submenu)

    def update_count(self):
        hidden = len(self.selected.difference(self.items.get_children()))
        self.count.configure(text=f"{len(self.selected)} selecionado(s)" + (f" · {hidden} fora dos filtros" if hidden else ""))

    def removable(self, key):
        return self.states.get(key) != "Ativo" and (not self.running or self.runtime_remove is not None)

    def toggle_checked(self, key, interval=False):
        if not key or not self.removable(key):
            return "break"
        if interval and self.anchor in self.items.get_children():
            visible = self.items.get_children()
            positions = sorted((visible.index(key), visible.index(self.anchor)))
            self.selected.update(item for item in visible[positions[0]:positions[1]+1] if self.removable(item))
        else:
            self.selected.symmetric_difference_update((key,))
        self.anchor = key
        self.refresh()
        if self.items.exists(key):
            self.items.focus(key)
            self.items.see(key)
        return "break"

    def check_click(self, event):
        item = self.items.identify_row(event.y)
        if item and (event.x < 30 or event.state & 5):
            self.items.focus_set()
            return self.toggle_checked(item, interval=bool(event.state & 1))

    def check_focused(self, event=None):
        return self.toggle_checked(self.items.focus())

    def select_all(self, event=None):
        self.selected.update(key for key in self.items.get_children() if self.removable(key))
        self.refresh()
        return "break"

    def clear_checked(self, event=None):
        self.selected.clear()
        self.refresh()
        return "break"

    def remove_checked(self, event=None):
        self.remove_ids(self.selected)
        return "break"

    def clear_finished(self):
        self.remove_ids(key for key, state in self.states.items() if state in {"Concluído", "Erro", "Interrompido"})

    def clear_queue(self):
        self.remove_ids(self.ids)

    def remove_ids(self, keys):
        keys = {key for key in keys if key in self.ids and self.removable(key)}
        if not keys or not messagebox.askyesno("Remover da fila", f"Remover {len(keys)} item(ns) da fila?", parent=self):
            return
        if not self.running and not self.discard_draft():
            return
        active_run = self.runtime_remove is not None
        if active_run:
            keys = self.runtime_remove(keys)
        if not keys:
            self.set_status("Os itens selecionados já foram iniciados ou removidos.")
            return
        snapshot = self.prompts, self.titles, self.origins, self.ids, self.states.copy()
        kept = [index for index, key in enumerate(self.ids) if key not in keys]
        values = [tuple(series[index] for index in kept) for series in snapshot[:4]]
        if self.persist(*values[:3], ids=values[3]):
            self.undo = None if active_run else snapshot
            self.selected.difference_update(keys)
            self.load_prompt(None)
            self.refresh()
            self.set_status(f"{len(keys)} item(ns) removido(s) da fila.")
            self.notify(f"{len(keys)} item(ns) removido(s).")

    def undo_remove(self, event=None):
        if not self.running and self.undo and self.discard_draft():
            prompts, titles, origins, ids, states = self.undo
            if self.persist(prompts, titles, origins, ids=ids):
                self.states = states
                self.undo = None
                self.load_prompt(None)
                self.refresh()
                self.set_status("Remoção desfeita.")
        return "break"

    def update_attempt(self, identifier, attempt):
        if identifier in self.ids:
            self.attempts[identifier] = attempt
            self.refresh_row(identifier)

    def update_state(self, identifier, status):
        if identifier in self.ids:
            self.states[identifier] = status
            if status == "Ativo":
                self.selected.discard(identifier)
            if self.state_filter.get() == "Todos":
                self.refresh_row(identifier)
                self.refresh_heading()
                self.update_count()
            else:
                self.refresh()

    def load_prompt(self, index):
        self.editing = index
        if index is None:
            self.items.selection_remove(*self.items.selection())
            self.prompt_editor.set_value("")
        else:
            key = self.ids[index]
            if self.items.exists(key):
                self.items.selection_set(key)
                self.items.see(key)
            self.prompt_editor.set_value(self.prompts[index], self.titles[index])
        self.save_button.configure(text="Adicionar à fila" if index is None else "Salvar alterações")
        self.select_actions()

    def select_actions(self):
        index = self.editing
        for widget, enabled in ((self.up, index is not None and index > 0),
                                (self.down, index is not None and index + 1 < len(self.prompts)),
                                (self.remove_button, index is not None)):
            widget.state(["!disabled" if enabled and not self.running else "disabled"])

    def has_draft(self):
        text, title = self.prompt_editor.value(), self.prompt_editor.title_var.get().strip()
        return (text, title) != ((self.prompts[self.editing], self.titles[self.editing])
                                 if self.editing is not None else ("", ""))

    def discard_draft(self):
        return not self.has_draft() or messagebox.askyesno(
            "Alterações no prompt", "Descartar as alterações ainda não salvas?", parent=self,
        )

    def select_prompt(self, event=None):
        selection = self.items.selection()
        if not selection or self.running:
            return
        index = self.ids.index(selection[0])
        if self.editing == index:
            return
        if self.discard_draft():
            self.load_prompt(index)
        elif self.editing is None:
            self.items.selection_remove(*selection)
        else:
            key = self.ids[self.editing]
            if self.items.exists(key):
                self.items.selection_set(key)

    def new_prompt(self, focus=True):
        if self.discard_draft():
            self.load_prompt(None)
            if focus:
                self.editor.focus_set()

    def persist(self, prompts, titles, origins, *, ids=None):
        if not self.save_prompts(tuple(prompts), tuple(titles), tuple(origins)):
            return False
        self.ids = tuple(ids) if ids is not None else (
            self.ids[:len(prompts)] + tuple(uuid4().hex for _ in range(len(prompts) - len(self.ids))))
        self.prompts, self.titles, self.origins = tuple(prompts), tuple(titles), tuple(origins)
        self.undo = None
        self.refresh()
        return True

    def save_prompt(self):
        text = self.prompt_editor.value()
        title = self.prompt_editor.title_var.get().strip()
        if not text.strip():
            self.set_status("Escreva um prompt para adicionar à fila.")
            return False
        prompts, titles, origins = list(self.prompts), list(self.titles), list(self.origins)
        index = self.editing
        if index is None:
            prompts.append(text)
            titles.append(title)
            origins.append(None)
        else:
            if isinstance(origins[index], dict) and prompts[index] != text:
                origins[index] = dict(origins[index], library_prompt_version=None)
            prompts[index], titles[index] = text, title
        if not self.persist(prompts, titles, origins):
            return False
        self.load_prompt(index)
        self.set_status(f"{len(self.prompts)} prompt(s) na fila.")
        return True

    def remove_prompt(self):
        index = self.editing
        if index is not None:
            self.remove_ids((self.ids[index],))

    def move_prompt(self, delta):
        index = self.editing
        if self.running or index is None or not 0 <= index + delta < len(self.prompts):
            return "break"
        if self.has_draft() and not self.save_prompt():
            return "break"
        other = index + delta
        prompts, titles, origins = list(self.prompts), list(self.titles), list(self.origins)
        prompts[index], prompts[other] = prompts[other], prompts[index]
        titles[index], titles[other] = titles[other], titles[index]
        origins[index], origins[other] = origins[other], origins[index]
        ids = list(self.ids)
        ids[index], ids[other] = ids[other], ids[index]
        if self.persist(prompts, titles, origins, ids=ids):
            self.load_prompt(other)
        return "break"

    def append_history(self, records):
        if not self.commit_draft():
            return False
        first = len(self.prompts)
        if self.persist(self.prompts + tuple(item["prompt_text"] for item in records),
                        self.titles + tuple(item.get("title") or "" for item in records),
                        self.origins + tuple({"source_test_id": item.get("id"), "source_batch_id": item.get("batch_id"),
                                              "library_product": item.get("product"), "tags": item.get("tags", [])}
                                             if "queue_status" in item or item.get("tags") else item["id"]
                                             for item in records)):
            self.load_prompt(first)
            return True
        return False

    def commit_draft(self):
        return not self.has_draft() or self.save_prompt()

    def set_running(self, running):
        self.running = running
        if running:
            self.undo = None
        else:
            self.runtime_remove = None
        self.refresh()
        self.prompt_editor.set_enabled(not running)
        self.items.configure(selectmode="none" if running else "browse")
        for widget in (self.save_button, self.new_button):
            widget.state(["disabled" if running else "!disabled"])
        self.select_actions()
