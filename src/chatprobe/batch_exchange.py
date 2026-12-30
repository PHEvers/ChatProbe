"""Versioned batch exchange backed by the same historical record importer."""

from dataclasses import dataclass
import json
from uuid import uuid4

from src.chatprobe.browser.timing import utc_now
from src.chatprobe.browser.version import VERSION
from src.chatprobe.history_reports import (
    EXPORT_FIELDS, count_value, duration_value, identifier_value, insert_report, normalize_import, token_fields,
)
from src.chatprobe.storage.batches import ACTIVE, STATUS
from src.chatprobe.storage.history_metadata import (
    PROVIDER_FIELDS, fields, public_detail, public_settings, public_url, utc_value,
)


TYPE = "chatprobe_batch_history"
SCHEMA_VERSION = 1
ITEM_STATUS = {"pending", "removed", "running", "completed", "error", "rate_limited",
               "paused", "interrupted", "stopped", "unknown"}


@dataclass(frozen=True)
class BatchPreview:
    batch: dict
    records: tuple
    original: str

    @property
    def conversations(self):
        return sum(bool(record["turns"]) for _, record in self.records)

    @property
    def attempts(self):
        return sum(len(record["attempts"]) for _, record in self.records)


def serialize_batch(batch, records):
    data = {key: batch.get(key) for key in ("id", "title", "status", "version", "created_at",
                                           "started_at", "ended_at", "settings", "source_id", "original_id")}
    data["tests"] = []
    for record in records:
        entry = {key: record[key] for key in EXPORT_FIELDS if key in record}
        entry["turns"] = record.get("turns", [])
        entry["queue_status"] = record["queue_status"]
        data["tests"].append(entry)
    return json.dumps({"schema_version": SCHEMA_VERSION, "export_type": TYPE,
                       "exported_at": utc_now(), "app_version": VERSION, "batch": data},
                      ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def require_time(value):
    stamp = utc_value(value)
    if value is not None and not stamp:
        raise ValueError("O histórico contém data ou horário inválido.")
    return stamp


def sanitize_quota(entries):
    result = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("phase") not in {
            "start", "retry", "finish", "api_failure", "rate_limit", "batch_finish",
        } or not isinstance(entry.get("readings"), list):
            raise ValueError("Snapshot de cota inválido.")
        readings = []
        for reading in entry["readings"]:
            if not isinstance(reading, dict):
                raise ValueError("Leitura de cota inválida.")
            scope = identifier_value(reading.get("scope"))
            if not scope or len(scope) != 20 or any(char not in "0123456789abcdef" for char in scope):
                raise ValueError("Escopo de cota inválido.")
            reading_fields = {
                "configured": {"metric", "window", "configured_limit", "requests", "actual", "estimated", "unknown"},
                "reported": {"metric", "remaining_adjusted", "limit", "reset"},
            }
            sanitized = {"scope": scope, "kind": reading.get("kind") if reading.get("kind") in
                         {"provider", "model", "shared"} else "shared"}
            for label, allowed in reading_fields.items():
                values = reading.get(label, [])
                if not isinstance(values, list):
                    raise ValueError("Métricas de cota inválidas.")
                sanitized[label] = [
                    {"metric": value["metric"], **{key: entry for key, entry in fields(value, allowed).items()
                                                   if key != "metric" and duration_value(entry) is not None}}
                    for value in values if isinstance(value, dict) and value.get("metric") in {"tokens", "requests"}
                ]
            readings.append(sanitized)
        result.append({"phase": entry["phase"], "occurred_at": require_time(entry.get("occurred_at")),
                       "readings": readings})
    return result


def validate_turns(turns):
    for turn in turns:
        if not isinstance(turn, dict) or not isinstance(turn.get("reply_received_at", []), list):
            raise ValueError("Horários de mensagens inválidos.")
        require_time(turn.get("sent_at"))
        for stamp in turn.get("reply_received_at", []):
            require_time(stamp)


def parse_batch(payload):
    if not isinstance(payload, dict) or payload.get("export_type") != TYPE:
        raise ValueError("Este JSON não é um histórico de lote do ChatProbe.")
    if type(payload.get("schema_version")) is not int or payload["schema_version"] != SCHEMA_VERSION:
        raise ValueError("Versão do formato de histórico incompatível.")
    require_time(payload.get("exported_at"))
    batch = payload.get("batch")
    if not isinstance(batch, dict):
        raise ValueError("O arquivo não contém um lote válido.")
    identifier = identifier_value(batch.get("id"))
    title, status, tests = batch.get("title"), batch.get("status"), batch.get("tests")
    if (not identifier or not isinstance(title, str) or not title.strip() or not isinstance(status, str)
            or status not in STATUS or not isinstance(tests, list) or not tests):
        raise ValueError("Identificação, status ou lista de testes inválidos.")
    if any(batch.get(name) is not None and not identifier_value(batch.get(name)) for name in ("source_id", "original_id")):
        raise ValueError("Referência de origem inválida.")
    settings = batch.get("settings")
    settings = settings if isinstance(settings, dict) else {}
    version = batch.get("version") or payload.get("app_version")
    metadata = {
        "id": identifier, "title": title.strip(), "status": status, "version": public_detail(version),
        "created_at": require_time(batch.get("created_at")), "started_at": require_time(batch.get("started_at")),
        "ended_at": require_time(batch.get("ended_at")), "source_id": batch.get("source_id"),
        "settings": {**public_settings(settings), "environment": public_url(settings.get("environment")),
                     "browser": "Chromium" if settings.get("browser") == "Chromium" else None,
                     "provider": fields(settings.get("provider"), PROVIDER_FIELDS)},
    }
    records, numbers, identifiers = [], set(), set()
    for item in tests:
        record = normalize_import(item, {})
        validate_turns(item["turns"])
        start, end = require_time(item.get("started_at")), require_time(item.get("ended_at"))
        position, uid = record["test"], record["id"]
        item_status = item.get("queue_status")
        if (not position or position in numbers or not isinstance(item_status, str) or item_status not in ITEM_STATUS
                or item.get("batch_id") != identifier or (uid and uid in identifiers)
                or (item.get("id") is not None and not uid) or (uid and not start) or (end and start and end < start)
                or (not uid and (item["turns"] or item.get("attempts")))):
            raise ValueError("O lote contém teste duplicado, incompleto ou vinculado a outro lote.")
        attempts = item.get("attempts", [])
        if not isinstance(attempts, list) or len(attempts) != len(record["attempts"]):
            raise ValueError("Tentativas inválidas ou duplicadas.")
        trial_ids = set()
        for attempt in attempts:
            trial = record["attempts"][attempt["attempt"]]
            start, end = require_time(attempt.get("started_at")), require_time(attempt.get("ended_at"))
            trial_id = identifier_value(attempt.get("id"))
            if ((trial_id and trial_id in trial_ids) or (end and start and end < start)
                    or not isinstance(attempt.get("turns", []), list)
                    or not isinstance(attempt.get("quota", []), list)):
                raise ValueError("Conteúdo de tentativa inválido.")
            trial_ids.add(trial_id)
            trial["id"] = trial_id
            category = attempt.get("category")
            if isinstance(category, str) and category in {"api", "browser", "manual", "application", "flow"}:
                trial["category"] = category
            if trial["status"] == "running":
                trial.update(status="stopped", reason="interrupted")
            turns = attempt.get("turns", [])
            validate_turns(turns)
            trial["turns"] = normalize_import({"turns": turns}, {})["turns"]
            trial["quota"] = sanitize_quota(attempt.get("quota", []))
            trial["recovered"] = attempt.get("recovered") is True
            trial["timing"] = {key: val for key, val in fields(attempt.get("timing"),
                {"browser_launch_seconds", "chat_load_seconds", "triage_seconds"}).items() if duration_value(val) is not None}
            trial["wait_seconds"] = {key: val for key, val in fields(attempt.get("wait_seconds"), {
                "Intervalo entre interações", "Aguardando disponibilidade da API", "Aguardando nova tentativa",
            }).items() if duration_value(val) is not None}
            trial["stage"] = attempt.get("stage") if attempt.get("stage") in (
                "browser_start", "browser_launch_seconds", "chat_load_seconds", "triage_seconds") else None
            trial["token_usage"] = token_fields(attempt.get("token_usage"))
            trial["browser"] = "Chromium" if attempt.get("browser") == "Chromium" else None
            for key in ("http_status", "http_429", "interactions", "known_tokens", "estimated_tokens", "api_limits",
                        "requests_ok", "requests_failed", "http_retries"):
                trial[key] = count_value(attempt.get(key))
        numbers.add(position)
        if uid:
            identifiers.add(uid)
        records.append(("interrupted" if item_status == "running" else item_status, record))
    return BatchPreview(metadata, tuple(sorted(records, key=lambda item: item[1]["test"])),
                        batch.get("original_id") or identifier)


def imported_duplicate(store, preview):
    with store.transaction() as db:
        return db.execute("""SELECT 1 FROM execution_queues q LEFT JOIN batch_history h ON h.id=q.id
                         WHERE q.id=? OR h.original_id=? LIMIT 1""", (preview.original, preview.original)).fetchone() is not None


def import_batch(store, preview, *, copy=False):
    now = utc_now()
    batch = preview.batch
    identifier = uuid4().hex
    with store.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        if not copy and db.execute("""SELECT 1 FROM execution_queues q LEFT JOIN batch_history h ON h.id=q.id
               WHERE q.id=? OR h.original_id=? LIMIT 1""", (preview.original, preview.original)).fetchone():
            return None
        items = preview.records
        width = max(record["test"] for _, record in items)
        if width > 100000:
            raise ValueError("O maior número de posição do lote ultrapassa o limite de importação.")
        titles, origins = [""]*width, [None]*width
        for _, record in items:
            index = record["test"]-1
            titles[index] = record["title"] or ""
            origins[index] = {"library_product": record["product"], "tags": record["tags"], "mode": record["mode"]}
        snapshot = {"prompt_titles": titles, "prompt_origins": origins}
        status = batch["status"]
        queue_status = "interrupted" if status in ACTIVE or status == "interrupted" else (
            status if status in {"cancelled", "failed"} else "finished")
        db.execute("INSERT INTO execution_queues VALUES (?,?,?,NULL,NULL,?)",
                   (identifier, json.dumps(snapshot), queue_status, now))
        db.execute("""INSERT INTO batch_history(id,title,created_at,started_at,ended_at,version,source_id,imported_at,original_id,settings)
                                  VALUES (?,?,?,?,?,?,?,?,?,?)""",
                   (identifier, batch["title"], batch["created_at"] or "", batch["started_at"],
                    batch["ended_at"], batch["version"], batch["source_id"], now, preview.original,
                    json.dumps(batch["settings"])))
        for status, record in items:
            position = record["test"]
            db.execute("INSERT INTO queue_items VALUES (?,?,?,?,NULL)",
                       (identifier, position, record["prompt_text"] or "", status))
            if not record["id"]:
                continue
            test_id = uuid4().hex
            stored = {**record, "attempts": {number: {key: value for key, value in attempt.items()
                                                      if key not in {"turns", "quota"}}
                                              for number, attempt in record["attempts"].items()}}
            insert_report(db, stored, test_id, identifier, position, None)
            for number, attempt in record["attempts"].items():
                db.executemany("INSERT INTO attempt_turns VALUES (?,?,?,?)",
                               ((test_id, number, index, json.dumps(turn))
                                for index, turn in enumerate(attempt["turns"], 1)))
                db.executemany("""INSERT INTO quota_history(test_id,attempt,phase,occurred_at,payload)
                                  VALUES (?,?,?,?,?)""", ((test_id, number, quota["phase"],
                                  quota["occurred_at"] or "", json.dumps(quota["readings"]))
                                  for quota in attempt["quota"]))
    return identifier
