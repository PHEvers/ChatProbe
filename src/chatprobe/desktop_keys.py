"""Cadastro simplificado e acesso à chave principal da Groq no desktop."""

import tkinter as tk
import webbrowser
from queue import Empty, Queue
from threading import Thread
from tkinter import ttk

from src.chatprobe import groq_api
from src.chatprobe.provider_catalog import LEGACY_GROQ
from src.chatprobe.providers import PRESETS, Provider, ProviderError, ProviderProfile


GROQ_PROFILE = ProviderProfile(LEGACY_GROQ, "Groq", *PRESETS["Groq"], model=groq_api.MODEL, timeout=12)


def groq_connection(key):
    if key.casefold().startswith("bearer ") or any(character.isspace() for character in key):
        raise ValueError("Cole somente a chave, sem espaços ou o prefixo Bearer.")
    groq_api.validate_key_format(key)
    return Provider(GROQ_PROFILE, key)


class GroqKeyAccess:
    def __init__(self, credentials, catalog):
        self.credentials = credentials
        self.catalog = catalog
        self.session_key = ""

    def key(self):
        if self.session_key:
            return self.session_key
        if self.credentials:
            primary = self.credentials.get("groq")
            if primary:
                return primary

        if self.catalog:
            profiles = self.catalog.profiles
            identifiers = dict.fromkeys((self.catalog.default, LEGACY_GROQ, *profiles))
            for identifier in identifiers:
                profile = profiles.get(identifier)
                if profile is None or (profile.kind, profile.base_url.rstrip("/")) != PRESETS["Groq"]:
                    continue
                try:
                    pool = self.catalog.credential_pool(profile)
                    if pool:
                        return pool.providers[pool.peek()].key
                except ProviderError as error:
                    if error.code != "credentials":
                        raise
                provider = self.catalog.resolve(profile)
                if provider.key:
                    return provider.key

        if self.credentials:
            for name in self.credentials.list_names("groq"):
                key = self.credentials.get("groq", name)
                if key:
                    return key
        return ""

    def save_verified(self, key):
        self.session_key = key
        if not self.credentials:
            return False
        try:
            self.credentials.save("groq", key)
        except (OSError, ValueError):
            return False
        return True


class GroqKeyForm(ttk.Labelframe):
    def __init__(self, parent, access):
        super().__init__(parent, text="Chave da Groq", padding=12, style="Card.TLabelframe")
        self.access = access
        self.pending = None
        self.last_after = None
        self.bind("<Destroy>", self.cancel_poll, add="+")
        ttk.Label(self, text="Cole sua chave para usar a Groq nos testes individuais e na fila.",
                  style="PanelMuted.TLabel", wraplength=500).pack(anchor="w", pady=(0, 8))
        self.key_entry = ttk.Entry(self, show="•")
        self.key_entry.pack(fill="x")
        self.key_entry.bind("<Return>", self.validate_and_save)
        actions = ttk.Frame(self, style="Panel.TFrame")
        actions.pack(fill="x", pady=(8, 0))
        self.save_button = ttk.Button(actions, text="Validar e salvar chave", style="Primary.TButton",
                                      command=self.validate_and_save)
        self.save_button.pack(side="left")
        ttk.Button(actions, text="Criar chave no GroqCloud",
                   command=lambda: webbrowser.open("https://console.groq.com/keys")).pack(side="left", padx=(8, 0))
        self.message = tk.StringVar()
        ttk.Label(self, textvariable=self.message, style="Panel.TLabel", wraplength=500).pack(
            anchor="w", pady=(8, 0))
        self.refresh()

    def refresh(self):
        if self.pending is not None:
            return
        try:
            if self.access.key():
                self.message.set("Uma chave da Groq já está disponível para os testes.")
            else:
                self.message.set("Nenhuma chave da Groq cadastrada.")
        except (OSError, UnicodeError, ProviderError, ValueError):
            self.message.set("Não foi possível ler a chave anterior. Você pode cadastrar uma nova aqui.")

    def validate_and_save(self, event=None):
        if self.pending is not None:
            return
        key = self.key_entry.get().strip()
        if not key:
            self.message.set("Cole a chave criada no GroqCloud.")
            return
        try:
            provider = groq_connection(key)
        except (ValueError, groq_api.GroqError) as error:
            self.message.set(str(error))
            return
        result = self.pending = Queue()
        self.save_button.state(["disabled"])
        self.key_entry.state(["disabled"])
        self.message.set("Validando a chave e o acesso ao modelo na Groq…")

        def worker():
            try:
                provider.check_connection()
                result.put("")
            except ProviderError as error:
                if error.code == "auth":
                    result.put("A Groq recusou esta chave. Confira se ela está ativa no GroqCloud.")
                else:
                    result.put(str(error))
            except (OSError, ValueError):
                result.put("Falha ao consultar a Groq. Confira sua conexão e tente novamente.")

        Thread(target=worker, daemon=True).start()
        self.last_after = self.after(80, self.finish, key)

    def finish(self, key):
        try:
            error = self.pending.get_nowait()
        except Empty:
            self.last_after = self.after(80, self.finish, key)
            return
        self.last_after = self.pending = None
        self.save_button.state(["!disabled"])
        self.key_entry.state(["!disabled"])
        if error:
            self.message.set(error)
            return
        saved = self.access.save_verified(key)
        self.key_entry.delete(0, "end")
        if saved:
            self.message.set("Chave validada e salva. Você já pode iniciar um teste.")
        elif self.access.credentials:
            self.message.set("Chave validada para esta sessão. O Windows não permitiu salvá-la.")
        else:
            self.message.set("Chave validada para esta sessão.")

    def cancel_poll(self, event):
        if event.widget is self and self.last_after is not None:
            self.after_cancel(self.last_after)
