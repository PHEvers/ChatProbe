"""Interface da Biblioteca local."""

import sqlite3
import tkinter as tk
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, ttk
from uuid import uuid4

from src.chatprobe.browser.smoke import PRODUCT_OPTIONS
from src.chatprobe.browser.version import RESOURCE_ROOT
from src.chatprobe.desktop_preferences import write_text_atomically
from src.chatprobe.desktop_layout import InlinePanel, SummaryCards, update_tree_rows
from src.chatprobe.desktop_prompt import PromptEditor
from src.chatprobe.storage.library import Prompt, content_key, export_library, import_records


class LibraryView(ttk.Frame):
    def __init__(self, parent, library, open_test, enqueue, history, *, notify=lambda message: None):
        super().__init__(parent)
        self.library, self.open_test, self.enqueue, self.history = library, open_test, enqueue, history
        self.notify = notify
        self.rows, self.groups = {}, {}
        self.collection_data = {}
        self.collection_tree_state = None
        self.refreshing = False
        self.filters = {}
        self.identifier = None
        self.edited_collection = None
        self.loaded_prompt = Prompt('', '')
        self.selected = set()
        self.status = tk.StringVar()
        ttk.Label(self, text="Biblioteca de prompts", style="Section.TLabel").pack(anchor="w", pady=(0, 10))
        ttk.Label(self, textvariable=self.status).pack(side="bottom", anchor="w", pady=3)
        workspace = ttk.Frame(self)
        workspace.pack(fill="both", expand=True)
        self.inline = InlinePanel(workspace)
        self.summary = SummaryCards(workspace, ("Prompts encontrados", "Coleções", "Selecionados"))
        self.summary.pack(fill="x", pady=(0, 8))
        bar = ttk.Frame(workspace, style="Rounded.TFrame", padding=(12, 8))
        bar.pack(fill="x", pady=(0, 5))
        self.group = tk.StringVar(value="Todas as coleções")
        ttk.Label(bar, text="Buscar prompts", style="Panel.TLabel").pack(side="left", padx=(0, 6))
        self.query = ttk.Entry(bar)
        self.query.pack(side="left", fill="x", expand=True, padx=5)
        self.query.bind("<Return>", lambda event: self.refresh())
        ttk.Button(bar, text="Buscar", command=self.refresh, style="Quiet.TButton").pack(side="left", padx=(3, 4))
        ttk.Button(bar, text="Filtros...", command=self.edit_filters, style="Quiet.TButton").pack(side="left", padx=(0, 4))
        self.collections_button = ttk.Menubutton(bar, text="Coleções", style="Quiet.TMenubutton")
        self.collections_menu = tk.Menu(self.collections_button, tearoff=False, postcommand=self.update_collection_menu)
        self.collections_button.configure(menu=self.collections_menu)
        self.collections_button.pack(side="left", padx=(0, 4))
        if not library:
            self.collections_button.state(["disabled"])
        import_menu = ttk.Menubutton(bar, text="Importar…")
        import_menu.configure(style="Quiet.TMenubutton")
        menu = tk.Menu(import_menu, tearoff=False)
        menu.add_command(label="Biblioteca, Markdown ou texto…", command=self.import_file)
        menu.add_command(label="Copiar modelo JSON", command=self.copy_example)
        import_menu.configure(menu=menu)
        import_menu.pack(side="left")
        panes = ttk.Panedwindow(workspace, orient="horizontal")
        panes.pack(fill="both", expand=True, pady=6)
        collections = self.library_panel(panes, "Produtos e coleções")
        self.collection_cards = ttk.Treeview(collections, show="tree", selectmode="browse", height=7)
        self.collection_cards.column("#0", width=155, minwidth=115)
        collection_scroll = ttk.Scrollbar(collections, orient="vertical", command=self.collection_cards.yview)
        collection_scroll.pack(side="right", fill="y")
        self.collection_cards.configure(yscrollcommand=collection_scroll.set)
        self.collection_cards.pack(fill="both", expand=True)
        self.collection_cards.bind("<<TreeviewSelect>>", self.select_collection)
        list_panel = self.library_panel(panes, "Prompts salvos")
        edit = self.library_panel(panes, "Detalhes do prompt")
        panes.add(collections, weight=1)
        panes.add(list_panel, weight=2)
        panes.add(edit, weight=3)
        self.tree = ttk.Treeview(list_panel, show="tree", selectmode="extended")
        self.tree.column("#0", width=178, minwidth=120)
        scroll = ttk.Scrollbar(list_panel, orient="vertical", command=self.tree.yview)
        scroll.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=scroll.set)
        buttons = ttk.Frame(list_panel, style="Panel.TFrame")
        buttons.pack(fill="x", pady=(0, 5))
        ttk.Button(buttons, text="Novo", command=self.new_draft, style="Quiet.TButton").pack(side="left")
        ttk.Button(buttons, text="Importar JSON", command=lambda: self.import_file(json_only=True), style="Quiet.TButton").pack(side="left", padx=4)
        more_list = ttk.Menubutton(buttons, text="Ações", style="Quiet.TMenubutton")
        list_actions = tk.Menu(more_list, tearoff=False)
        for label, action in (("Exportar", self.export), ("Excluir", self.delete), ("Adicionar à fila", self.send),
                              ("Abrir no Teste", self.run)):
            list_actions.add_command(label=label, command=action)
        more_list.configure(menu=list_actions)
        more_list.pack(side="left")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.load)
        self.editor = PromptEditor(edit, title=False, expand_panel=self.inline, panel=True)
        actions = ttk.Frame(edit, style="Panel.TFrame")
        actions.pack(side="bottom", fill="x", pady=(6, 0))
        self.fields = {}
        for label, name in (("Produto", "product"), ("Título", "title"), ("Tags", "tags")):
            row = ttk.Frame(edit, style="Panel.TFrame")
            row.pack(fill="x", pady=(0, 5))
            ttk.Label(row, text=label, width=8, style="PanelMuted.TLabel").pack(side="left", padx=(0, 4))
            if name == "product":
                field = ttk.Combobox(row, state="readonly", values=("", *PRODUCT_OPTIONS), width=12)
                field.bind("<<ComboboxSelected>>", self.filter_product)
            elif name == "title":
                field = self.editor.title_entry = ttk.Entry(row, textvariable=self.editor.title_var, width=14)
            else:
                field = ttk.Entry(row, width=14)
            self.fields[name] = field
            field.pack(fill="x", expand=True)
        ttk.Label(edit, text="Prompt", style="PanelHeading.TLabel").pack(anchor="w")
        self.save_button = ttk.Button(actions, text="Salvar prompt", command=self.save, style="Primary.TButton")
        self.save_button.pack(side="left", padx=(0, 5))
        more = ttk.Menubutton(actions, text="Mais ações", style="Quiet.TMenubutton")
        menu = tk.Menu(more, tearoff=False)
        for label, callback in (("Duplicar", lambda: self.save(copy=True)), ("Versões", self.versions),
                                ("Mover ou copiar", self.transfer), ("Ver no histórico", self.show_history)):
            menu.add_command(label=label, command=callback)
        more.configure(menu=menu)
        more.pack(side="left")
        self.editor.pack(fill="both", expand=True)
        if library:
            self.report(library.migrate_products)
        self.refresh()

    @staticmethod
    def library_panel(parent, title):
        panel = ttk.Frame(parent, padding=11, style="Rounded.TFrame")
        ttk.Label(panel, text=title, style="PanelHeading.TLabel").pack(anchor="w", pady=(0, 7))
        return panel

    def report(self, operation):
        try:
            return operation()
        except (sqlite3.Error, ValueError, TypeError, OSError) as error:
            self.status.set(str(error) if isinstance(error, ValueError) else "Operação local indisponível.")
            return None

    def refresh(self):
        if not self.library:
            self.status.set("SQLite indisponível.")
            return
        def read():
            current = self.groups.get(self.group.get())
            collections = self.library.collections(with_product=True)
            self.collection_data = {key: (name, description, product) for key, name, description, _, product in collections}
            self.groups = {"Todas as coleções": None}
            labels = {key: f"{name} · {product or 'Sem produto'} [{key[:6]}]"
                      for key, name, _, _, product in collections}
            self.groups.update({label: key for key, label in labels.items()})
            group = labels.get(current, "Todas as coleções")
            self.group.set(group)
            scope = self.fields["product"].get()
            tree = self.collection_cards
            tree_state = (tuple(collections), scope)
            if self.collection_tree_state != tree_state:
                opened = {key: tree.item(key, "open") for key in tree.get_children()}
                tree.delete(*tree.get_children())
                tree.insert("", "end", iid="Todas as coleções", text="Todas as coleções")
                for product in (*PRODUCT_OPTIONS, ""):
                    children = [row for row in collections if row[4] == product]
                    if not children and product != scope:
                        continue
                    root = "product:" + product
                    tree.insert("", "end", iid=root, text=product or "A classificar",
                                open=product == scope or opened.get(root, not scope))
                    for key, name, _, count, _ in children:
                        tree.insert(root, "end", iid=labels[key], text=f"{name}  ·  {count}")
                self.collection_tree_state = tree_state
            if tree.exists(group) and tree.selection() != (group,):
                tree.selection_set(group)
            filters = self.filters.copy()
            if not current and scope and not filters.get("product"):
                filters["product"] = scope
            self.rows = {str(row[0]): row for row in self.library.prompts(current, self.query.get(), **filters)}
            self.refreshing = True
            visible = {}
            for key, (_, _, prompt, version) in self.rows.items():
                preview = " ".join((prompt.tags or prompt.content).split(maxsplit=42))[:42]
                visible[key] = (f"{prompt.title} · {preview}" if preview else prompt.title, ())
            update_tree_rows(self.tree, visible)
            selection = self.selected.intersection(self.rows)
            if set(self.tree.selection()) != selection:
                self.tree.selection_set(tuple(selection))
            self.update_summary()
            self.after_idle(lambda: setattr(self, "refreshing", False))
        self.report(read)

    def select_collection(self, event=None):
        selection = self.collection_cards.selection()
        if selection and selection[0] in self.groups and selection[0] != self.group.get():
            label = selection[0]
            identifier = self.groups[label]
            self.group.set(label)
            if self.identifier is None:
                product = self.collection_data[identifier][2] if identifier else ""
                if not self.has_draft() or product:
                    self.fields["product"].set(product)
            elif identifier != self.edited_collection:
                self.status.set("O prompt em edição permanece na sua coleção original.")
            self.refresh()

    def filter_product(self, event=None):
        group = self.groups.get(self.group.get())
        if group and self.collection_data[group][2] not in ("", self.fields["product"].get()):
            if self.identifier is not None:
                self.fields["product"].set(self.loaded_prompt.product)
                self.status.set("Use Mover ou copiar para alterar o produto de um prompt salvo.")
                return
            self.group.set("Todas as coleções")
        self.refresh()

    def update_summary(self):
        self.summary.show(len(self.rows), max(0, len(self.groups) - 1), len(self.selected))

    def edit_filters(self):
        panel = self.inline.open("Filtros da Biblioteca")
        form = ttk.Frame(panel, style="Panel.TFrame")
        form.pack(anchor="w")
        options = {"mode": ("Modo", ("", "ai", "json")), "product": ("Produto", ()),
                   "tag": ("Tag", ()), "created": ("Criado desde", ()),
                   "updated": ("Atualizado desde", ()),
                   "order": ("Ordem", ("title", "created", "updated", "last_run", "runs"))}
        entries = {}
        for index, (key, (caption, choices)) in enumerate(options.items()):
            row, column = divmod(index, 2)
            ttk.Label(form, text=caption, style="Panel.TLabel").grid(row=row, column=column * 2, sticky="w", padx=6, pady=2)
            field = ttk.Combobox(form, state="readonly", values=choices, width=13) if choices else ttk.Entry(form, width=14)
            value = self.filters.get(key, "title" if key == "order" else "")
            if choices:
                field.set(value)
            else:
                field.insert(0, value)
            field.grid(row=row, column=column * 2 + 1, sticky="w", padx=(6, 14), pady=2)
            entries[key] = field
        favorite = tk.BooleanVar(master=panel, value=self.filters.get("favorite", False))
        notes = ttk.Frame(panel, style="Panel.TFrame")
        notes.pack(anchor="w", pady=(5, 6))
        ttk.Checkbutton(notes, text="Somente favoritos", variable=favorite).pack(side="left")
        ttk.Label(notes, text="Use AAAA-MM-DD nos filtros de data.", style="PanelMuted.TLabel").pack(side="left", padx=(12, 0))
        def apply(clear=False):
            self.filters = {} if clear else {**{key: field.get().strip() for key, field in entries.items()},
                                             "favorite": favorite.get()}
            self.inline.close()
            self.refresh()
        actions = ttk.Frame(panel, style="Panel.TFrame")
        actions.pack(side="bottom", anchor="w", before=form)
        ttk.Button(actions, text="Aplicar filtros", command=apply, style="Primary.TButton").pack(side="left", padx=(0, 6))
        ttk.Button(actions, text="Limpar filtros", command=lambda: apply(True)).pack(side="left")
        entries["mode"].focus_set()

    def current_rows(self):
        visible = list(self.tree.selection())
        hidden = self.selected.difference(self.rows)
        rows = [self.rows[key] for key in visible]
        if hidden:
            rows.extend(row for row in self.library.prompts() if str(row[0]) in hidden)
        return rows

    def load(self, event=None):
        if self.refreshing:
            return
        self.selected.difference_update(self.rows)
        self.selected.update(self.tree.selection())
        self.update_summary()
        self.status.set(f"{len(self.selected)} selecionado(s)")
        rows = self.current_rows()
        if len(rows) == 1 and rows[0][0] != self.identifier:
            def keep_selection():
                self.selected = {str(self.identifier)} if self.identifier is not None else set()
                self.refresh()

            def load_prompt():
                self.identifier, self.edited_collection, prompt, _ = rows[0]
                self.fill(prompt)
                self.save_button.configure(text="Salvar alterações")

            self.confirm_discard(load_prompt, keep=keep_selection)

    def fill(self, prompt):
        self.loaded_prompt = prompt
        self.editor.set_value(prompt.content, prompt.title)
        self.editor.set_ai_mode(prompt.mode == "ai")
        self.fields["product"].set(prompt.product)
        self.fields["tags"].delete(0, "end")
        self.fields["tags"].insert(0, prompt.tags)

    def has_draft(self):
        return (self.editor.title_var.get(), self.editor.value(), self.fields["tags"].get()) != (
            self.loaded_prompt.title, self.loaded_prompt.content, self.loaded_prompt.tags)

    def confirm_discard(self, proceed, *, keep=None):
        if not self.has_draft():
            proceed()
            return

        def back():
            self.inline.close()
            if keep is not None:
                keep()

        def discard():
            self.inline.close()
            proceed()

        panel = self.inline.open("Alterações no prompt", on_back=back)
        ttk.Label(panel, text="Descartar as alterações ainda não salvas?", style="Panel.TLabel").pack(
            anchor="w", pady=(0, 12))
        ttk.Button(panel, text="Descartar alterações", command=discard, style="ActionError.TButton").pack(anchor="w")

    def new_draft(self):
        self.confirm_discard(self.new)

    def new(self):
        product = self.fields["product"].get()
        self.selected.clear()
        self.tree.selection_remove(self.tree.selection())
        self.identifier = None
        self.edited_collection = None
        self.fill(Prompt("", "", product=product))
        self.save_button.configure(text="Salvar prompt")
        self.update_summary()

    def save(self, copy=False):
        if not self.library:
            return
        prompt = replace(self.loaded_prompt, title=self.editor.title_var.get().strip(), content=self.editor.value(),
                         product=self.fields["product"].get(), tags=self.fields["tags"].get())
        collection = self.edited_collection if self.identifier is not None else self.groups.get(self.group.get())
        if self.identifier is None and (not collection or not self.collection_data[collection][2]):
            self.status.set("Selecione uma coleção vinculada a um produto.")
            return
        if prompt.product not in PRODUCT_OPTIONS:
            self.status.set("Selecione um produto válido.")
            return
        identifier = self.report(lambda: self.library.save(prompt, collection, None if copy else self.identifier))
        if identifier:
            if copy:
                self.identifier, self.edited_collection = identifier, collection
                self.loaded_prompt = prompt
                self.selected = {str(identifier)}
                self.save_button.configure(text="Salvar alterações")
                self.refresh()
                self.status.set("Prompt duplicado.")
                return
            self.new()
            self.refresh()
            self.status.set("Prompt salvo. Você já pode cadastrar outro.")
            self.notify("Prompt salvo.")
            self.editor.title_entry.focus_set()

    def update_collection_menu(self):
        menu = self.collections_menu
        menu.delete(0, "end")
        menu.add_command(label="Criar coleção", command=self.edit_collection)
        group = self.groups.get(self.group.get())
        if group:
            menu.add_separator()
            menu.add_command(label="Editar coleção", command=lambda: self.edit_collection(group))
            menu.add_command(label="Duplicar coleção", command=lambda: self.duplicate_collection(group))
            menu.add_command(label="Enviar coleção à fila", command=lambda: self.enqueue(self.library.prompts(group)))
            menu.add_command(label="Histórico da coleção", command=lambda: self.history(group, collection=True))
            menu.add_command(label="Exportar coleção", command=lambda: self.export(self.library.prompts(group)))
            menu.add_command(label="Excluir coleção…", command=lambda: self.confirm_delete_collection(group))

    def edit_collection(self, group=None):
        existing = self.collection_data.get(group, ("", "", ""))
        panel = self.inline.open("Editar coleção" if group else "Nova coleção")
        ttk.Label(panel, text="Produto", style="Panel.TLabel").pack(anchor="w")
        product = ttk.Combobox(panel, values=PRODUCT_OPTIONS, state="readonly", width=30)
        product.set(existing[2] or self.fields["product"].get())
        product.pack(anchor="w", pady=(3, 12))
        ttk.Label(panel, text="Nome da coleção", style="Panel.TLabel").pack(anchor="w")
        name = ttk.Entry(panel, width=40)
        name.insert(0, existing[0])
        name.pack(anchor="w", pady=(3, 8))

        def save():
            try:
                identifier = self.library.collection(name.get(), existing[1], group, product=product.get())
            except (ValueError, sqlite3.Error) as problem:
                self.status.set(str(problem) if isinstance(problem, ValueError) else "Não foi possível salvar a coleção.")
                return
            self.groups[self.group.get()] = identifier
            if self.identifier is None:
                self.fields["product"].set(product.get())
            self.inline.close()
            self.refresh()
            self.status.set("Coleção salva.")

        ttk.Button(panel, text="Salvar coleção", command=save, style="Primary.TButton").pack(anchor="w", pady=(8, 0))
        name.bind("<Return>", lambda event: save())
        name.focus_set()

    def duplicate_collection(self, group):
        if self.report(lambda: self.library.duplicate_collection(group)):
            self.refresh()
            self.status.set("Coleção duplicada.")

    def confirm_delete_collection(self, group):
        name = self.collection_data[group][0]

        def remove():
            self.library.delete_collection(group)
            if self.edited_collection == group:
                self.edited_collection = None
            self.status.set("Coleção excluída. Os prompts foram mantidos.")

        self.confirm_delete("Excluir coleção", f'Excluir a coleção “{name}”? Os prompts serão mantidos.', remove)

    def confirm_delete(self, title, message, operation):
        panel = self.inline.open(title)
        ttk.Label(panel, text=message, style="Panel.TLabel", wraplength=470).pack(anchor="w", pady=(0, 12))

        def confirm():
            def remove():
                operation()
                return True

            if self.report(remove):
                self.inline.close()
                self.refresh()

        ttk.Button(panel, text="Confirmar exclusão", command=confirm, style="ActionError.TButton").pack(anchor="w")

    def transfer(self):
        rows = self.current_rows()
        if not rows:
            return
        panel = self.inline.open("Mover ou copiar prompts")
        targets = {"Sem coleção": None, **{label: identifier for label, identifier in self.groups.items() if identifier}}
        ttk.Label(panel, text="Coleção de destino", style="Panel.TLabel").pack(anchor="w")
        field = ttk.Combobox(panel, state="readonly", values=tuple(targets), width=37)
        field.current(0)
        field.pack(anchor="w", pady=(3, 10))
        actions = ttk.Frame(panel, style="Panel.TFrame")
        actions.pack(anchor="w")

        def apply(copy):
            target = targets[field.get()]
            product = self.collection_data.get(target, ("", "", ""))[2]

            def operation():
                if copy:
                    for _, _, prompt, _ in rows:
                        self.library.save(replace(prompt, product=product) if product else prompt, target)
                else:
                    self.library.move((row[0] for row in rows), target)
                return True
            if self.report(operation):
                if not copy and any(row[0] == self.identifier for row in rows):
                    self.edited_collection = target
                    if product:
                        self.loaded_prompt = replace(self.loaded_prompt, product=product)
                        self.fields["product"].set(product)
                self.inline.close()
                self.refresh()

        for label, copy in (("Mover", False), ("Copiar", True)):
            ttk.Button(actions, text=label, command=lambda copy=copy: apply(copy)).pack(side="left", padx=(0, 6))
        field.focus_set()

    def delete(self):
        keys = tuple(map(int, self.tree.selection()))
        if keys:
            def remove():
                self.library.delete(keys)
                self.new()

            self.confirm_delete("Excluir prompts", f"Excluir {len(keys)} prompt(s)?", remove)

    def export(self, rows=None):
        if rows is None:
            rows = self.current_rows() or list(self.rows.values())
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".json", confirmoverwrite=True,
                                            initialfile=f"biblioteca-{uuid4().hex[:8]}.json",
                                            filetypes=[("JSON", "*.json"), ("Markdown", "*.md"), ("Texto", "*.txt")])
        if path:
            target = Path(path)
            self.report(lambda: write_text_atomically(target, export_library(rows, target.suffix.lower())))

    def copy_example(self):
        model = self.report(lambda: (RESOURCE_ROOT / "examples/prompt-import.json").read_text(encoding="utf-8"))
        if model is None:
            return
        self.clipboard_clear()
        self.clipboard_append(model)
        self.status.set("Modelo JSON copiado.")

    def import_file(self, *, json_only=False):
        if not self.library:
            return
        group = self.groups.get(self.group.get())
        name, _, product = self.collection_data.get(group, ("Sem coleção", "", ""))
        if json_only and not product:
            self.status.set("Selecione a coleção de destino antes de importar.")
            return
        types = [("Arquivo JSON", "*.json")] if json_only else [("Prompts", "*.txt *.md *.json")]
        filename = filedialog.askopenfilename(parent=self, filetypes=types)
        if not filename:
            return
        path = Path(filename)
        parsed = self.report(lambda: import_records(path.read_text(encoding="utf-8-sig"), path.suffix.lower()))
        if parsed is None:
            return
        records, simple = parsed
        if simple and not product:
            self.status.set("Selecione a coleção de destino antes de importar.")
            return
        if not records:
            self.status.set("O arquivo não contém prompts.")
            return
        existing = {content_key(row[2].content) for row in self.library.prompts(group) if row[1] == group}
        seen = set(existing)
        body = self.inline.open("Prévia da importação")
        ttk.Label(body, text=f"{path.name} → {product or 'Sem produto'} / {name}", style="Panel.TLabel").pack(anchor="w")
        heading = ttk.Label(body, style="PanelMuted.TLabel")
        heading.pack(anchor="w", pady=(0, 5))
        panes = ttk.Panedwindow(body, orient="horizontal")
        panes.pack(fill="both", expand=True)
        index_panel = ttk.Frame(panes)
        detail_panel = ttk.Frame(panes, padding=(8, 0))
        panes.add(index_panel, weight=1)
        panes.add(detail_panel, weight=2)
        listbox = tk.Listbox(index_panel, selectmode="extended", exportselection=False, width=28, height=4)
        scroll = ttk.Scrollbar(index_panel, orient="vertical", command=listbox.yview)
        scroll.pack(side="right", fill="y")
        listbox.configure(yscrollcommand=scroll.set)
        listbox.pack(side="left", fill="both", expand=True)
        tags = ttk.Label(detail_panel, wraplength=350)
        tags.pack(fill="x")
        editor = PromptEditor(detail_panel, title=False, expandable=False, readonly=True, rows=3)
        editor.pack(fill="both", expand=True)
        if self.editor.palette:
            editor.apply_palette(self.editor.palette)
            palette = self.editor.palette
            listbox.configure(background=palette["field"], foreground=palette["text"],
                              selectbackground=palette["selected"], selectforeground=palette["text"])
        duplicates = 0
        valid = []
        for index, (position, prompt, error) in enumerate(records):
            if prompt is None:
                listbox.insert("end", f"{position}. Inválido · {error}")
                continue
            key = content_key(prompt.content)
            duplicate = key in seen
            duplicates += duplicate
            seen.add(key)
            valid.append(index)
            listbox.insert("end", f"{position}. {prompt.title}" + (" · duplicado" if duplicate else ""))
        invalid = len(records) - len(valid)
        heading.configure(text=f"{len(records)} registros · {len(valid)} válidos · {invalid} inválidos · {duplicates} duplicidades")
        controls = ttk.Frame(body)
        controls.pack(side="bottom", fill="x", pady=(8, 0), before=panes)
        duplicate = ttk.Combobox(controls, values=("Ignorar duplicados", "Importar como novos") +
                                 (() if simple else ("Atualizar e versionar",)),
                                 state="readonly", width=19)
        duplicate.current(0)
        duplicate.pack(side="left")
        def select_valid():
            listbox.selection_clear(0, "end")
            for index in valid:
                listbox.selection_set(index)
        ttk.Button(controls, text="Selecionar válidos", command=select_valid).pack(side="left", padx=6)
        def load(event=None):
            position, prompt, error = records[listbox.index("active")]
            tags.configure(text=f"{position}. {prompt.title} · Tags: {prompt.tags or '—'}" if prompt else f"{position}. {error}")
            editor.set_value(prompt.content if prompt else "")
            editor.set_ai_mode(bool(prompt and prompt.mode == "ai"))
        listbox.bind("<<ListboxSelect>>", load)
        select_valid()
        load()
        def confirm():
            prompts = [records[index][1] for index in listbox.curselection() if records[index][1] is not None]
            if not prompts:
                self.status.set("Selecione pelo menos um registro válido.")
                return
            try:
                added, ignored = self.library.import_prompts(
                    prompts, group, allow_duplicates=duplicate.current() == 1, update=duplicate.current() == 2)
            except (ValueError, sqlite3.Error) as error:
                self.status.set(str(error) if isinstance(error, ValueError) else "A importação foi revertida.")
                return
            self.inline.close()
            self.refresh()
            self.status.set(f"{added} importados · {ignored} duplicados ignorados · {invalid} inválidos")
            self.notify(f"{added} prompt(s) importado(s).")
        ttk.Button(controls, text="Importar selecionados", command=confirm, style="Primary.TButton").pack(side="right", padx=6)
        listbox.focus_set()

    def versions(self):
        if not self.identifier:
            return
        versions = self.report(lambda: self.library.versions(self.identifier))
        if not versions:
            return
        panel = self.inline.open("Versões do prompt")
        actions = ttk.Frame(panel, style="Panel.TFrame")
        actions.pack(side="bottom", fill="x", pady=(8, 0))
        listing = ttk.Treeview(panel, show="tree", selectmode="browse", height=6)
        scroll = ttk.Scrollbar(panel, command=listing.yview)
        scroll.pack(side="right", fill="y")
        listing.configure(yscrollcommand=scroll.set)
        listing.pack(fill="both", expand=True)
        for index, (number, _, stamp) in enumerate(versions):
            listing.insert("", "end", iid=str(index), text=f"v{number} · {stamp}")

        def load():
            if selected := listing.selection():
                prompt = versions[int(selected[0])][1]
                self.inline.close()
                self.fill(prompt)

        ttk.Button(actions, text="Carregar versão", command=load, style="Primary.TButton").pack(side="right")
        listing.selection_set("0")
        listing.focus("0")
        listing.focus_set()
        listing.bind("<Return>", lambda event: load())

    def run(self):
        rows = self.current_rows()
        if len(rows) == 1:
            self.open_test(rows[0])

    def send(self):
        rows = self.current_rows()
        if rows:
            self.enqueue(rows)

    def show_history(self):
        if self.identifier:
            self.history(self.identifier)
