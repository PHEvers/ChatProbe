"""Editor de perfis de IA para a aba Configurações."""

import sqlite3
import tkinter as tk
from dataclasses import replace
from datetime import datetime
from queue import Empty, Queue
from threading import Thread
from tkinter import messagebox, ttk
from uuid import uuid4

from src.chatprobe import groq_api
from src.chatprobe.credential_pool import CredentialUsage, STRATEGIES
from src.chatprobe.desktop_layout import ScrollPanel
from src.chatprobe.desktop_theme import ThemedDialog
from src.chatprobe.provider_catalog import LEGACY_GROQ
from src.chatprobe.providers import PRESETS, Provider, ProviderError, ProviderProfile
from src.chatprobe.runner.consumption import ConsumptionLedger, ExecutionOptions, LocalQuotaError, quota_scopes
from src.chatprobe.storage.sqlite_store import RunStore


HOSTED_ENDPOINTS = {url for name, (_, url) in PRESETS.items() if name not in {"LM Studio", "Ollama", "API personalizada"}}
STRATEGY_HELP = {
    "fixed": "Usa sempre a chave escolhida. Em seleção automática, usa a primeira chave habilitada.",
    "round_robin": "Reveza as chaves habilitadas entre os testes de um mesmo lote.",
    "least_load": "Em testes simultâneos, escolhe a chave com menos testes em andamento.",
    "priority": "Prefere a chave principal e usa outra se a principal ficar indisponível.",
}


def normalized_destination(profile):
    return profile.kind, profile.base_url.rstrip("/")


def provider_for_key(profile, key):
    kind, url = normalized_destination(profile)
    if url in HOSTED_ENDPOINTS and not key:
        raise ValueError("Informe a chave de API ou selecione uma chave em Gerenciar chaves.")
    if key:
        if key.casefold().startswith("bearer ") or any(character.isspace() for character in key):
            raise ValueError("Cole somente a chave de API, sem espaços e sem o prefixo Bearer.")
        if (kind, url) == PRESETS["Groq"]:
            try:
                groq_api.validate_key_format(key)
            except groq_api.GroqError as error:
                raise ValueError(str(error)) from None
    return Provider(profile, key)


def configured_probe(catalog, profile, typed_key):
    existing = catalog.profiles.get(profile.id)
    if existing is None:
        raise ValueError("Clique em Salvar perfil para cadastrar o provedor antes de testar.")
    if normalized_destination(existing) != normalized_destination(profile):
        raise ValueError("Salve o novo endereço do perfil antes de testar a chave.")
    if typed_key:
        return provider_for_key(profile, typed_key), "Chave informada"
    try:
        pool = catalog.credential_pool(profile)
        identifier = pool.peek() if pool is not None else None
    except ProviderError as error:
        if error.code != "credentials":
            raise
        raise ValueError(
            "A estratégia atual não encontrou uma chave ativa. Abra Gerenciar chaves e teste a chave desejada."
        ) from None
    if identifier is not None:
        label = catalog.group(profile.id)["items"][identifier]["name"]
        return provider_for_key(profile, pool.providers[identifier].key), label
    provider = catalog.resolve(profile)
    return provider_for_key(profile, provider.key), "Chave avulsa salva" if provider.key else "Conexão sem chave"


def probe_feedback(label, error):
    if isinstance(error, ProviderError) and error.code == "auth":
        return f"{label}: o provedor recusou a chave ou a permissão de acesso. Confira a chave no painel do provedor e teste novamente."
    return f"{label}: {error}"


class ProviderManager(ThemedDialog):
    def __init__(self, parent, catalog, changed, database_path=None):
        super().__init__(parent, "Provedores de IA")
        self.geometry("790x675")
        self.minsize(650, 450)
        self.catalog = catalog
        self.changed = changed
        self.database_path = database_path
        self.current = None
        self.kind = "openai"
        self.results = Queue()
        self.busy = False
        self.connection_buttons = []
        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Provedores de IA", style="Section.TLabel").pack(anchor="w")
        ttk.Label(body, text="Escolha o serviço que gera as mensagens dos testes.",
                  style="Subtitle.TLabel").pack(anchor="w", pady=(2, 12))

        header = ttk.Frame(body)
        header.pack(fill="x", pady=(0, 11))
        header.columnconfigure(1, weight=1)
        ttk.Label(header, text="Perfil salvo").grid(row=0, column=0, sticky="w", padx=(0, 12))
        self.selector = ttk.Combobox(header, state="readonly", width=30)
        self.selector.grid(row=0, column=1, columnspan=2, sticky="ew")
        self.selector.bind("<<ComboboxSelected>>", self.select)
        ttk.Label(header, text="Tipo de provedor").grid(row=1, column=0, sticky="w", padx=(0, 12), pady=(6, 0))
        self.preset = ttk.Combobox(header, state="readonly", values=tuple(PRESETS), width=28)
        self.preset.set("Groq")
        self.preset.grid(row=1, column=1, sticky="ew", pady=(6, 0))
        ttk.Button(header, text="Novo perfil", command=self.new).grid(row=1, column=2, padx=(8, 0), pady=(6, 0))

        self.tabs = ttk.Notebook(body, style="Settings.TNotebook")
        self.tabs.pack(fill="both", expand=True)
        connection = ScrollPanel(self.tabs, fill_width=True)
        advanced = ScrollPanel(self.tabs, fill_width=True)
        self.tabs.add(connection, text="Conexão e chaves")
        self.tabs.add(advanced, text="Ajustes avançados")
        for panel in (connection, advanced):
            panel.content.columnconfigure(1, weight=1)
        self.fields = {}
        self.add_fields(connection.content, (
            ("name", "Nome do perfil", "Apelido para identificar o perfil, como Groq homologação."),
            ("base_url", "Endereço da API", "O tipo de provedor preenche este endereço. Ajuste ao usar uma API personalizada."),
            ("model", "Modelo de IA", "Teste a conexão para carregar a lista. Escolha um modelo antes de executar testes."),
            ("key", "Chave de API", "Cole a chave para testar. Use Gerenciar chaves para cadastrar e revezar várias."),
        ))
        self.buttons(connection.content,
                     (("Testar conexão", lambda: self.probe("connection")),
                      ("Gerenciar chaves…", self.manage_credentials)), connection=True)
        self.buttons(connection.content, (("Importar chave Groq…", self.reuse_groq_key),))

        self.add_fields(advanced.content, (
            ("temperature", "Variação das respostas", "Opcional. Um valor mais baixo deixa as respostas mais previsíveis."),
            ("timeout", "Tempo de espera (s)", "Quanto tempo aguardar uma resposta da API. O padrão é 30 segundos."),
            ("quota", "Limite do provedor", "Em ordem: requisições/minuto, requisições/dia, tokens/minuto, tokens/dia. Use 0 para deixar um limite sem valor."),
            ("model_quota", "Limite deste modelo", "Os mesmos quatro números, aplicados apenas ao modelo escolhido."),
            ("quota_scope", "Nome do grupo de limite", "Opcional. Use o mesmo nome em perfis que compartilham uma cota."),
        ))
        self.buttons(advanced.content, (("Testar geração (usa cota)", lambda: self.probe("generation")),),
                     connection=True)
        self.buttons(advanced.content, (("Salvar chave avulsa", self.save_key),
                     ("Remover chave avulsa", self.remove_key)))

        actions = ttk.Frame(body)
        actions.pack(fill="x", pady=(10, 4))
        ttk.Button(actions, text="Salvar perfil", command=self.save, style="Primary.TButton").pack(side="left")
        for label, command in (("Usar como padrão", self.default), ("Duplicar", self.duplicate), ("Excluir", self.remove)):
            ttk.Button(actions, text=label, command=command).pack(side="left", padx=(6, 0))
        self.status = tk.StringVar()
        ttk.Label(body, textvariable=self.status, style="Subtitle.TLabel", wraplength=595).pack(anchor="w", pady=(4, 0))
        self.refresh(self.catalog.default)
        self.poll_timer = self.after(100, self.poll)

    def destroy(self):
        self.after_cancel(self.poll_timer)
        super().destroy()

    def add_fields(self, parent, fields):
        for index, (key, name, help_text) in enumerate(fields):
            row = index * 2
            ttk.Label(parent, text=name).grid(row=row, column=0, sticky="w", padx=(0, 14))
            field = ttk.Combobox(parent) if key == "model" else ttk.Entry(parent, show="•" if key == "key" else "")
            field.grid(row=row, column=1, sticky="ew", pady=(5, 1))
            ttk.Label(parent, text=help_text, wraplength=425, style="Subtitle.TLabel").grid(
                row=row + 1, column=1, sticky="w", pady=(0, 6))
            self.fields[key] = field

    def buttons(self, parent, actions, *, connection=False):
        bar = ttk.Frame(parent)
        bar.grid(column=0, columnspan=2, sticky="w", pady=(4, 0))
        for label, command in actions:
            button = ttk.Button(bar, text=label, command=command)
            button.pack(side="left", padx=(0, 6))
            if connection:
                self.connection_buttons.append(button)

    def refresh(self, provider_id):
        self.ids = list(self.catalog.profiles)
        self.selector.configure(values=[
            f"{p.name} · {p.model or 'modelo a escolher'}" + (" (padrão)" if p.id == self.catalog.default else "")
            for p in self.catalog.profiles.values()
        ])
        if provider_id in self.ids:
            self.selector.current(self.ids.index(provider_id))
            self.select()
        else:
            self.new()

    def fill(self, profile):
        self.kind = profile.kind
        self.preset.set(next((name for name, endpoint in PRESETS.items()
                              if endpoint == normalized_destination(profile)), "API personalizada"))
        self.fields["model"].configure(values=())
        for key, widget in self.fields.items():
            value = getattr(profile, key, None)
            widget.delete(0, "end")
            widget.insert(0, "" if value is None else str(value))

    def new(self):
        preset = self.preset.get()
        self.current = None
        self.selector.set("")
        profile = ProviderProfile(uuid4().hex, preset, *PRESETS[preset])
        self.fill(profile)
        self.describe_validation(profile)

    def select(self, event=None):
        index = self.selector.current()
        if index < 0:
            return
        self.current = self.ids[index]
        profile = self.catalog.profiles[self.current]
        self.fill(profile)
        self.describe_validation(profile)

    def describe_validation(self, profile):
        if self.current is None:
            message = "Salve o perfil para testar a conexão e escolher um modelo."
        elif profile.kind in {"gemini", "anthropic"}:
            message = "A integração foi validada com respostas simuladas. Teste a conexão com sua chave."
        else:
            message = "Use Testar conexão para conferir a chave e carregar os modelos disponíveis."
        self.status.set(message)

    def profile(self):
        values = {key: field.get().strip() for key, field in self.fields.items() if key != "key"}
        try:
            timeout = float(values.pop("timeout"))
            temperature = values.pop("temperature")
            temperature = float(temperature) if temperature else None
        except ValueError:
            raise ValueError("Informe valores numéricos para tempo limite e temperatura.") from None
        return ProviderProfile(self.current or uuid4().hex, kind=self.kind,
                               timeout=timeout, temperature=temperature, **values).validate()

    def attempt(self, operation):
        try:
            return operation()
        except (ValueError, ProviderError) as error:
            self.status.set(str(error))
        except (OSError, UnicodeError):
            self.status.set("Falha ao acessar as configurações ou o armazenamento de credenciais.")

    def save(self):
        def operation():
            profile = self.profile()
            existing = self.catalog.profiles.get(profile.id)
            if existing and normalized_destination(profile) != normalized_destination(existing):
                if not messagebox.askyesno("Alterar endereço", "Confirma alterar o endereço e remover as chaves deste perfil?",
                                          parent=self):
                    return
                self.catalog.remove_credentials(profile.id)
            self.catalog.upsert(profile)
            # Preserve a freshly typed key for the separate masked save action.
            candidate = self.fields["key"].get()
            self.refresh(profile.id)
            self.fields["key"].insert(0, candidate)
            self.changed()
            self.status.set("Provedor salvo.")
        self.attempt(operation)

    def duplicate(self):
        if self.current:
            profile = self.attempt(lambda: self.catalog.duplicate(self.catalog.profiles[self.current]))
            if profile:
                self.refresh(profile.id)
                self.changed()
                self.status.set("Configuração duplicada. Cadastre uma chave para a cópia, se necessário.")

    def remove(self):
        if self.current and messagebox.askyesno("Excluir provedor", "Excluir este perfil e suas chaves?",
                                                parent=self):
            def operation():
                self.catalog.remove(self.current)
                self.refresh(self.catalog.default)
                self.changed()
            self.attempt(operation)

    def default(self):
        if self.current:
            def operation():
                self.catalog.set_default(self.current)
                self.refresh(self.current)
                self.changed()
            self.attempt(operation)

    def save_key(self):
        if not self.current:
            self.status.set("Salve o perfil antes de cadastrar a chave.")
            return

        def operation():
            profile = self.catalog.profiles[self.current]
            draft = self.profile()
            if normalized_destination(draft) != normalized_destination(profile):
                raise ValueError("Salve o endereço do perfil antes de salvar a chave.")
            key = self.fields["key"].get().strip()
            provider_for_key(profile, key)
            self.catalog.set_key(profile, key)
            self.fields["key"].delete(0, "end")
            self.status.set("Chave salva no Windows." if self.catalog.credentials else "Chave válida nesta sessão.")
        self.attempt(operation)

    def reuse_groq_key(self):
        def operation():
            profile = self.catalog.profiles.get(self.current)
            if not self.catalog.credentials or not profile or profile.id != LEGACY_GROQ or (
                profile.kind, profile.base_url.rstrip("/")
            ) != PRESETS["Groq"]:
                raise ValueError("Selecione o perfil Groq original para reutilizar uma chave do Windows.")
            names = self.catalog.credentials.list_names("groq")
            if not names:
                raise ValueError("Nenhuma chave Groq existente.")
            dialog = ThemedDialog(self, "Importar chave Groq")
            choice = ttk.Combobox(dialog, state="readonly", values=names)
            choice.current(0)
            choice.pack(padx=8, pady=8)

            def use():
                def persist():
                    key = self.catalog.credentials.get("groq", choice.get())
                    if not key:
                        raise ValueError("A chave selecionada não está mais disponível.")
                    provider_for_key(profile, key)
                    self.catalog.set_credential(profile, choice.get(), key)
                    self.status.set("Chave importada. Confira a seleção e o revezamento em Gerenciar chaves.")
                    dialog.destroy()
                self.attempt(persist)
            ttk.Button(dialog, text="Usar chave", command=use).pack(pady=(0, 8))
            dialog.grab_set()
        self.attempt(operation)

    def manage_credentials(self):
        profile = self.catalog.profiles.get(self.current)
        if profile is None:
            self.status.set("Salve o perfil antes de gerenciar as credenciais.")
            return
        destination = self.kind, self.fields["base_url"].get().strip().rstrip("/")
        if destination != normalized_destination(profile):
            self.status.set("Salve o novo endereço antes de cadastrar chaves.")
            return
        key = self.fields["key"].get().strip()
        CredentialDialog(self, self.catalog, profile, self.database_path, initial_key=key)
        if key:
            self.fields["key"].delete(0, "end")

    def remove_key(self):
        if self.current:
            def operation():
                self.catalog.remove_key(self.current)
                self.fields["key"].delete(0, "end")
                self.status.set("Chave do perfil removida.")
            self.attempt(operation)

    def probe(self, action):
        if self.busy:
            return

        resolved = self.attempt(lambda: configured_probe(self.catalog, self.profile(), self.fields["key"].get().strip()))
        if resolved is None:
            return
        provider, label = resolved
        if action == "generation" and not provider.profile.model:
            self.status.set("Escolha um modelo antes de testar a geração.")
            return
        self.busy = True
        for button in self.connection_buttons:
            button.state(["disabled"])
        self.status.set(f"Testando {label} em {provider.profile.name}…")

        profiles = tuple(self.catalog.profiles.values())

        def worker():
            try:
                if action == "generation":
                    profile = provider.profile
                    scopes = quota_scopes(profile, profile.metadata(), "", ExecutionOptions(), profiles)
                    if self.database_path is None:
                        raise LocalQuotaError("O SQLite é necessário para reservar o consumo deste teste.")
                    ledger = ConsumptionLedger(RunStore(self.database_path))
                    value = provider.test_generation(ledger=ledger, scopes=scopes)
                else:
                    value = provider.list_models()
                self.results.put((provider.profile, action, label, value, ""))
            except (ProviderError, LocalQuotaError) as error:
                self.results.put((provider.profile, action, label, None, probe_feedback(label, error)))
            except Exception:
                self.results.put((provider.profile, action, label, None, "Não foi possível consultar o provedor."))

        Thread(target=worker, daemon=True).start()

    def poll(self):
        try:
            profile, action, label, value, error = self.results.get_nowait()
        except Empty:
            pass
        else:
            self.busy = False
            for button in self.connection_buttons:
                button.state(["!disabled"])
            same_profile = profile.id == self.current and profile.base_url == self.fields["base_url"].get().strip()
            if same_profile:
                if error:
                    self.status.set(error)
                elif action == "generation":
                    self.status.set(f"{label}: geração concluída.")
                else:
                    self.fields["model"].configure(values=value)
                    hint = " Escolha um modelo e salve o perfil." if value else " Se souber o nome do modelo, digite no campo Modelo de IA."
                    self.status.set(f"{label}: conexão OK. {len(value)} modelo(s) encontrado(s).{hint}")
        self.poll_timer = self.after(100, self.poll)


class CredentialDialog(ThemedDialog):
    def __init__(self, parent, catalog, profile, database_path, *, initial_key=""):
        super().__init__(parent, f"Chaves de API · {profile.name}")
        self.geometry("820x630")
        self.minsize(660, 455)
        self.catalog, self.profile, self.database_path = catalog, profile, database_path
        self.id = None
        self.poll_timer = None
        self.status = tk.StringVar()
        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=f"Chaves de API de {profile.name}", style="Section.TLabel").pack(anchor="w")
        ttk.Label(body, text="Adicione, teste e escolha as chaves que o ChatProbe usa neste perfil.",
                  style="Subtitle.TLabel").pack(anchor="w", pady=(2, 10))

        tabs = ttk.Notebook(body, style="Settings.TNotebook")
        tabs.pack(fill="both", expand=True)
        keys = ScrollPanel(tabs, fill_width=True)
        rotation = ScrollPanel(tabs, fill_width=True)
        tabs.add(keys, text="Cadastro e teste")
        tabs.add(rotation, text="Seleção e revezamento")
        panel = keys.content
        self.rows = ttk.Treeview(panel, columns=("state", "requests", "tokens", "failures", "date"),
                                 height=5, selectmode="browse")
        for key, label, width in (("#0", "Nome da chave", 205), ("state", "Estado", 90), ("requests", "Chamadas", 65),
                                   ("tokens", "Tokens", 65), ("failures", "Falhas", 58), ("date", "Último uso", 100)):
            self.rows.heading(key, text=label)
            self.rows.column(key, width=width, minwidth=50, stretch=key == "#0",
                             anchor="w" if key in {"#0", "state"} else "center")
        self.rows.pack(fill="x", expand=True, pady=(0, 6))
        self.rows.bind("<<TreeviewSelect>>", self.select)
        ttk.Label(panel, text="Selecione uma chave na lista ou clique em Nova chave para cadastrar outra.",
                  style="Subtitle.TLabel").pack(anchor="w")
        form = ttk.Frame(panel, padding=(0, 10))
        form.pack(fill="x")
        form.columnconfigure(1, weight=1)
        self.name = tk.StringVar()
        self.key = tk.StringVar(value=initial_key)
        self.enabled = tk.BooleanVar(value=True)
        ttk.Label(form, text="Apelido da chave").grid(row=0, column=0, sticky="w", padx=(0, 12))
        self.name_field = ttk.Entry(form, textvariable=self.name)
        self.name_field.grid(row=0, column=1, sticky="ew", pady=(2, 0))
        ttk.Label(form, text="Exemplo: Groq pessoal ou Groq reserva.", style="Subtitle.TLabel").grid(
            row=1, column=1, sticky="w", pady=(0, 5))
        ttk.Label(form, text="Chave de API").grid(row=2, column=0, sticky="w")
        ttk.Entry(form, textvariable=self.key, show="•").grid(row=2, column=1, sticky="ew")
        ttk.Label(form, text="Cole a chave para cadastrar ou substituir. Em branco, o teste usa a chave selecionada.",
                  wraplength=470, style="Subtitle.TLabel").grid(row=3, column=1, sticky="w", pady=(0, 5))
        ttk.Checkbutton(form, text="Usar esta chave nos testes", variable=self.enabled).grid(
            row=4, column=1, sticky="w")
        actions = ttk.Frame(panel)
        actions.pack(fill="x")
        self.test_button = ttk.Button(actions, text="Testar conexão", command=self.test)
        self.test_button.pack(side="left", padx=(0, 6))
        self.edit_buttons = []
        for label, command in (("Salvar chave", self.save), ("Nova chave", self.new), ("Remover chave", self.remove)):
            style = "Primary.TButton" if label == "Salvar chave" else "TButton"
            button = ttk.Button(actions, text=label, command=command, style=style)
            button.pack(side="left", padx=(0, 6))
            self.edit_buttons.append(button)

        group = catalog.group(profile.id)
        settings = rotation.content
        settings.columnconfigure(0, weight=1)
        ttk.Label(settings, text="Como escolher a chave").grid(row=0, column=0, sticky="w")
        self.strategy = ttk.Combobox(settings, state="readonly", values=tuple(STRATEGIES.values()))
        self.strategy.set(STRATEGIES[group["strategy"]])
        self.strategy.grid(row=1, column=0, sticky="ew", pady=(2, 0))
        self.strategy.bind("<<ComboboxSelected>>", self.describe_strategy)
        self.strategy_help = tk.StringVar()
        ttk.Label(settings, textvariable=self.strategy_help, wraplength=565, style="Subtitle.TLabel").grid(
            row=2, column=0, sticky="w", pady=(2, 12))
        ttk.Label(settings, text="Chave principal").grid(row=3, column=0, sticky="w")
        self.priority = ttk.Combobox(settings, state="readonly")
        self.priority.grid(row=4, column=0, sticky="ew", pady=(2, 9))
        self.failover = tk.BooleanVar(value=group["failover"])
        self.failover_check = ttk.Checkbutton(settings, text="Tentar outra chave se o provedor recusar a autenticação",
                                             variable=self.failover)
        self.failover_check.grid(row=5, column=0, sticky="w")
        ttk.Label(settings, text="As chaves deste perfil compartilham a mesma cota no ChatProbe.",
                  wraplength=565, style="Subtitle.TLabel").grid(row=6, column=0, sticky="w", pady=(4, 8))
        ttk.Button(settings, text="Salvar estratégia", command=self.configure_group, style="Primary.TButton").grid(
            row=7, column=0, sticky="w")
        ttk.Label(body, textvariable=self.status, style="Subtitle.TLabel", wraplength=615).pack(
            anchor="w", pady=(8, 0))
        self.refresh()
        self.describe_strategy()
        self.grab_set()

    def destroy(self):
        if self.poll_timer is not None:
            self.after_cancel(self.poll_timer)
        super().destroy()

    def strategy_id(self):
        return next(key for key, label in STRATEGIES.items() if label == self.strategy.get())

    def describe_strategy(self, event=None):
        key = self.strategy_id()
        self.strategy_help.set(STRATEGY_HELP[key])
        self.priority.configure(state="readonly" if key in {"fixed", "priority"} else "disabled")
        self.failover_check.state(["disabled" if key == "fixed" else "!disabled"])

    def current_profile(self):
        profile = self.catalog.profiles.get(self.profile.id)
        if profile is None or normalized_destination(profile) != normalized_destination(self.profile):
            raise ValueError("O endereço mudou. Feche esta janela e abra Gerenciar chaves novamente.")
        return profile

    def refresh(self):
        group = self.catalog.group(self.profile.id)
        self.rows.delete(*self.rows.get_children())
        self.priority_ids = ["", *(ref for ref, item in group["items"].items() if item["enabled"])]
        self.priority.configure(values=("Seleção automática", *(
            group["items"][ref]["name"] for ref in self.priority_ids[1:])))
        index = self.priority_ids.index(group["priority"]) if group["priority"] in self.priority_ids else 0
        self.priority.current(index)
        measured = {}
        if self.database_path:
            try:
                with RunStore(self.database_path).transaction() as db:
                    measured = {ref: (date, requests, tokens, failures)
                                for ref, date, requests, tokens, failures in db.execute(
                        "SELECT credential_id,last_used,requests,tokens,failures FROM credential_usage WHERE profile_id=?",
                        (self.profile.id,))}
            except (OSError, sqlite3.Error):
                self.status.set("Só foi possível consultar o consumo desta sessão.")
        with self.catalog.lock:
            for ref, item in group["items"].items():
                stats = self.catalog.usage.get(self.profile.id, {}).get(ref)
                state = "Desabilitada" if not item["enabled"] else "Recusada" if stats and stats.unavailable else "Habilitada"
                date, requests, tokens, failures = measured.get(ref, (
                    stats.last_used, stats.requests, stats.tokens, stats.failures) if stats else (None, 0, 0, 0))
                stamp = datetime.fromtimestamp(date).strftime("%d/%m %H:%M") if date else "—"
                self.rows.insert("", "end", iid=ref, text=item["name"],
                                 values=(state, requests, tokens, failures, stamp))

    def select(self, event=None):
        selection = self.rows.selection()
        if selection:
            self.id = selection[0]
            item = self.catalog.group(self.profile.id)["items"][self.id]
            self.name.set(item["name"])
            self.enabled.set(item["enabled"])
            self.key.set("")

    def new(self):
        self.rows.selection_remove(self.rows.selection())
        self.id = None
        self.name.set("")
        self.key.set("")
        self.enabled.set(True)

    def apply(self, operation, success):
        try:
            operation()
        except (OSError, UnicodeError, ValueError, ProviderError) as error:
            self.status.set(str(error) if isinstance(error, (ValueError, ProviderError)) else
                            "Falha ao acessar o armazenamento de credenciais.")
        else:
            self.status.set(success)
            self.refresh()
            return True
        return False

    def save(self):
        def persist():
            profile = self.current_profile()
            key = self.key.get().strip()
            if key:
                provider_for_key(profile, key)
            self.catalog.set_credential(profile, self.name.get(), key, self.id, enabled=self.enabled.get())

        if self.apply(persist, "Chave salva. Selecione na lista para testar."):
            self.new()

    def remove(self):
        if self.id and messagebox.askyesno("Remover chave", "Remover a chave selecionada?", parent=self):
            if self.apply(lambda: self.catalog.delete_credential(self.current_profile().id, self.id), "Chave removida."):
                self.new()

    def configure_group(self):
        strategy = self.strategy_id()
        index = self.priority.current()
        priority = self.priority_ids[index] if index >= 0 and strategy in {"fixed", "priority"} else ""
        failover = strategy != "fixed" and self.failover.get()
        self.apply(lambda: self.catalog.configure_group(self.current_profile().id, strategy, priority, failover),
                   "Estratégia salva.")

    def test(self):
        if self.poll_timer is not None:
            return
        typed_key = self.key.get().strip()
        saved_id = None if typed_key else self.id
        if not typed_key and saved_id is None:
            self.status.set("Selecione uma chave na lista ou cole uma chave de API para testar.")
            return
        label = self.name.get().strip() or "Chave informada"
        try:
            profile = self.current_profile()
            if saved_id is not None:
                item = self.catalog.group(profile.id)["items"].get(saved_id)
                if item is None:
                    raise ValueError("Selecione uma chave que esteja salva neste perfil.")
                label = item["name"]
            key = typed_key or self.catalog.credential_secret(profile.id, saved_id)
            if not key:
                raise ValueError("A chave não está salva. Cole uma chave de API e salve novamente.")
            provider = provider_for_key(profile, key)
        except (ProviderError, ValueError) as error:
            self.status.set(probe_feedback(label, error))
            return
        except (OSError, UnicodeError):
            self.status.set("Falha ao ler a chave salva.")
            return

        result = Queue()
        for button in (self.test_button, *self.edit_buttons):
            button.state(["disabled"])
        self.status.set(f"Testando {label} em {profile.name}…")

        def check():
            try:
                provider.list_models()
            except ProviderError as error:
                result.put((probe_feedback(label, error), False))
            except Exception:
                result.put(("Não foi possível consultar o provedor.", False))
            else:
                hint = " Clique em Salvar chave para usar a chave informada." if typed_key else ""
                result.put((f"{label}: conexão OK.{hint}", True))

        def poll():
            try:
                status, succeeded = result.get_nowait()
            except Empty:
                self.poll_timer = self.after(100, poll)
                return
            self.poll_timer = None
            for button in (self.test_button, *self.edit_buttons):
                button.state(["!disabled"])
            if saved_id is not None and succeeded:
                with self.catalog.lock:
                    usage = self.catalog.usage.setdefault(profile.id, {})
                    usage.setdefault(saved_id, CredentialUsage()).unavailable = False
                item = self.catalog.group(profile.id)["items"].get(saved_id)
                if item is not None and self.rows.exists(saved_id):
                    self.rows.set(saved_id, "state", "Habilitada" if item["enabled"] else "Desabilitada")
            self.status.set(status)

        Thread(target=check, daemon=True).start()
        self.poll_timer = self.after(100, poll)
