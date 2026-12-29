"""Reservas transacionais de consumo e recuperação de falhas do provedor."""

import json
import math
import re
from hashlib import sha256
from datetime import datetime

from src.chatprobe.browser.timing import utc_now
from dataclasses import astuple, dataclass, replace
from random import uniform
from time import monotonic, time
from uuid import uuid4
from urllib.parse import urlsplit

from src.chatprobe.model_actions import TESTER_INSTRUCTIONS
from src.chatprobe.providers import ProviderError, response_headers


HOURLY_SCOPE = "conversation:hourly"


@dataclass(frozen=True)
class Quota:
    rpm: int = 0
    rpd: int = 0
    tpm: int = 0
    tpd: int = 0
    tph: int = 0

    @classmethod
    def parse(cls, text):
        try:
            values = [int(value) for value in text.split()]
            if len(values) not in (0, 4) or any(value < 0 for value in values):
                raise ValueError
        except ValueError:
            raise ValueError("Informe RPM RPD TPM TPD, separados por espaço. Use 0 para desativar.") from None
        return cls(*values)

    @property
    def enabled(self):
        return any(astuple(self))

    def intersect(self, other):
        return Quota(*(min(a, b) if a and b else a or b for a, b in zip(astuple(self), astuple(other))))

    def windows(self, estimate):
        return ((self.rpm, 60, 1, False), (self.rpd, 86400, 1, False),
                (self.tpm, 60, estimate, True), (self.tpd, 86400, estimate, True),
                (self.tph, 3600, estimate, True))


@dataclass(frozen=True)
class ExecutionOptions:
    interaction_seconds: float = 0
    test_seconds: float = 0
    queue_quota: str = ""
    retries: int = 0
    max_wait: float = 120
    tokens_per_hour: int = 0
    request_seconds: float = 0
    tokens_per_minute: int = 0
    safety_margin: int = 0
    adaptive: bool = False
    recover_rate_limits: bool = False
    launcher_retry_seconds: float = 30
    parallel: int = 1
    profile: str = "Normal"

    def __post_init__(self):
        values = (self.interaction_seconds, self.test_seconds, self.max_wait,
                  self.request_seconds, self.launcher_retry_seconds)
        if any(not math.isfinite(value) or value < 0 for value in values) or not 0 <= self.retries <= 10:
            raise ValueError("Use intervalos não negativos e entre 0 e 10 novas tentativas.")
        Quota.parse(self.queue_quota)
        if type(self.tokens_per_hour) is not int or self.tokens_per_hour < 0:
            raise ValueError("Informe um limite horário inteiro e não negativo.")
        if type(self.tokens_per_minute) is not int or self.tokens_per_minute < 0:
            raise ValueError("Informe um limite TPM inteiro e não negativo.")
        if not 0 <= self.safety_margin < 100 or self.parallel < 1:
            raise ValueError("Informe uma margem de 0 a 99% e pelo menos um teste simultâneo.")

    def preventive(self, tpm):
        if not tpm or not self.adaptive:
            return tpm
        return max(1, tpm * (100 - self.safety_margin) // 100)


NIGHT_OPTIONS = ExecutionOptions(interaction_seconds=20, test_seconds=180, request_seconds=20,
                                 safety_margin=30, adaptive=True, recover_rate_limits=True,
                                 retries=3, max_wait=900, profile="Noturno")


class LocalQuotaError(Exception):
    pass


def wait_duration(seconds):
    seconds = max(0, math.ceil(seconds))
    hours, remaining = divmod(seconds, 3600)
    minutes, seconds = divmod(remaining, 60)
    return " ".join(f"{value} {unit}" for value, unit in
                    ((hours, "h"), (minutes, "min"), (seconds, "s")) if value) or "0 s"



def quota_scope(profile, metadata):
    if profile and profile.quota_scope:
        return "shared:" + profile.quota_scope
    base = urlsplit(profile.base_url if profile else (
        "https://api.groq.com" if metadata["name"] == "Groq" else "http://127.0.0.1:11434"
    ))
    return f"origin:{base.hostname}:{base.port or (443 if base.scheme == 'https' else 80)}"


def quota_scopes(profile, metadata, batch_id, policy, related_profiles=()):
    if not metadata:
        return []
    shared = quota_scope(profile, metadata)
    model = metadata["model"]
    global_quota = Quota.parse(profile.quota) if profile else Quota()
    model_quota = Quota.parse(profile.model_quota) if profile else Quota()
    for candidate in related_profiles:
        if quota_scope(candidate, candidate.metadata()) == shared:
            global_quota = global_quota.intersect(Quota.parse(candidate.quota))
            if candidate.model == model:
                model_quota = model_quota.intersect(Quota.parse(candidate.model_quota))
    scopes = [(shared, global_quota), (f"model:{shared}:{model}", model_quota)]
    scopes.append((HOURLY_SCOPE, Quota(tph=policy.tokens_per_hour, tpm=policy.tokens_per_minute)))
    if policy.queue_quota:
        scopes.append(("queue:" + batch_id, Quota.parse(policy.queue_quota)))
    return [(scope, replace(quota, tpm=policy.preventive(quota.tpm))) for scope, quota in scopes]


def quota_tpm(profile, metadata, policy, related_profiles=()):
    if not metadata:
        return policy.tokens_per_minute, policy.preventive(policy.tokens_per_minute)
    raw = min((quota.tpm for _, quota in quota_scopes(
        profile, metadata, "", replace(policy, adaptive=False), related_profiles
    ) if quota.tpm), default=0)
    return raw, policy.preventive(raw)


def estimate_tokens(objective, history, options, output_budget=1024):
    # UTF-8 bytes are a conservative proxy for input tokens, with room for framing.
    context = json.dumps([objective, history, options], ensure_ascii=False)
    return len((TESTER_INSTRUCTIONS + context).encode("utf-8")) + 128 + output_budget


class ConsumptionLedger:
    def __init__(self, store, clock=time):
        self.store = store
        self.clock = clock

    def hourly_usage(self):
        with self.store.transaction() as connection:
            return connection.execute(
                """SELECT COALESCE(SUM(COALESCE(actual, estimated)), 0), COUNT(*) - COUNT(actual)
                   FROM api_requests JOIN api_scopes ON api_scopes.request_id=api_requests.id
                   WHERE scope=? AND started>?""", (HOURLY_SCOPE, self.clock() - 3600),
            ).fetchone()

    def recent_usage(self, scope=HOURLY_SCOPE, batch_id=None):
        now = self.clock()
        with self.store.transaction() as connection:
            rows = connection.execute(
                """SELECT started,actual,estimated,outcome FROM api_requests r JOIN api_scopes s
                   ON s.request_id=r.id WHERE scope=? AND started>? AND outcome IS NOT NULL""",
                (scope, now - 900)).fetchall()
            total_run = connection.execute(
                """SELECT COALESCE(SUM(COALESCE(r.actual,r.estimated)),0)
                   FROM api_requests r JOIN tests t ON t.id=r.test_id
                   WHERE t.batch_id=? AND (r.actual IS NOT NULL OR r.outcome='ok')""", (batch_id,)).fetchone()[0] if batch_id else 0
        buckets = [0] * 15
        estimates = 0
        unknown = 0
        current_estimate = 0
        for started, actual, estimate, outcome in rows:
            if actual is None and outcome != "ok":
                unknown += 1
                continue
            index = min(14, max(0, int((now - started) // 60)))
            buckets[14 - index] += estimate if actual is None else actual
            estimates += actual is None
            current_estimate += actual is None and index == 0
        total = sum(buckets)
        return {"minute": buckets[-1], "mean": total / 15, "total": total, "peak": max(buckets),
                "bars": buckets, "estimated": estimates, "minute_estimated": current_estimate,
                "unknown": unknown, "run_total": total_run}

    def observe_headers(self, headers, scope, model_scope, model, reservation=None):
        """Only consume numeric quota metadata. Never retain raw headers."""
        now = self.clock()
        values = []
        for metric, target in (("requests", scope), ("tokens", model_scope or scope)):
            try:
                remaining = int(headers.get(f"x-ratelimit-remaining-{metric}", ""))
                limit = int(headers.get(f"x-ratelimit-limit-{metric}", ""))
            except (TypeError, ValueError):
                continue
            reset = headers.get(f"x-ratelimit-reset-{metric}", "")
            duration = header_seconds(reset, now)
            if duration > 0 and limit > 0 and 0 <= remaining <= limit:
                values.append((target, metric, remaining, limit, now + min(duration, 86400), model or ""))
        if values:
            with self.store.transaction() as db:
                db.execute("BEGIN IMMEDIATE")
                for index, (target, metric, remaining, limit, until, model) in enumerate(values):
                    pending = db.execute("""SELECT COUNT(*),COALESCE(SUM(estimated),0)
                        FROM api_scopes JOIN api_requests ON id=request_id
                        WHERE scope=? AND outcome IS NULL AND id IS NOT ? AND started>?""",
                        (target, reservation, now - 660)).fetchone()
                    values[index] = (target, metric, max(0, remaining-pending[metric == "tokens"]), limit, until, model)
                db.executemany("""INSERT INTO api_provider_quotas VALUES (?,?,?,?,?,?)
                    ON CONFLICT(scope,metric) DO UPDATE SET remaining=excluded.remaining,cap=excluded.cap,
                    until=excluded.until,model=excluded.model""", values)

    def reported_quotas(self, scope):
        with self.store.transaction() as db:
            return db.execute("""SELECT metric,remaining,cap,until FROM api_provider_quotas
                                 WHERE scope IN (?,?) AND until>?""",
                              (scope[0], scope[1], self.clock())).fetchall()

    def reset_local_usage(self):
        with self.store.transaction() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("""INSERT INTO api_local_quota_reset VALUES (1,?)
                                  ON CONFLICT(id) DO UPDATE SET reset_at=excluded.reset_at""",
                               (self.clock(),))

    def reserve(self, scopes, estimate, test_id=None, *, interaction=None, model=None, interval=0, on_wait=None,
                advisory=False, on_excess=None):
        """Returns (reservation, delay). Transactions cover all applicable scopes."""
        with self.store.transaction() as connection:
            connection.execute("BEGIN IMMEDIATE")
            now = self.clock()
            delay, explanation = 0.0, ""

            def defer(seconds, reason):
                nonlocal delay, explanation
                if seconds > delay:
                    delay, explanation = seconds, reason

            if interval and scopes:
                previous = connection.execute(
                    """SELECT MAX(started) FROM api_requests JOIN api_scopes ON request_id=id
                       WHERE scope=? AND started>?""", (scopes[0][0], now - interval)).fetchone()[0]
                if previous is not None:
                    defer(previous + interval - now,
                          f"Intervalo mínimo entre chamadas ({wait_duration(interval)}).")
            cutoff = float("-inf")
            if advisory and on_excess is not None:
                reset = connection.execute("SELECT reset_at FROM api_local_quota_reset WHERE id=1").fetchone()
                if reset:
                    cutoff = reset[0]

            for scope, quota in scopes:
                if advisory and on_excess is None:
                    break
                remote = connection.execute(
                    "SELECT remaining,until,metric,cap FROM api_provider_quotas WHERE scope=? AND until>?",
                    (scope, now)).fetchall() if not advisory else ()
                for remaining, until, metric, cap in remote:
                    requested = estimate if metric == "tokens" else 1
                    if requested > cap:
                        unit = "tokens" if metric == "tokens" else "requisições"
                        raise LocalQuotaError(
                            f"O provedor informa limite de {cap} para {unit}, "
                            f"e esta chamada prevê {requested} {unit}. Reduza o contexto ou escolha outro modelo."
                        )
                    if requested > remaining:
                        unit = "tokens" if metric == "tokens" else "requisições"
                        defer(until - now, f"O provedor informou saldo de {remaining} {unit} "
                              f"(limite {cap}). Esta chamada precisa de {requested}.")
                cooldown = (connection.execute("SELECT until FROM api_cooldowns WHERE scope=?", (scope,)).fetchone()
                            if not advisory else None)
                if cooldown:
                    defer(cooldown[0] - now, "Há uma espera compartilhada registrada para este provedor ou modelo.")
                rows = connection.execute(
                    """SELECT started, COALESCE(actual, estimated), outcome IS NULL AND interaction IS NOT NULL FROM api_requests
                       JOIN api_scopes ON api_scopes.request_id=api_requests.id
                       WHERE scope=? AND started>? AND (started>? OR (outcome IS NULL AND started>?)) ORDER BY started""",
                    (scope, cutoff, now - 86400, now - 660),
                ).fetchall() if quota != Quota() else ()
                for limit, period, requested, tokens in quota.windows(estimate):
                    if not limit:
                        continue
                    if requested > limit and not advisory:
                        unit = "tokens" if tokens else "requisições"
                        raise LocalQuotaError(f"A chamada exige {requested} {unit}, acima do limite preventivo de "
                                              f"{limit} em {period} s. Revise o limite ou reduza o contexto.")
                    recent = sorted((max(stamp, now - period + 1) if inflight else stamp,
                                     amount if tokens else 1)
                                    for stamp, amount, inflight in rows if stamp > now - period or inflight)
                    consumed = sum(amount for _, amount in recent)
                    excess = consumed + requested - limit
                    if advisory:
                        if excess > 0:
                            unit = "tokens" if tokens else "requisições"
                            on_excess(f"{consumed} já contabilizados + {requested} nesta chamada "
                                      f"para uma meta de {limit} {unit} por {wait_duration(period)}.")
                        continue
                    if excess > 0:
                        for stamp, amount in recent:
                            excess -= amount
                            if excess <= 0:
                                unit = "tokens" if tokens else "requisições"
                                defer(stamp + period - now,
                                      f"Cota configurada no ChatProbe de {limit} {unit} por {wait_duration(period)}. "
                                      f"Já contabilizados: {consumed}. Esta chamada precisa de {requested}.")
                                break
            if delay > 0:
                if on_wait is not None:
                    on_wait(explanation, datetime.fromtimestamp(now + delay).astimezone().strftime("%d/%m às %H:%M:%S"))
                return None, delay
            request_id = uuid4().hex
            connection.execute(
                """INSERT INTO api_requests (id,test_id,started,estimated,interaction,model,attempt)
                   VALUES (?,?,?,?,?,?,(SELECT MAX(attempt) FROM test_attempts WHERE test_id=?))""",
                (request_id, test_id, now, estimate, interaction, model, test_id))
            connection.executemany("INSERT INTO api_scopes VALUES (?,?)",
                                   ((request_id, scope) for scope, _ in scopes))
            if interval and scopes:
                connection.execute("""INSERT INTO api_cooldowns VALUES (?,?) ON CONFLICT(scope)
                                      DO UPDATE SET until=MAX(until,excluded.until)""",
                                   (scopes[0][0], now + interval))
            for scope, _ in scopes:
                connection.execute("""UPDATE api_provider_quotas SET remaining=MAX(
                    0, remaining - CASE metric WHEN 'requests' THEN 1 ELSE ? END)
                    WHERE scope=? AND until>?""", (estimate, scope, now))
            return request_id, 0

    def finish(self, request_id, usage, outcome, *, retry_after=None, cooldown=None, processing_seconds=None, http_status=None):
        with self.store.transaction() as connection:
            connection.execute(
                "UPDATE api_requests SET actual=?, usage_json=?, outcome=?, retry_after=?, processing_seconds=?, http_status=? WHERE id=?",
                (usage.get("total_tokens"), json.dumps(usage) if usage else None, outcome, retry_after, processing_seconds, http_status, request_id))

            if cooldown:
                scope, seconds = cooldown
                connection.execute(
                    """INSERT INTO api_cooldowns VALUES (?,?) ON CONFLICT(scope)
                       DO UPDATE SET until=MAX(until,excluded.until)""", (scope, self.clock() + seconds))

    def capture(self, test_id, attempt, phase, scopes):
        now = self.clock()
        with self.store.transaction() as db:
            if attempt is None:
                active = db.execute("SELECT MAX(attempt) FROM test_attempts WHERE test_id=?", (test_id,)).fetchone()
                attempt = active[0]
            if attempt is None:
                return
            readings = []
            for index, (scope, quota) in enumerate(scopes):
                limits = []
                for limit, window, _, tokens in quota.windows(0):
                    if not limit:
                        continue
                    requests, measured, estimated, unknown = db.execute("""
                        SELECT COUNT(*), SUM(actual), SUM(estimated), COUNT(*)-COUNT(actual)
                        FROM api_scopes JOIN api_requests ON request_id=id WHERE scope=? AND started>?
                        """, (scope, now-window)).fetchone()
                    limits.append({"metric": "tokens" if tokens else "requests", "window": window,
                                   "configured_limit": limit, "requests": requests, "actual": measured,
                                   "estimated": estimated, "unknown": unknown})
                observed = [dict(zip(("metric", "remaining_adjusted", "limit", "reset"), row, strict=True))
                            for row in db.execute("""SELECT metric,remaining,cap,until FROM api_provider_quotas
                                                     WHERE scope=? AND until>?""", (scope, now))]
                if limits or observed:
                    readings.append({"scope": sha256(scope.encode()).hexdigest()[:20],
                                     "kind": ("provider", "model")[index] if index < 2 else "shared",
                                     "configured": limits, "reported": observed})
            db.execute("INSERT INTO quota_history(test_id,attempt,phase,occurred_at,payload) VALUES (?,?,?,?,?)",
                       (test_id, attempt, phase, utc_now(), json.dumps(readings)))

    def snapshot(self, scope):
        now = self.clock()
        with self.store.transaction() as connection:
            rows = connection.execute(
                """SELECT started,actual FROM api_requests JOIN api_scopes
                   ON api_scopes.request_id=api_requests.id WHERE scope=? AND started>?""",
                (scope, now - 86400)).fetchall()
        minute = [row for row in rows if row[0] > now - 60]
        def summarize(window):
            return (len(window), sum(actual for _, actual in window if actual is not None),
                    sum(actual is None for _, actual in window))
        return summarize(minute), summarize(rows)


def header_seconds(value, now):
    try:
        seconds = float(value)
    except (ValueError, TypeError):
        chunks = re.findall(r"(\d+(?:\.\d+)?)(ms|s|m|h)", value or "")
        if not chunks or re.sub(r"\d+(?:\.\d+)?(?:ms|s|m|h)", "", value).strip():
            return 0
        factors = {"ms": .001, "s": 1, "m": 60, "h": 3600}
        return sum(float(amount) * factors[unit] for amount, unit in chunks)
    if not math.isfinite(seconds):
        return 0
    return seconds - now if seconds > 1_000_000_000 else seconds


def generate_with_controls(generate, objective, history, options, *, ledger, scopes, test_id,
                           policy, checkpoint, wait_for, records, model=None, clock=monotonic,
                           jitter=uniform, quota_alerts=None, quota_notice=None):
    started = clock()
    cooldown_scope = scopes[0][0] if scopes else ""
    max_retries = max(policy.retries, 1) if policy.recover_rate_limits else policy.retries
    attempts_recorded = 0
    attempt = 0
    while True:
        checkpoint()
        reservation = None
        estimate = estimate_tokens(objective, history, options)
        while ledger is not None:
            details = []
            local_excess = []
            advisory = quota_alerts is not None

            def record_wait(reason, available_at):
                details.extend((reason, f"Liberação estimada em {available_at}."))

            reservation, delay = ledger.reserve(scopes, estimate, test_id, interaction=len(history)+1, model=model,
                                                interval=policy.request_seconds, on_wait=record_wait,
                                                advisory=advisory,
                                                on_excess=local_excess.append if advisory and quota_alerts() else None)
            if not delay:
                break
            elapsed = clock() - started
            if not advisory and elapsed + delay > policy.max_wait:
                description = " ".join(details)
                raise LocalQuotaError(
                    f"{description} Faltavam {wait_duration(delay)} para liberar a próxima chamada. "
                    f"Tempo restante no orçamento de espera: {wait_duration(policy.max_wait - elapsed)} "
                    f"(máximo: {wait_duration(policy.max_wait)}). A próxima chamada não foi enviada."
                )
            wait_for(delay, "Aguardando disponibilidade da API")
            checkpoint()
        attempts_recorded += 1
        record = {"interaction": len(history) + 1, "attempt": attempts_recorded, "estimated_tokens": estimate}
        if ledger is not None and local_excess:
            notices = list(dict.fromkeys(local_excess))
            record['local_quota_notices'] = notices
            if quota_notice is not None:
                quota_notice('local', ' '.join(notices))
        records.append(record)
        request_started = clock()
        observed = []
        token = response_headers.set(observed.append)
        try:
            try:
                decision = generate(objective, history, **options)
            finally:
                response_headers.reset(token)
                if observed and ledger is not None and scopes:
                    ledger.observe_headers(observed[-1], scopes[0][0], scopes[1][0] if len(scopes) > 1 else None,
                                           model, reservation)
        except ProviderError as error:
            record.update(outcome=error.code, http_status=error.http_status, processing_seconds=round(clock() - request_started, 3))
            retry = error.code in {"rate_limit", "connection", "timeout", "temporary"} and (
                not error.daily or error.retry_after is not None
            )
            delay = error.retry_after
            if delay is None:
                delay = min(60, 2 ** attempt) * jitter(0.5, 1.0)
            if error.retry_after is not None:
                record["retry_after_seconds"] = error.retry_after
            if ledger is not None:
                ledger.finish(reservation, {}, error.code, retry_after=error.retry_after,
                              cooldown=(cooldown_scope, delay) if error.code == "rate_limit" else None,
                              processing_seconds=record["processing_seconds"], http_status=error.http_status)
            if error.code == "rate_limit" and quota_notice is not None:
                source = f"O provedor respondeu HTTP {error.http_status}." if error.http_status else "O provedor informou um limite."
                quota_notice('provider', source)
            if error.code == "rate_limit" and ledger is not None and test_id and isinstance(ledger, ConsumptionLedger):
                ledger.capture(test_id, None, "rate_limit", scopes)
            if error.code == "credential_failover":
                continue
            if not retry or attempt >= (max_retries if error.code == 'rate_limit' else policy.retries) or clock() - started + delay > policy.max_wait:
                raise
            wait_for(delay, "Aguardando nova tentativa")
            attempt += 1
        except Exception:
            record.update(outcome="technical_error", processing_seconds=round(clock() - request_started, 3))
            if ledger is not None:
                ledger.finish(reservation, {}, "technical_error", processing_seconds=record["processing_seconds"])
            raise
        else:
            record.update(outcome="ok", token_usage=decision.usage or None,
                          processing_seconds=round(clock() - request_started, 3))
            if ledger is not None:
                ledger.finish(reservation, decision.usage, "ok", processing_seconds=record["processing_seconds"])
            return decision
