"""Credenciais vinculadas ao teste, com contabilização por chamada."""

from contextlib import contextmanager
from dataclasses import dataclass
from time import time
import sqlite3

from src.chatprobe.providers import ProviderError


STRATEGIES = {"fixed": "Chave fixa", "round_robin": "Round Robin",
              "least_load": "Menor carga", "priority": "Prioridade"}


@dataclass
class CredentialUsage:
    active: int = 0
    requests: int = 0
    tokens: int = 0
    failures: int = 0
    last_used: float | None = None
    unavailable: bool = False


class CredentialPool:
    def __init__(self, profile, providers, group, lock, usage):
        self.profile, self.providers = profile, providers
        self.strategy, self.priority, self.failover = (group[k] for k in ("strategy", "priority", "failover"))
        self.lock, self.usage = lock, usage
        self.cursor = 0
        self.store = None

    def _candidate(self, ordered):
        if self.strategy == "fixed":
            candidates = [self.priority or ordered[0]]
        elif self.strategy == "round_robin":
            start = self.cursor % len(ordered)
            candidates = ordered[start:] + ordered[:start]
        elif self.strategy == "least_load":
            candidates = sorted(ordered, key=lambda key: self.usage[key].active)
        else:
            candidates = sorted(ordered, key=lambda key: key != self.priority)
        selected = next((key for key in candidates if key in self.providers and not self.usage[key].unavailable), None)
        if selected is None:
            raise ProviderError("credentials")
        return selected

    def peek(self):
        with self.lock:
            return self._candidate(list(self.providers))

    def acquire(self):
        with self.lock:
            ordered = list(self.providers)
            name = self._candidate(ordered)
            self.cursor = ordered.index(name) + 1
            self.usage[name].active += 1
            return name

    @contextmanager
    def lease(self):
        session = CredentialLease(self)
        try:
            yield session
        finally:
            session.release()


class CredentialLease:
    key = ""

    def __init__(self, pool):
        self.pool = pool
        self.profile = pool.profile
        self.name = None

    def release(self):
        with self.pool.lock:
            if self.name is not None:
                self.pool.usage[self.name].active -= 1
                self.name = None

    def generate(self, objective, history, **options):
        return self.invoke("generate", objective, history, **options)

    def complete(self, messages, **options):
        return self.invoke("complete", messages, **options)

    def invoke(self, method, *args, **options):
        if self.name is None:
            self.name = self.pool.acquire()
        stats = self.pool.usage[self.name]
        with self.pool.lock:
            stats.requests += 1
            stats.last_used = time()
        try:
            result = getattr(self.pool.providers[self.name], method)(*args, **options)
        except ProviderError as error:
            self.record(0, failed=True)
            with self.pool.lock:
                stats.failures += 1
                if error.code == "auth":
                    stats.unavailable = True
            if error.code == "auth":
                if self.pool.failover and self.pool.strategy != "fixed":
                    self.release()
                    raise ProviderError("credential_failover", http_status=error.http_status) from None
                if self.pool.strategy == "fixed" or all(
                    self.pool.usage[key].unavailable for key in self.pool.providers
                ):
                    raise ProviderError("credentials", http_status=error.http_status) from None
            raise
        usage = result[1] if method == "complete" else result.usage
        tokens = usage.get("total_tokens") or 0
        with self.pool.lock:
            stats.tokens += tokens
        self.record(tokens, failed=False)
        return result

    def record(self, tokens, *, failed):
        store = self.pool.store
        if store is None:
            return
        try:
            with store.transaction() as db:
                db.execute("""INSERT INTO credential_usage VALUES(?,?,?,1,?,?)
                    ON CONFLICT(profile_id,credential_id) DO UPDATE SET
                    last_used=MAX(last_used,excluded.last_used), requests=requests+1,
                    tokens=tokens+excluded.tokens, failures=failures+excluded.failures""",
                    (self.profile.id, self.name, time(), tokens, int(failed)))
        except sqlite3.Error:
            # Connection tests and API results remain available if statistics cannot be written.
            pass
