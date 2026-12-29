"""Embedded history navigation and batch controls."""

from datetime import datetime, timedelta
import csv
import io
import json
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from src.chatprobe.batch_exchange import TYPE, import_batch, imported_duplicate, parse_batch, serialize_batch
from src.chatprobe.desktop_history import HistoryDetail, HistoryView, STATUS as TEST_STATUS, known, seconds
from src.chatprobe.desktop_preferences import report_filename, write_text_atomically
from src.chatprobe.history_reports import plain_batch, safe_cell, import_reports
from src.chatprobe.storage.batches import ACTIVE, BatchHistory, FAILURES, INTERRUPTIONS, STATUS
from src.chatprobe.storage.history import HistoryStore, comparison_differences
from src.chatprobe.storage.history_metadata import display_time


PERIODS = {"Todo o histórico": None, "Hoje": 0, "Últimas 24 horas": 1,
           "Últimos 7 dias": 7, "Últimos 15 dias": 15, "Últimos 30 dias": 30}


def period_boundary(label):
    days = PERIODS.get(label)
    now = datetime.now().astimezone()
    if days is None:
        return {}
    if days == 0:
        return {"from": now.date().isoformat()}
    return {"from": (now-timedelta(days=days)).isoformat()}


def percent(value):
    return "—" if value is None else f"{100*value:.1f}%"


def local_date(value):
    return display_time(value) if value else "—"


def table(parent, columns):
    holder = ttk.Frame(parent)
    holder.pack(fill="both", expand=True)
    keys = [key for key, _, _ in columns]
    widget = ttk.Treeview(holder, columns=keys, show="headings", selectmode="extended", height=9)
    vertical = ttk.Scrollbar(holder, orient="vertical", command=widget.yview)
    horizontal = ttk.Scrollbar(holder, orient="horizontal", command=widget.xview)
    widget.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
    holder.columnconfigure(0, weight=1)
    holder.rowconfigure(0, weight=1)
    widget.grid(row=0, column=0, sticky="nsew")
    vertical.grid(row=0, column=1, sticky="ns")
    horizontal.grid(row=1, column=0, sticky="ew")
    for key, caption, width in columns:
        widget.heading(key, text=caption)
        widget.column(key, width=width, minwidth=min(width, 65), stretch=key in {"title", "reason"})
    return widget


def replace_rows(widget, rows):
    previous = widget.selection()
    widget.delete(*widget.get_children())
    for key, values in rows:
        widget.insert("", "end", iid=str(key), values=values)
    widget.selection_set([key for key in previous if widget.exists(key)])


def choose_options(parent, fields, current, callback, title):
    popup = tk.Toplevel(parent)
    popup.title(title)
    popup.transient(parent.winfo_toplevel())
    popup.grab_set()
    values = {}
    for index, (key, caption, choices) in enumerate(fields):
        ttk.Label(popup, text=caption).grid(row=index, column=0, sticky="w", padx=10, pady=3)
        field = ttk.Combobox(popup, width=32, values=choices, state="readonly") if choices else ttk.Entry(popup, width=34)
        field.grid(row=index, column=1, sticky="ew", padx=10, pady=3)
        if choices:
            field.set(current.get(key, ""))
        else:
            field.insert(0, current.get(key, ""))
        values[key] = field

    def apply():
        callback({key: field.get().strip() for key, field in values.items() if field.get().strip()})
        popup.destroy()
    ttk.Button(popup, text="Aplicar", command=apply, style="Primary.TButton").grid(
        row=len(fields), column=1, sticky="e", padx=10, pady=8)
    popup.bind("<Return>", lambda _: apply())
    popup.bind("<Escape>", lambda _: popup.destroy())


FILTERS = (("from", "De (AAAA-MM-DD HH:MM)", None), ("to", "Até (AAAA-MM-DD HH:MM)", None),
           ("product", "Produto", None), ("provider", "Provedor", None), ("model", "Modelo", None),
           ("version", "Versão", None), ("environment", "URL do ambiente", None),
           ("execution_type", "Tipo de execução", ("", "queue", "batch", "single")),
           ("reason", "Motivo registrado", None))


class HistoryWorkspace(ttk.Frame):
    def __init__(self, parent, store, rerun, enqueue, *, running):
        super().__init__(parent)
        self.batches = BatchHistory(store) if store else None
        self.store = store
        self.palette = None
        self.tabs = ttk.Notebook(self, style="History.TNotebook")
        self.tabs.pack(fill="both", expand=True)
        self.status = tk.StringVar()
        ttk.Label(self, textvariable=self.status, style="Subtitle.TLabel").pack(fill="x", pady=(5, 0))
        self.overview = ttk.Frame(self.tabs, padding=10)
        self.batch_page = ttk.Frame(self.tabs, padding=8)
        self.history = HistoryView(self.tabs, HistoryStore(store) if store else None, rerun, enqueue, running=running)
        self.operations = OperationalView(self.tabs, self)
        for pane, label in ((self.overview, "Visão geral"), (self.batch_page, "Lotes de testes"),
                            (self.history, "Testes individuais"), (self.operations, "Desempenho operacional")):
            self.tabs.add(pane, text=label)
        self.summary = tk.StringVar()
        links = ttk.Frame(self.overview)
        links.pack(fill="x", pady=(0, 8))
        for caption, command in (("Consultar lotes", lambda: self.tabs.select(self.batch_page)),
                                 ("Consultar conversas", lambda: self.tabs.select(self.history)),
                                 ("Importar histórico", self.import_file)):
            ttk.Button(links, text=caption, command=command).pack(side="left", padx=(0, 5))
        ttk.Label(self.overview, textvariable=self.summary, style="Section.TLabel",
                  wraplength=850, justify="left").pack(anchor="w", pady=(0, 12))
        self.recent = table(self.overview, (("kind", "Origem", 75), ("title", "Execução recente", 310),
                                           ("date", "Data", 165), ("status", "Status", 145)))
        self.recent.bind("<Double-1>", self.open_recent)
        self.browser = BatchList(self.batch_page, self, enqueue)
        self.browser.pack(fill="both", expand=True)
        self.tabs.bind("<<NotebookTabChanged>>", lambda _: self.refresh())

    def refresh(self):
        if not self.batches:
            self.status.set("O banco local do ChatProbe está indisponível.")
            return
        selected = self.tabs.select()
        if selected == str(self.history):
            self.history.refresh()
        elif selected == str(self.batch_page):
            self.browser.refresh()
        elif selected == str(self.operations):
            self.operations.refresh()
        elif selected == str(self.overview):
            self.submit(self.overview_data, self.render_overview)

    def submit(self, work, callback, *, valid=lambda: True):
        self.history.submit(work, callback, valid=valid, on_error=self.status.set)

    def overview_data(self):
        stats = self.batches.overview()
        batches, _, _ = self.batches.page(size=5)
        history = self.history.history.page(page_size=5).rows
        return stats, batches, history, self.batches.failure_reasons()

    def render_overview(self, result):
        data, groups, tests, causes = result
        self.summary.set(
            f"Lotes: {data['batches']}   ·   Testes: {data['tests']}   ·   Tentativas: {data['attempts']}\n"
            f"Concluídos: {data['completed']}   ·   Falhas: {data['failed']}   ·   Interrompidos: {data['interrupted']}\n"
            f"Taxa de conclusão: {percent(data['completed']/data['tests'] if data['tests'] else None)}"
            f"   ·   Tokens medidos: {known(data['tokens'])}   ·   Duração média: {seconds(data['mean_duration'])}\n"
            f"Execução mais recente: {local_date(data['latest'])}\n"
            "Falhas frequentes: " + (", ".join(f"{failure_label(reason)} ({count})" for reason, count in causes[:3])
                                     if causes else "nenhuma falha registrada"))
        replace_rows(self.recent, [
            ("batch:"+row["id"], ("Lote", row["title"], local_date(row["created_at"]), STATUS[row["status"]]))
            for row in groups] + [
            ("test:"+row["id"], ("Teste", row["title"] or row["id"][:12], local_date(row["started_at"]),
                               TEST_STATUS.get(row["status"], row["status"]))) for row in tests])

    def open_recent(self, event):
        selected = self.recent.identify_row(event.y)
        kind, _, identifier = selected.partition(":")
        if kind == "batch":
            self.tabs.select(self.batch_page)
            self.browser.open(identifier)
        elif kind == "test":
            self.tabs.select(self.history)
            self.history.query.delete(0, "end")
            self.history.query.insert(0, identifier)
            self.history.filters.clear()
            self.history.refresh(reset=True)

    def apply_palette(self, palette):
        self.palette = palette
        self.history.apply_palette(palette)
        self.browser.apply_palette(palette)
        self.operations.apply_palette(palette)

    def copy(self, content, message):
        if content:
            self.clipboard_clear()
            self.clipboard_append(content)
            self.status.set(message)

    def save(self, format, work, *, title=""):
        stem = "".join(char if (char.isalnum() or char in " -_") else "_" for char in title)
        stem = "_".join(stem.split())[:90] or "Histórico"
        suggestion = report_filename() if format == "json" else f"ChatProbe_{stem}_{datetime.now():%Y-%m-%d}.{format}"
        target = filedialog.asksaveasfilename(parent=self, title="Exportar histórico", initialfile=suggestion,
                                             defaultextension=f".{format}", confirmoverwrite=True,
                                             filetypes=[(format.upper(), f"*.{format}")])
        if not target:
            return
        path = Path(target)
        replace = path.exists()

        def operation():
            content = work()
            if replace:
                write_text_atomically(path, content)
            else:
                with path.open("x", encoding="utf-8", newline="") as stream:
                    stream.write(content)
        self.submit(operation, lambda _: self.status.set(f"Arquivo salvo em {path}."))

    def import_file(self):
        if not self.batches:
            return
        path = filedialog.askopenfilename(parent=self, title="Importar histórico",
                                          filetypes=[("Histórico ChatProbe", "*.json")])
        if not path:
            return

        def prepare():
            source = Path(path)
            size = source.stat().st_size
            try:
                with source.open(encoding="utf-8-sig") as stream:
                    payload = json.load(stream)
            except (UnicodeError, json.JSONDecodeError):
                raise ValueError("O arquivo precisa conter JSON válido em UTF-8.") from None
            if isinstance(payload, dict) and ("schema_version" in payload or payload.get("export_type") == TYPE):
                preview = parse_batch(payload)
                return preview, size, imported_duplicate(self.store, preview)
            return None, size, payload

        def confirm(result):
            preview, size, duplicate = result
            if preview is None:
                if messagebox.askyesno("Importar histórico", "Importar os testes deste relatório anterior?", parent=self):
                    self.submit(lambda: import_reports(self.store, duplicate), legacy_done)
                return
            batch = preview.batch
            summary = (f"{batch['title']}\n{local_date(batch['created_at'])}\n"
                       f"{len(preview.records)} testes · {preview.conversations} conversas · {preview.attempts} tentativas\n"
                       f"Versão {batch['version'] or 'desconhecida'} · {size:,} bytes")
            if duplicate:
                answer = messagebox.askyesnocancel("Lote já registrado", summary +
                    "\n\nSim importa uma nova cópia. Não ignora a duplicata.", parent=self)
                if answer is not True:
                    self.status.set("Lote duplicado ignorado." if answer is False else "Importação cancelada.")
                    return
            elif not messagebox.askyesno("Importar histórico", summary + "\n\nConfirmar importação?", parent=self):
                return
            self.submit(lambda: import_batch(self.store, preview, copy=duplicate), imported)

        def legacy_done(result):
            self.status.set(f"{result.imported} testes importados · {result.duplicates} duplicados · {result.invalid} inválidos.")
            self.refresh()

        def imported(identifier):
            if identifier:
                self.status.set("Histórico importado.")
                self.tabs.select(self.batch_page)
                self.browser.open(identifier)
            else:
                self.status.set("Lote duplicado ignorado.")
        self.submit(prepare, confirm)


def failure_label(reason):
    return {"chat_launcher_unavailable": "Balão do chat indisponível", "rate_limit": "Limite da API",
            "local_quota": "Cota local", "unexpected_interruption": "Interrupção inesperada",
            "credentials": "Credencial indisponível", "timeout": "Tempo limite",
            "model": "Modelo indisponível"}.get(reason, reason or "Sem motivo registrado")



class BatchList(ttk.Frame):
    def __init__(self, parent, workspace, enqueue):
        super().__init__(parent)
        self.workspace = workspace
        self.store = workspace.batches
        self.enqueue = enqueue
        self.page = self.generation = self.detail_generation = 0
        self.filters = {}
        self.detail = None
        self.list_frame = ttk.Frame(self)
        self.list_frame.pack(fill="both", expand=True)
        tools = ttk.Frame(self.list_frame)
        tools.pack(fill="x", pady=(0, 6))
        self.query = ttk.Entry(tools)
        self.query.pack(side="left", fill="x", expand=True)
        self.query.bind("<Return>", lambda _: self.refresh(reset=True))
        ttk.Button(tools, text="Buscar lote", command=lambda: self.refresh(reset=True)).pack(side="left", padx=4)
        self.period = ttk.Combobox(tools, state="readonly", values=tuple(PERIODS), width=19)
        self.period.set("Todo o histórico")
        self.period.pack(side="left", padx=4)
        self.period.bind("<<ComboboxSelected>>", lambda _: self.refresh(reset=True))
        ttk.Button(tools, text="Filtros", command=self.configure_filters).pack(side="left")
        ttk.Button(tools, text="Importar histórico", command=workspace.import_file).pack(side="left", padx=(4, 0))
        body = ttk.Frame(self.list_frame)
        body.pack(fill="both", expand=True)
        self.list = table(body, (("title", "Lote", 195), ("date", "Data", 155), ("status", "Status", 130),
                                 ("product", "Produto", 115), ("total", "Testes", 60), ("finished", "Concluídos", 75),
                                 ("failed", "Falhas", 60), ("rate", "Conclusão", 75),
                                 ("duration", "Duração", 90), ("tokens", "Tokens medidos", 105)))
        self.list.bind("<Double-1>", lambda _: self.selected())
        footer = ttk.Frame(self.list_frame)
        footer.pack(fill="x", pady=(6, 0))
        ttk.Button(footer, text="Abrir lote", command=self.selected, style="Primary.TButton").pack(side="left")
        ttk.Button(footer, text="Comparar 2 lotes", command=self.compare).pack(side="left", padx=4)
        ttk.Button(footer, text="Anterior", command=lambda: self.step(-1)).pack(side="right")
        ttk.Button(footer, text="Próxima", command=lambda: self.step(1)).pack(side="right", padx=4)
        self.page_label = ttk.Label(footer)
        self.page_label.pack(side="right", padx=5)

    def configure_filters(self):
        options = FILTERS + (("status", "Status", ("", *STATUS.values())),
                             ("sort", "Ordenar por", ("Data", "Duração", "Tokens", "Testes", "Conclusão")))
        choose_options(self, options, self.filters, self.set_filters, "Filtros de lote")

    def set_filters(self, filters):
        self.filters = filters
        self.refresh(reset=True)

    def step(self, offset):
        self.page = max(0, self.page+offset)
        self.refresh()

    def refresh(self, *, reset=False):
        if self.detail:
            return
        if reset:
            self.page = 0
        self.generation += 1
        generation = self.generation
        search, options, page = self.query.get(), {**period_boundary(self.period.get()), **self.filters}, self.page
        if options.get("status"):
            options["status"] = next(key for key, value in STATUS.items() if value == options["status"])
        self.workspace.submit(lambda: self.store.page(search, options, page=page), self.render,
                              valid=lambda: generation == self.generation)

    def render(self, result):
        rows, self.page, total = result
        replace_rows(self.list, [(row["id"], (row["title"], local_date(row["created_at"]), STATUS[row["status"]] +
                      (" · importado" if row["imported_at"] else ""), row["products"] or "—", row["planned"],
                      row["completed"], row["failed"], percent(row["rate"]), seconds(row["duration"]),
                      known(row["tokens"]))) for row in rows])
        self.page_label.configure(text=f"{self.page+1} de {max(1, (total+29)//30)} · {total} lotes")

    def selected(self):
        selection = self.list.selection()
        if selection:
            self.open(selection[0])

    def open(self, identifier):
        self.detail_generation += 1
        generation = self.detail_generation
        self.workspace.submit(lambda: self.store.batch(identifier), self.show,
                              valid=lambda: generation == self.detail_generation)

    def show(self, data):
        self.list_frame.pack_forget()
        if self.detail:
            self.detail.destroy()
        self.detail = BatchDetail(self, self.workspace, self.enqueue, data, back=self.back)
        self.detail.pack(fill="both", expand=True)
        if self.workspace.palette:
            self.detail.apply_palette(self.workspace.palette)

    def back(self):
        self.detail_generation += 1
        if self.detail:
            self.detail.destroy()
            self.detail = None
        self.list_frame.pack(fill="both", expand=True)
        self.refresh()

    def compare(self):
        selection = self.list.selection()
        if len(selection) != 2:
            self.workspace.status.set("Selecione exatamente dois lotes para comparar.")
            return
        self.workspace.submit(lambda: [self.store.batch(key) for key in selection], self.show_comparison)

    def show_comparison(self, batches):
        popup = tk.Toplevel(self)
        popup.title("Comparação de lotes")
        popup.geometry("1040x660")
        popup.bind("<Escape>", lambda _: popup.destroy())
        top = ttk.Frame(popup, padding=8)
        top.pack(fill="x")
        for data in batches:
            ttk.Label(top, wraplength=490, justify="left", text=(
                f"{data['title']} · {known(data['version'])}\n{data['planned']} testes · {percent(data['rate'])} concluídos"
                f" · {data['failed']} falhas · {data['attempts']} tentativas · {data['retries']} reexecuções\n"
                f"Média: {seconds(data['mean_duration'])} · tokens: {known(data['tokens'])}"
                f" · API: {data['api_errors']} · navegador: {data['browser_errors']}")).pack(side="left", fill="x", expand=True)
        comparison = ttk.Label(popup, padding=5)
        comparison.pack(fill="x")
        panes = ttk.Panedwindow(popup, orient="horizontal")
        panes.pack(fill="both", expand=True, padx=8, pady=8)
        viewers = [BatchDetail(panes, self.workspace, self.enqueue, batch, back=None) for batch in batches]
        for viewer in viewers:
            panes.add(viewer, weight=1)
            if self.workspace.palette:
                viewer.apply_palette(self.workspace.palette)

        def selected():
            records = [viewer.current_record for viewer in viewers]
            if all(records):
                delta, _ = comparison_differences(*records)
                comparison.configure(text="Condições diferentes: " + (", ".join(delta) or "nenhuma diferença conhecida"))
        for viewer in viewers:
            viewer.on_detail = selected

    def apply_palette(self, palette):
        if self.detail:
            self.detail.apply_palette(palette)


QUICK = {"Todos": lambda row: True, "Concluídos": lambda row: row["status"] == "completed",
         "Falhas": lambda row: row["status"] in FAILURES, "Interrompidos": lambda row: row["status"] in INTERRUPTIONS,
         "Pendentes": lambda row: row["status"] == "pending", "Com reexecuções": lambda row: row["attempts"] > 1,
         "Com erros de API": lambda row: row["api_error"], "Com falhas de navegador": lambda row: row["browser_error"]}


class BatchDetail(ttk.Frame):
    def __init__(self, parent, workspace, enqueue, data, *, back=None):
        super().__init__(parent, padding=8)
        self.workspace = workspace
        self.service = workspace.batches
        self.enqueue = enqueue
        self.data = data
        self.back = back
        self.on_detail = lambda: None
        self.current_record = None
        self.generation = 0
        header = ttk.Frame(self)
        header.pack(fill="x")
        if back:
            ttk.Button(header, text="Voltar aos lotes", command=back).pack(side="left", padx=(0, 6))
            ttk.Button(header, text="Ampliar lote", command=self.expand).pack(side="right")
        ttk.Label(header, text=data["title"], style="Section.TLabel").pack(side="left")
        ttk.Label(self, text=f"{STATUS[data['status']]} · {data['planned']} testes · {data['completed']} concluídos · "
                  f"{data['failed']} falhas · {data['interrupted']} interrompidos · {data['pending']} pendentes · "
                  f"{data['attempts']} tentativas", wraplength=750).pack(anchor="w", pady=(5, 2))
        ttk.Label(self, text=f"{local_date(data['created_at'])} · Versão {known(data['version'])} · "
                  f"{seconds(data['duration'])} · {known(data['tokens'])} tokens medidos").pack(anchor="w")
        tools = ttk.Frame(self)
        tools.pack(fill="x", pady=(5, 3))
        self.filter = ttk.Combobox(tools, values=tuple(QUICK), state="readonly", width=19)
        self.filter.set("Todos")
        self.filter.pack(side="left")
        self.filter.bind("<<ComboboxSelected>>", lambda _: self.render())
        self.all_attempts = tk.BooleanVar(master=self)
        menu_button = ttk.Menubutton(tools, text="Ações do lote")
        menu_button.pack(side="left", padx=4)
        menu = tk.Menu(menu_button, tearoff=False)
        menu_button.configure(menu=menu)
        for text, scope in (("Copiar lote", "all"), ("Copiar selecionados", "selected"),
                            ("Copiar concluídos", "completed"), ("Copiar com falha", "failed")):
            menu.add_command(label=text, command=lambda scope=scope: self.transfer(scope=scope))
        menu.add_checkbutton(label="Incluir todas as tentativas no texto", variable=self.all_attempts)
        menu.add_separator()
        for format in ("txt", "json"):
            for caption, scope in (("lote", "all"), ("selecionados", "selected")):
                menu.add_command(label=f"Exportar {caption} em {format.upper()}",
                                 command=lambda fmt=format, scope=scope: self.transfer(fmt=fmt, scope=scope))
        menu.add_separator()
        for caption, scope in (("Enviar selecionados à fila", "selected"), ("Reexecutar lote", "all"),
                               ("Reexecutar testes com falha", "failed"),
                               ("Enviar interrompidos à fila", "interrupted"), ("Enviar pendentes à fila", "pending")):
            menu.add_command(label=caption, command=lambda scope=scope: self.queue(scope))
        if back and data["queue_status"] not in ACTIVE:
            menu.add_separator()
            menu.add_command(label="Excluir histórico do lote", command=self.delete)
        self.list_button = ttk.Button(tools, text="Ocultar lista", command=self.toggle_list)
        self.list_button.pack(side="right")
        nav = ttk.Frame(self)
        nav.pack(fill="x", pady=(0, 5))
        for label, target in (("≪", "first"), ("‹", "previous")):
            ttk.Button(nav, text=label, width=3, command=lambda target=target: self.navigate(target)).pack(side="left")
        self.selector = ttk.Combobox(nav, state="readonly")
        self.selector.pack(side="left", fill="x", expand=True, padx=4)
        self.selector.bind("<<ComboboxSelected>>", lambda _: self.navigate("direct"))
        for label, target in (("›", "next"), ("≫", "last")):
            ttk.Button(nav, text=label, width=3, command=lambda target=target: self.navigate(target)).pack(side="left")
        self.position = ttk.Label(nav, width=13, anchor="center")
        self.position.pack(side="left")
        self.panes = ttk.Panedwindow(self, orient="horizontal")
        self.panes.pack(fill="both", expand=True)
        self.list_holder = ttk.Frame(self.panes)
        self.list = table(self.list_holder, (("title", "Teste", 160), ("status", "Status", 100)))
        self.panes.add(self.list_holder, weight=1)
        self.detail = HistoryDetail(self.panes)
        self.detail.tabs.select(self.detail.conversation)
        self.panes.add(self.detail, weight=3)
        self.list.bind("<<TreeviewSelect>>", lambda _: self.selection())
        self.render()

    def render(self):
        self.filtered = [item for item in self.data["items"] if QUICK[self.filter.get()](item)]
        labels = [(str(row["position"]), (row["title"], TEST_STATUS.get(row["status"], STATUS.get(row["status"], row["status"]))))
                  for row in self.filtered]
        replace_rows(self.list, labels)
        self.selector.configure(values=[f"{int(pos):02} — {title} · {status}" for pos, (title, status) in labels])
        if self.filtered:
            if not self.list.selection():
                self.navigate("first")
            else:
                self.selection()
        else:
            self.generation += 1
            self.selector.set("")
            self.position.configure(text="0 de 0")
            self.detail.clear()

    def toggle_list(self):
        if str(self.list_holder) in self.panes.panes():
            self.panes.forget(self.list_holder)
            self.list_button.configure(text="Mostrar lista")
        else:
            self.panes.insert(0, self.list_holder, weight=1)
            self.list_button.configure(text="Ocultar lista")

    def navigate(self, direction):
        if not self.filtered:
            return
        index = max(0, self.selector.current())
        targets = {"first": 0, "previous": index-1, "next": index+1, "last": len(self.filtered)-1, "direct": index}
        index = max(0, min(len(self.filtered)-1, targets[direction]))
        key = str(self.filtered[index]["position"])
        self.list.selection_set(key)
        self.list.see(key)
        self.selection()

    def selection(self):
        keys = self.list.selection()
        if not keys:
            return
        key = int(keys[0])
        index = next(i for i, item in enumerate(self.filtered) if item["position"] == key)
        self.selector.current(index)
        self.position.configure(text=f"{index+1} de {len(self.filtered)}")
        self.generation += 1
        generation = self.generation

        def show(records):
            if records:
                record = records[0]
                self.current_record = record
                self.detail.show({**{"turns": [], "events": [], "api_calls": [], "interactions": None,
                                     "requests": None, "known_tokens": None, "estimated_tokens": None,
                                     "model_seconds": None}, **record, "id": record["id"] or f"posição {key}"})
                self.on_detail()
        self.workspace.submit(lambda: self.service.records(self.data, {key}), show,
                              valid=lambda: self.winfo_exists() and generation == self.generation)

    def positions(self, scope):
        if scope == "selected":
            return {int(key) for key in self.list.selection()}
        matches = {"all": QUICK["Todos"], "completed": QUICK["Concluídos"], "failed": QUICK["Falhas"],
                   "interrupted": QUICK["Interrompidos"], "pending": QUICK["Pendentes"]}
        return {item["position"] for item in self.data["items"] if matches[scope](item)}

    def transfer(self, *, scope, fmt=None):
        positions = self.positions(scope)
        if not positions:
            self.workspace.status.set("Nenhum teste corresponde à seleção.")
            return
        all_attempts = self.all_attempts.get()

        def prepare():
            records = self.service.records(self.data, positions)
            return serialize_batch(self.data, records) if fmt == "json" else plain_batch(
                self.data["title"], records, all_attempts=all_attempts)
        if fmt:
            self.workspace.save(fmt, prepare, title=self.data["title"])
        else:
            self.workspace.submit(prepare, lambda text: self.workspace.copy(text, f"Lote copiado · {len(positions)} testes."))

    def queue(self, scope):
        positions = self.positions(scope)
        records = [item for item in self.data["items"] if item["position"] in positions]
        if records:
            self.enqueue(records)
        else:
            self.workspace.status.set("Nenhum teste corresponde à seleção.")

    def delete(self):
        if messagebox.askyesno("Excluir lote", "Excluir os testes, conversas e tentativas deste lote do banco local?",
                               parent=self):
            self.workspace.submit(lambda: self.service.delete(self.data["id"]), lambda _: self.back())

    def expand(self):
        popup = tk.Toplevel(self)
        popup.title(self.data["title"])
        popup.geometry(f"{popup.winfo_screenwidth()-70}x{popup.winfo_screenheight()-105}")
        try:
            popup.state("zoomed")
        except tk.TclError:
            pass
        popup.bind("<Escape>", lambda _: popup.destroy())
        viewer = BatchDetail(popup, self.workspace, self.enqueue, self.data)
        viewer.pack(fill="both", expand=True)
        if self.workspace.palette:
            viewer.apply_palette(self.workspace.palette)
        viewer.filter.set(self.filter.get())
        viewer.render()
        valid = [key for key in self.list.selection() if viewer.list.exists(key)]
        if valid:
            viewer.list.selection_set(valid)
            viewer.selection()
        if str(self.list_holder) not in self.panes.panes():
            viewer.toggle_list()
        source = self.detail.conversation
        query = source.query.get()
        position = source.shown_widget().yview()[0]

        def restore():
            target = viewer.detail.conversation
            target.query.set(query)
            if source.selectable != target.selectable:
                target.toggle_selection()
            target.update_idletasks()
            target.shown_widget().yview_moveto(position)
            viewer.on_detail = lambda: None
        viewer.on_detail = restore

    def apply_palette(self, palette):
        self.detail.apply_palette(palette)



class OperationalView(ttk.Frame):
    def __init__(self, parent, workspace):
        super().__init__(parent, padding=8)
        self.workspace = workspace
        self.filters = {}
        self.page = self.generation = 0
        self.pages = 1
        self.rows = []
        controls = ttk.Frame(self)
        controls.pack(fill="x", pady=(0, 6))
        self.query = ttk.Entry(controls, width=24)
        self.query.pack(side="left", fill="x", expand=True)
        self.query.bind("<Return>", lambda _: self.refresh(reset=True))
        ttk.Button(controls, text="Buscar", command=lambda: self.refresh(reset=True)).pack(side="left", padx=4)
        self.samples = {f"Últimas {n} tentativas": ("attempt_limit", n) for n in (10, 25, 50, 100)}
        self.samples.update({f"Últimos {n} testes": ("test_limit", n) for n in (10, 25, 50, 100)})
        self.period = ttk.Combobox(controls, state="readonly", values=(*PERIODS, *self.samples), width=20)
        self.period.set("Todo o histórico")
        self.period.pack(side="left")
        self.period.bind("<<ComboboxSelected>>", lambda _: self.refresh(reset=True))
        ttk.Button(controls, text="Filtros", command=self.configure_filters).pack(side="left", padx=4)
        menu_button = ttk.Menubutton(controls, text="Exportar")
        menu_button.pack(side="left")
        menu = tk.Menu(menu_button, tearoff=False)
        menu_button.configure(menu=menu)
        for fmt in ("csv", "json", "txt"):
            for caption, consolidated in (("Registros", False), ("Indicadores", True)):
                menu.add_command(label=f"{caption} em {fmt.upper()}",
                                 command=lambda fmt=fmt, totals=consolidated: self.export(fmt, totals))
        self.summary = tk.StringVar()
        ttk.Label(self, textvariable=self.summary, style="Panel.TLabel", wraplength=900,
                  padding=8, justify="left").pack(fill="x")
        self.tabs = ttk.Notebook(self, style="History.TNotebook")
        self.tabs.pack(fill="both", expand=True, pady=(5, 0))
        attempt_page = ttk.Frame(self.tabs, padding=5)
        charts = ttk.Frame(self.tabs, padding=5)
        versions = ttk.Frame(self.tabs, padding=5)
        self.tabs.add(attempt_page, text="Tentativas")
        self.tabs.add(charts, text="Gráficos")
        self.tabs.add(versions, text="Comparação por versão")
        footer = ttk.Frame(attempt_page)
        footer.pack(side="bottom", fill="x")
        ttk.Button(footer, text="Anterior", command=lambda: self.step(-1)).pack(side="left")
        ttk.Button(footer, text="Próxima", command=lambda: self.step(1)).pack(side="left", padx=5)
        ttk.Button(footer, text="Abrir tentativa", command=self.open).pack(side="right")
        self.pagination = ttk.Label(footer)
        self.pagination.pack(side="left", padx=5)
        self.attempts = table(attempt_page, (("date", "Data", 155), ("title", "Teste", 150), ("batch", "Lote", 100),
                               ("number", "Tentativa", 65), ("version", "Versão", 125), ("provider", "Provedor", 90),
                               ("model", "Modelo", 100), ("status", "Status", 80), ("reason", "Motivo", 125),
                               ("duration", "Duração", 65), ("tokens", "Tokens medidos", 100), ("calls", "Chamadas", 65)))
        self.attempts.bind("<Double-1>", lambda _: self.open())
        for column in self.attempts["columns"]:
            self.attempts.heading(column, command=lambda key=column: self.sort_current(key))
        self.versions = table(versions, (("version", "Versão", 145), ("sample", "Amostra", 85),
                              ("rate", "Conclusão", 85), ("browser", "Falhas de navegador", 130),
                              ("api", "Falhas de API", 100), ("tokens", "Tokens medidos", 110),
                              ("duration", "Tempo médio", 95), ("reruns", "Reexecuções", 90)))
        self.chart_kind = ttk.Combobox(charts, state="readonly", values=(
            "Resultados das tentativas", "Motivos de falha", "Conclusão por dia", "Conclusão por semana",
            "Conclusão por mês", "Conclusão por versão", "Tokens medidos por versão",
            "Reexecuções por versão", "Tempo médio por versão", "Limites de API por versão",
            "Limites de API por provedor e modelo"), width=33)
        self.chart_kind.current(0)
        self.chart_kind.pack(anchor="w")
        self.chart_kind.bind("<<ComboboxSelected>>", lambda _: self.draw_chart())
        self.canvas = tk.Canvas(charts, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True, pady=(6, 0))
        self.canvas.bind("<Configure>", lambda _: self.draw_chart())
        self.metrics = []
        self.palette = None
        self.descending = False

    def configure_filters(self):
        options = FILTERS + (("batch", "ID do lote", None), ("browser", "Navegador", ("", "Chromium")),
                             ("status", "Status registrado", ("", *TEST_STATUS.keys())),
                             ("category", "Categoria", ("", "api", "browser", "application", "manual", "flow")))
        choose_options(self, options, self.filters, self.set_filters, "Filtros operacionais")

    def set_filters(self, filters):
        self.filters = filters
        self.refresh(reset=True)

    def options(self):
        label = self.period.get()
        sample = dict([self.samples[label]]) if label in self.samples else {}
        return {**period_boundary(label), **self.filters, **sample, "search": self.query.get().strip()}

    def refresh(self, *, reset=False):
        if reset:
            self.page = 0
        self.generation += 1
        generation = self.generation
        options, page = self.options(), self.page
        self.workspace.submit(lambda: self.workspace.batches.operational(options, page=page), self.render,
                              valid=lambda: self.generation == generation)

    def step(self, offset):
        target = self.page+offset
        if 0 <= target < self.pages:
            self.page = target
            self.refresh()

    def render(self, result):
        count, self.metrics, self.rows, totals = result
        self.pages = max(1, (count+59)//60)
        if self.page >= self.pages:
            self.page = self.pages-1
            self.refresh()
            return
        self.pagination.configure(text=f"{self.page+1} de {self.pages} · {count} tentativas")
        self.summary.set(self.report_summary(count, self.metrics, totals))
        self.render_attempts()
        replace_rows(self.versions, [(i, (version, sum(row["count"] for row in rows),
                      percent(self.ratio(rows, "completed")), self.errors(rows, "browser"), self.errors(rows, "api"),
                      known(self.sum_known(rows, "tokens")), seconds(self.average(rows)),
                      sum(row["retries"] or 0 for row in rows)))
                      for i, (version, rows) in enumerate(self.group(self.metrics, "version").items())])
        self.draw_chart()

    @staticmethod
    def errors(rows, category=None):
        return sum(row["count"] for row in rows if row["status"] in FAILURES
                   and (not category or category == row["category"]))

    @staticmethod
    def ratio(rows, status):
        total = sum(row["count"] for row in rows)
        return sum(row["count"] for row in rows if row["status"] == status)/total if total else None

    @staticmethod
    def sum_known(rows, field):
        values = [row[field] for row in rows if row[field] is not None]
        return sum(values) if values else None

    @staticmethod
    def average(rows):
        known_rows = [row for row in rows if row["mean_duration"] is not None]
        count = sum(row.get("duration_samples", row["count"]) for row in known_rows)
        return sum(row["mean_duration"]*row.get("duration_samples", row["count"])
                   for row in known_rows)/count if count else None

    @staticmethod
    def group(rows, field):
        groups = {}
        for row in rows:
            name = row.get(field) or "Desconhecido"
            groups.setdefault(name, []).append(row)
        return groups

    def report_summary(self, count, groups, totals):
        complete = sum(row["count"] for row in groups if row["status"] == "completed")
        interrupted = sum(row["count"] for row in groups if row["status"] in INTERRUPTIONS)
        retries = self.sum_known(groups, "retries") or 0
        recovered = self.sum_known(groups, "recovered") or 0
        first = totals["first_attempts"]
        tests = totals["tests"]
        tokens = totals['tokens']
        per_test = tokens/totals['measured_tests'] if totals['measured_tests'] else None
        per_attempt = tokens/totals['measured_attempts'] if totals['measured_attempts'] else None
        return (
            f"{tests} testes com tentativa registrada · {count} tentativas · {complete} concluídas · "
            f"{self.errors(groups)} falhas · {interrupted} interrompidas\n"
            f"Conclusão por tentativa: {percent(complete/count if count else None)} · "
            f"Conclusão final por teste: {percent(totals['completed']/tests if tests else None)} · "
            f"Na primeira tentativa: {percent(totals['first_completed']/first if first else None)}\n"
            f"{retries} reexecuções · {recovered} recuperações · "
            f"Taxa de recuperação: {percent(recovered/totals['rerun_tests'] if totals['rerun_tests'] else None)} · "
            f"Limites registrados: {totals['limits'] or 0} · HTTP 429 confirmados: {known(totals['http_429'])}\n"
            f"Tokens medidos: {known(totals['tokens'])} · estimativas: {known(totals['estimates'])} · "
            f"tempo médio: {seconds(totals['mean_duration'])} · espera média registrada: {seconds(totals['mean_wait'])}\n"
            f"Entrada: {known(totals['input_tokens'])} · saída: {known(totals['output_tokens'])} · "
            f"cache: {known(totals['cached_tokens'])} · tokens em falhas: {known(totals['failed_tokens'])}\n"
            f"Tokens médios por teste medido: {known(round(per_test, 1) if per_test is not None else None)} · "
            f"por tentativa medida: {known(round(per_attempt, 1) if per_attempt is not None else None)} · "
            f"mediana de duração: {seconds(totals['median'])}\n"
            f"Carga média do chat: {seconds(totals['mean_load'])} · espera média por cota: {seconds(totals['mean_quota_wait'])} · "
            f"reexecuções: {seconds(totals['retry_seconds'])}, {known(totals['retry_tokens'])} tokens medidos"
        )

    def attempt_values(self, row):
        return (local_date(row.get("started_at")), row["title"] or row["test_id"][:12], row["batch_id"][:10],
                row["attempt"], known(row["version"]), known(row["provider"]), known(row["model"]),
                TEST_STATUS.get(row.get("status"), row.get("status") or "—"), failure_label(row.get("reason")),
                seconds(row.get("duration_seconds")), known(row.get("tokens")), known(row.get("requests")))

    def render_attempts(self):
        replace_rows(self.attempts, [(i, self.attempt_values(row)) for i, row in enumerate(self.rows)])

    def sort_current(self, column):
        index = self.attempts["columns"].index(column)
        self.descending = not self.descending
        self.rows.sort(key=lambda row: self.attempt_values(row)[index], reverse=self.descending)
        self.attempts.selection_remove(self.attempts.selection())
        self.render_attempts()

    def apply_palette(self, palette):
        self.palette = palette
        self.canvas.configure(background=palette["field"])
        self.draw_chart()

    def chart_rows(self):
        kind = self.chart_kind.current()
        if kind == 0:
            return [(TEST_STATUS.get(status, status), sum(row["count"] for row in rows))
                    for status, rows in self.group(self.metrics, "status").items()]
        if kind == 1:
            groups = self.group([row for row in self.metrics if row["status"] in FAILURES], "reason")
            return sorted(((failure_label(name), sum(row["count"] for row in rows)) for name, rows in groups.items()),
                          key=lambda pair: pair[1], reverse=True)
        if kind in {2, 3, 4}:
            period = ("day", "week", "month")[kind-2]
            data = []
            for row in self.metrics:
                if not row["day"]:
                    continue
                date = datetime.fromisoformat(row["day"])
                key = date.date().isoformat() if period == "day" else (
                    (date-timedelta(days=date.weekday())).date().isoformat() if period == "week" else row["day"][:7])
                data.append({**row, "period": key})
            groups = self.group(data, "period")
            return [(key, 100*self.ratio(groups[key], "completed")) for key in sorted(groups, reverse=True)]
        conversions = {5: lambda rows: 100*self.ratio(rows, "completed"),
                       6: lambda rows: self.sum_known(rows, "tokens"), 7: lambda rows: self.sum_known(rows, "retries"),
                       8: self.average, 9: lambda rows: self.sum_known(rows, "limits")}
        if kind == 10:
            data = [{**row, "scope": f"{known(row['provider'])} · {known(row['model'])}"} for row in self.metrics]
            return [(key, self.sum_known(rows, "limits")) for key, rows in self.group(data, "scope").items()]
        return [(key, conversions[kind](rows)) for key, rows in self.group(self.metrics, "version").items()]

    def draw_chart(self):
        if not self.palette:
            return
        canvas = self.canvas
        canvas.delete("all")
        data = [(name, value) for name, value in self.chart_rows() if value is not None]
        color = self.palette["text"]
        if not data:
            canvas.create_text(12, 16, text="Sem dados registrados para os filtros atuais.", anchor="w", fill=color)
            return
        scale = max(1, *(value for _, value in data))
        width = max(40, canvas.winfo_width()-260)
        visible = max(1, (canvas.winfo_height()-14)//24)
        for index, (name, value) in enumerate(data[:visible]):
            y = index*24+17
            canvas.create_text(10, y, text=name[:32], anchor="w", fill=color)
            canvas.create_rectangle(190, y-5, 190+width*value/scale, y+5,
                                    fill=self.palette["accent"], outline="")
            canvas.create_text(199+width*value/scale, y, text=f"{value:,.1f}".removesuffix(".0"), anchor="w", fill=color)

    def open(self):
        selection = self.attempts.selection()
        if not selection:
            return
        row = self.rows[int(selection[0])]
        self.workspace.submit(lambda: self.workspace.history.history.details([row["test_id"]]),
                              lambda records: self.open_detail(records[0], row) if records else None)

    def open_detail(self, record, row):
        popup = tk.Toplevel(self)
        popup.title(f"Tentativa {row['attempt']} — {record.get('title') or row['test_id'][:12]}")
        popup.geometry("850x590")
        popup.bind("<Escape>", lambda _: popup.destroy())
        trial = next(item for item in record["attempts"] if item["attempt"] == row["attempt"])
        detail = HistoryDetail(popup)
        detail.pack(fill="both", expand=True, padx=10, pady=10)
        if self.palette:
            detail.apply_palette(self.palette)
        detail.show({**record, "turns": trial.get("turns", []), "attempts": [trial],
                     "api_calls": [call for call in record["api_calls"] if call.get("attempt") == trial["attempt"]]})
        detail.data.set_value(json.dumps({**row, "quota": trial.get("quota", [])}, ensure_ascii=False, indent=2))

    def export(self, format, consolidated):
        options = self.options()

        def prepare():
            count, metrics, rows, totals = self.workspace.batches.operational(options, size=1 if consolidated else None)
            records = metrics if consolidated else rows
            if format == "json":
                return json.dumps({"filters": options, "totals": totals, "records": records}, ensure_ascii=False, indent=2)
            if format == "txt":
                text = "CHATPROBE — RELATÓRIO OPERACIONAL\n"
                text += "\nFiltros: " + (", ".join(f"{key}={value}" for key, value in options.items()) or "Todos")
                text += "\n\n" + self.report_summary(count, metrics, totals)
                return text + "\n\n" + "\n".join(" | ".join(map(str, row.values())) for row in records)
            fields = tuple(records[0]) if records else ("status",)
            output = io.StringIO(newline="")
            writer = csv.writer(output)
            writer.writerow(fields)
            writer.writerows([safe_cell(row.get(key)) for key in fields] for row in records)
            return output.getvalue()
        self.workspace.save(format, prepare, title="Desempenho operacional")
