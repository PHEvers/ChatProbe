"""Catálogo local sem segredos e acesso isolado às credenciais de cada perfil."""

import json
from dataclasses import asdict, replace
from uuid import uuid4
from threading import RLock

from src.chatprobe.credential_pool import CredentialPool, CredentialUsage, STRATEGIES

from src.chatprobe.desktop_preferences import SETTINGS_FILE, write_text_atomically
from src.chatprobe.groq_api import MODEL as LEGACY_GROQ_MODEL
from src.chatprobe.providers import PRESETS, Provider, ProviderProfile


CATALOG_FILE = SETTINGS_FILE.with_name("providers.json")
LEGACY_GROQ = "legacy-groq"
LEGACY_OLLAMA = "legacy-ollama"


class ProviderCatalog:
    def __init__(self, credentials=None, *, path=CATALOG_FILE, legacy_ollama_model="", legacy_mode=""):
        self.path = path
        self.credentials = credentials
        self.session_keys = {}
        self.credential_groups = {}
        self.usage = {}
        self.lock = RLock()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self.profiles = {
                LEGACY_GROQ: ProviderProfile(LEGACY_GROQ, "Groq", *PRESETS["Groq"],
                                             model=LEGACY_GROQ_MODEL if legacy_mode == "Groq" else ""),
                LEGACY_OLLAMA: ProviderProfile(LEGACY_OLLAMA, "Ollama", *PRESETS["Ollama"],
                                               model=legacy_ollama_model, temperature=0.3, timeout=180),
            }
            self.default = LEGACY_GROQ if legacy_mode == "Groq" else LEGACY_OLLAMA
            self.save(self.profiles, self.default)
        else:
            self.credential_groups = data.get("credential_groups", {})
            profiles = [ProviderProfile(**row).validate() for row in data["profiles"]]
            self.profiles = {profile.id: profile for profile in profiles}
            if len(self.profiles) != len(profiles):
                raise ValueError("O catálogo contém identificadores duplicados.")
            self.default = data["default"] if data["default"] in self.profiles else ""

    def save(self, profiles, default):
        payload = {"default": default, "profiles": [asdict(profile) for profile in profiles.values()],
                   "credential_groups": self.credential_groups}
        write_text_atomically(self.path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        self.profiles, self.default = profiles, default

    def upsert(self, profile):
        profile.validate()
        self.save({**self.profiles, profile.id: profile}, self.default or profile.id)

    def duplicate(self, profile):
        copy = replace(profile, id=uuid4().hex, name=f"{profile.name} (cópia)")
        self.upsert(copy)
        return copy

    def remove(self, provider_id):
        self.remove_credentials(provider_id)
        remaining = {key: value for key, value in self.profiles.items() if key != provider_id}
        default = self.default if self.default in remaining else next(iter(remaining), "")
        self.save(remaining, default)

    def set_default(self, provider_id):
        if provider_id not in self.profiles:
            raise ValueError("Selecione um provedor existente.")
        self.save(self.profiles, provider_id)

    def key_namespace(self, provider_id):
        return f"profile-{provider_id}"

    def set_key(self, profile, key):
        Provider(profile, key)
        if not key:
            raise ValueError("Informe uma chave para salvar.")
        if self.credentials:
            self.credentials.save(self.key_namespace(profile.id), key)
        else:
            self.session_keys[profile.id] = key

    def remove_key(self, provider_id):
        if self.credentials:
            self.credentials.remove(self.key_namespace(provider_id))
        self.session_keys.pop(provider_id, None)

    def group(self, provider_id):
        return self.credential_groups.get(provider_id, {"strategy": "fixed", "priority": "", "failover": False,
                                                         "items": {}})

    def save_group(self, provider_id, group):
        old = self.credential_groups.copy()
        self.credential_groups[provider_id] = group
        try:
            self.save(self.profiles, self.default)
        except OSError:
            self.credential_groups = old
            raise

    def credential_secret(self, profile_id, identifier):
        if self.credentials:
            return self.credentials.get(self.key_namespace(profile_id), identifier)
        return self.session_keys.get((profile_id, identifier))

    def set_credential(self, profile, name, key="", identifier=None, *, enabled=True):
        name = name.strip()
        if not name or not name.isprintable() or len(name) > 80:
            raise ValueError("Informe um nome para a credencial, com até 80 caracteres.")
        identifier = identifier or uuid4().hex
        group = self.group(profile.id)
        if any(item["name"].casefold() == name.casefold() for ref, item in group["items"].items()
               if ref != identifier):
            raise ValueError("Já existe uma credencial com esse nome.")
        if key:
            Provider(profile, key)
            if self.credentials:
                self.credentials.save(self.key_namespace(profile.id), key, identifier)
            else:
                self.session_keys[profile.id, identifier] = key
            with self.lock:
                self.usage.setdefault(profile.id, {}).setdefault(identifier, CredentialUsage()).unavailable = False
        elif identifier not in group["items"] or not self.credential_secret(profile.id, identifier):
            raise ValueError("Informe a chave de API.")
        self.save_group(profile.id, {**group, "items": {**group["items"], identifier: {"name": name, "enabled": enabled}}})

    def delete_credential(self, provider_id, identifier):
        group = self.group(provider_id)
        self.save_group(provider_id, {**group, "priority": "" if group["priority"] == identifier else group["priority"],
                                     "items": {ref: item for ref, item in group["items"].items() if ref != identifier}})
        if self.credentials:
            self.credentials.remove(self.key_namespace(provider_id), identifier)
        self.session_keys.pop((provider_id, identifier), None)

    def remove_credentials(self, provider_id):
        self.remove_key(provider_id)
        for identifier in tuple(self.group(provider_id)["items"]):
            self.delete_credential(provider_id, identifier)

    def configure_group(self, provider_id, strategy, priority, failover):
        group = self.group(provider_id)
        if strategy not in STRATEGIES or (priority and priority not in group["items"]):
            raise ValueError("Selecione uma estratégia e uma credencial válidas.")
        self.save_group(provider_id, {**group, "strategy": strategy, "priority": priority, "failover": failover})

    def credential_pool(self, profile):
        group = self.group(profile.id)
        if not group["items"]:
            return None
        providers = {}
        for ref, item in group["items"].items():
            key = self.credential_secret(profile.id, ref) if item["enabled"] else None
            if key:
                providers[ref] = Provider(profile, key)
        if not providers:
            from src.chatprobe.providers import ProviderError
            raise ProviderError("credentials")
        with self.lock:
            usage = self.usage.setdefault(profile.id, {})
            for ref in providers:
                usage.setdefault(ref, CredentialUsage())
        return CredentialPool(profile, providers, group, self.lock, usage)

    def resolve(self, profile):
        if self.credentials:
            key = self.credentials.get(self.key_namespace(profile.id))
        else:
            key = self.session_keys.get(profile.id)
        return Provider(profile, key or "")
