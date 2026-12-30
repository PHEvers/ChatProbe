"""History over durable queue plans, executed tests, and recorded attempts."""

from datetime import datetime
import json
from sqlite3 import Row

from src.chatprobe.storage.history import HistoryStore
from src.chatprobe.storage.history_metadata import filter_time, public_settings, public_url, utc_value


STATUS = {
    "pending": "Pendente", "scheduled": "Agendado", "running": "Em execução",
    "paused": "Pausado", "completed": "Concluído", "completed_with_failures": "Concluído com falhas",
    "interrupted": "Interrompido", "failed": "Falha de execução", "cancelled": "Cancelado",
}
FAILURES = {"error", "rate_limited"}
INTERRUPTIONS = {"stopped", "interrupted", "paused", "removed"}
ACTIVE = {"pending", "scheduled", "running", "paused"}


def result_status(queue_status, total, completed, failed, interrupted):
    if queue_status in ACTIVE | {"cancelled", "interrupted", "failed"}:
        return queue_status
    if failed and not completed and not interrupted:
        return "failed"
    if failed or interrupted:
        return "completed_with_failures"
    return "completed" if completed == total and total else "interrupted"


def duration(start, end):
    if start and end:
        return max(0, (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds())
    return None


def term(value):
    return str(value or "").casefold()


BATCH_SUMMARY = """
SELECT q.id, CASE WHEN q.status='running' AND h.paused=1 THEN 'paused' ELSE q.status END AS queue_status, h.title, h.created_at, h.started_at,
       h.ended_at, h.version, h.original_id, h.imported_at, h.source_id,
       (SELECT COUNT(*) FROM queue_items i WHERE i.queue_id=q.id) AS planned,
       (SELECT COUNT(*) FROM tests t WHERE t.batch_id=q.id) AS started,
       (SELECT COUNT(*) FROM queue_items i WHERE i.queue_id=q.id AND i.status='completed') AS completed,
       (SELECT COUNT(*) FROM queue_items i WHERE i.queue_id=q.id AND i.status IN ('error','rate_limited')) AS failed,
       (SELECT COUNT(*) FROM queue_items i WHERE i.queue_id=q.id AND
            i.status IN ('stopped','interrupted','paused','removed')) AS interrupted,
       (SELECT COUNT(*) FROM queue_items i WHERE i.queue_id=q.id AND i.status='pending') AS pending,
       COALESCE((SELECT group_concat(DISTINCT t.product) FROM tests t WHERE t.batch_id=q.id),
                json_extract(q.snapshot,'$.product')) AS products,
       (SELECT SUM(COALESCE(json_extract(t.token_usage_json,'$.total_tokens'),
            (SELECT SUM(a.actual) FROM api_requests a WHERE a.test_id=t.id)))
            FROM tests t WHERE t.batch_id=q.id) AS tokens,
       (SELECT SUM(COALESCE(t.requests_recorded,
            (SELECT NULLIF(COUNT(*),0) FROM api_requests a WHERE a.test_id=t.id)))
            FROM tests t WHERE t.batch_id=q.id) AS requests,
       (SELECT COUNT(*) FROM test_attempts a JOIN tests t ON t.id=a.test_id WHERE t.batch_id=q.id) AS attempts,
       (SELECT COUNT(*) FROM test_attempts a JOIN tests t ON t.id=a.test_id
            WHERE t.batch_id=q.id AND a.attempt>1) AS retries,
       (SELECT AVG(duration_seconds) FROM tests WHERE batch_id=q.id) AS mean_duration,
       (SELECT COUNT(*) FROM test_attempts a JOIN tests t ON t.id=a.test_id WHERE t.batch_id=q.id
            AND json_extract(a.payload,'$.category')='api') AS api_errors,
       (SELECT COUNT(*) FROM test_attempts a JOIN tests t ON t.id=a.test_id WHERE t.batch_id=q.id
            AND json_extract(a.payload,'$.category')='browser') AS browser_errors
FROM execution_queues q LEFT JOIN batch_history h ON h.id=q.id
"""


def unpack_batch(row):
    data = dict(row)
    for key in ("started_at", "created_at", "ended_at", "imported_at"):
        data[key] = utc_value(data[key])
    data["duration"] = duration(data["started_at"], data["ended_at"])
    data["rate"] = data["completed"] / data["planned"] if data["planned"] else None
    data["status"] = result_status(data["queue_status"], data["planned"], data["completed"],
                                   data["failed"], data["interrupted"])
    data["title"] = data["title"] or f"Lote {data['id'][:12]}"
    return data


class BatchHistory:
    def __init__(self, store):
        self.store = store

    def page(self, search="", options=None, *, page=0, size=30):
        options = options or {}
        match = ["(h.title IS NOT NULL OR q.status IN ('finished','interrupted','running','scheduled','pending'))"]
        parameters = []
        for key, expression in (("from", ">="), ("to", "<")):
            if boundary := filter_time(options.get(key), end=key == "to"):
                match.append(f"h.created_at {expression} ?")
                parameters.append(boundary)
        search = term(search.strip())
        if search:
            match.append("""(instr(fold(h.title),?) OR instr(fold(q.id),?) OR EXISTS (
               SELECT 1 FROM tests t WHERE t.batch_id=q.id AND (
                  instr(fold(t.title || ' ' || COALESCE(t.prompt_text,'')),?) OR instr(fold(t.tags_json),?)
                  OR instr(fold(t.product),?) OR instr(fold(t.id),?) OR instr(fold(t.termination_reason),?)
                  OR EXISTS (SELECT 1 FROM messages m WHERE m.test_id=t.id AND instr(fold(m.text),?))))
               OR EXISTS (SELECT 1 FROM queue_items i WHERE i.queue_id=q.id AND instr(fold(i.prompt),?)))""")
            parameters.extend([search]*9)
        field_filters = {"product": "t.product", "provider": "json_extract(t.provider_json,'$.name')",
                         "model": "json_extract(t.provider_json,'$.model')", "environment": "t.target_url",
                         "reason": "t.termination_reason", "execution_type": "t.execution_type"}
        for key, field in field_filters.items():
            if options.get(key):
                match.append(f"EXISTS (SELECT 1 FROM tests t WHERE t.batch_id=q.id AND {field}=?)")
                parameters.append(options[key])
        if options.get("version"):
            match.append("(h.version=? OR EXISTS(SELECT 1 FROM tests t WHERE t.batch_id=q.id AND t.application_version=?))")
            parameters.extend([options["version"]]*2)
        order = {
            "Data": "created_at DESC", "Duração": "(julianday(ended_at)-julianday(started_at)) DESC",
            "Tokens": "tokens DESC", "Testes": "planned DESC", "Conclusão": "1.0*completed/NULLIF(planned,0) DESC",
        }.get(options.get("sort"), "created_at DESC")
        query = BATCH_SUMMARY + " WHERE " + " AND ".join(match)
        with self.store.transaction() as db:
            db.row_factory = Row
            db.create_function("fold", 1, term, deterministic=True)
            db.execute("BEGIN")
            status = options.get("status")
            if status:
                db.create_function("batch_status", 5, result_status, deterministic=True)
                query = f"""SELECT * FROM ({query}) WHERE
                             batch_status(queue_status,planned,completed,failed,interrupted)=?"""
                parameters.append(status)
            total = db.execute(f"SELECT COUNT(*) FROM ({query})", parameters).fetchone()[0]
            page = min(max(0, page), max(0, (total-1)//size))
            rows = db.execute(f"SELECT * FROM ({query}) ORDER BY {order}, id LIMIT ? OFFSET ?",
                              (*parameters, size, page*size)).fetchall()
        return [unpack_batch(row) for row in rows], page, total

    def batch(self, identifier):
        with self.store.transaction() as db:
            db.row_factory = Row
            db.execute("BEGIN")
            row = db.execute(BATCH_SUMMARY + " WHERE q.id=?", (identifier,)).fetchone()
            if row is None:
                raise ValueError("O lote não está mais disponível.")
            batch = unpack_batch(row)
            snapshot, settings = db.execute("""SELECT q.snapshot,h.settings FROM execution_queues q
                       LEFT JOIN batch_history h ON h.id=q.id WHERE q.id=?""", (identifier,)).fetchone()
            snapshot = json.loads(snapshot)
            batch["settings"] = json.loads(settings) if settings else {
                **public_settings(snapshot), "environment": public_url(snapshot.get("url"))}
            batch["items"] = []
            titles = snapshot.get("prompt_titles", [])
            origins = snapshot.get("prompt_origins", [])
            for item in db.execute("""SELECT i.position, i.prompt, i.status, t.id, t.title, t.product,
                            t.mode, t.tags_json, t.termination_reason,
                            (SELECT COUNT(*) FROM test_attempts a WHERE a.test_id=t.id) AS attempts,
                            EXISTS(SELECT 1 FROM test_attempts a WHERE a.test_id=t.id AND
                                    json_extract(a.payload,'$.category')='api') AS api_error,
                            EXISTS(SELECT 1 FROM test_attempts a WHERE a.test_id=t.id AND
                                    json_extract(a.payload,'$.category')='browser') AS browser_error
                       FROM queue_items i LEFT JOIN tests t ON t.batch_id=i.queue_id AND t.test_number=i.position
                       WHERE i.queue_id=? ORDER BY i.position""", (identifier,)):
                data = dict(item)
                index = data["position"]-1
                origin = origins[index] if index < len(origins) and isinstance(origins[index], dict) else {}
                data["title"] = data["title"] or (titles[index] if index < len(titles) else "") or f"Teste {index+1:02}"
                data["product"] = data["product"] or origin.get("library_product") or snapshot.get("product")
                data["tags"] = json.loads(data.pop("tags_json") or "null") or origin.get("tags", [])
                data["prompt_text"] = data.pop("prompt")
                data["mode"] = data["mode"] or origin.get("mode") or {"Roteiro JSON": "json", "Provedor de IA": "ai", "Groq": "groq", "Ollama": "ollama"}.get(snapshot.get("mode"), snapshot.get("mode"))
                data["batch_id"] = identifier
                data["queue_status"] = data["status"]
                batch["items"].append(data)
            return batch

    def records(self, batch, positions=None):
        items = [item for item in batch["items"] if positions is None or item["position"] in positions]
        details = {record["id"]: record for record in HistoryStore(self.store).details(
            item["id"] for item in items if item["id"])}
        return [{**item, **details.get(item["id"], {}), "test": item["position"],
                 "title": item["title"], "queue_status": item["status"],
                 "attempts": details.get(item["id"], {}).get("attempts", [])} for item in items]

    def delete(self, identifier):
        from src.chatprobe.storage.history import delete_records

        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            queue = db.execute("SELECT status FROM execution_queues WHERE id=?", (identifier,)).fetchone()
            if not queue or queue[0] in ACTIVE:
                raise ValueError("Finalize ou cancele a fila antes de excluir seu histórico.")
            identifiers = [row[0] for row in db.execute("SELECT id FROM tests WHERE batch_id=?", (identifier,))]
            delete_records(db, identifiers)
            db.execute("DELETE FROM queue_items WHERE queue_id=?", (identifier,))
            db.execute("DELETE FROM execution_queues WHERE id=?", (identifier,))

    def overview(self):
        with self.store.transaction() as db:
            db.row_factory = Row
            return dict(db.execute("""SELECT
                (SELECT COUNT(*) FROM execution_queues) AS batches,
                COUNT(*) AS tests, (SELECT COUNT(*) FROM test_attempts) AS attempts,
                COUNT(*) FILTER (WHERE status='completed') AS completed,
                COUNT(*) FILTER (WHERE status IN ('error','rate_limited')) AS failed,
                COUNT(*) FILTER (WHERE status IN ('interrupted','paused','stopped')) AS interrupted,
                MAX(started_at) AS latest, AVG(duration_seconds) AS mean_duration,
                SUM(COALESCE(json_extract(token_usage_json,'$.total_tokens'),
                    (SELECT SUM(actual) FROM api_requests WHERE test_id=t.id))) AS tokens FROM tests t""").fetchone())

    def failure_reasons(self):
        with self.store.transaction() as db:
            return db.execute("""SELECT json_extract(payload,'$.reason'),COUNT(*)
                       FROM test_attempts WHERE json_extract(payload,'$.status') IN ('error','rate_limited')
                       GROUP BY 1 ORDER BY 2 DESC LIMIT 8""").fetchall()

    def operational(self, options=None, *, page=0, size=60):
        options = options or {}
        restrictions, params = [], []
        for key, field in {"product": "t.product", "version": "t.application_version",
                           "model": "json_extract(t.provider_json,'$.model')",
                           "provider": "json_extract(t.provider_json,'$.name')", "batch": "t.batch_id",
                           "environment": "t.target_url", "execution_type": "t.execution_type",
                           "status": "json_extract(a.payload,'$.status')",
                           "reason": "json_extract(a.payload,'$.reason')",
                           "category": "json_extract(a.payload,'$.category')"}.items():
            if options.get(key):
                restrictions.append(f"{field}=?")
                params.append(options[key])
        for key, op in (("from", ">="), ("to", "<")):
            if boundary := filter_time(options.get(key), end=key == "to"):
                restrictions.append(f"json_extract(a.payload,'$.started_at') {op} ?")
                params.append(boundary)
        source = """FROM test_attempts a JOIN tests t ON t.id=a.test_id"""
        if restrictions:
            source += " WHERE " + " AND ".join(restrictions)
        if options.get("browser"):
            source += (" AND " if restrictions else " WHERE ") + "json_extract(a.payload,'$.browser')=?"
            params.append(options["browser"])
        if options.get("search"):
            source += (" AND " if restrictions or options.get("browser") else " WHERE ") + (
                "(instr(lower(COALESCE(t.title,'')),?) OR instr(t.id,?) OR instr(lower(a.payload),?))")
            params.extend([options["search"].lower()]*3)
        cols = """t.id AS test_id,t.batch_id,t.title,t.product,t.application_version AS version,
                  json_extract(t.provider_json,'$.name') AS provider,
                  json_extract(t.provider_json,'$.model') AS model,t.imported_at,t.status AS final_status,
                  a.attempt,a.payload,
                  COALESCE(json_extract(a.payload,'$.known_tokens'),
                    (SELECT SUM(actual) FROM api_requests r WHERE r.test_id=a.test_id AND r.attempt=a.attempt)) AS tokens,
                  COALESCE(json_extract(a.payload,'$.estimated_tokens'),
                    (SELECT SUM(estimated) FROM api_requests r WHERE r.test_id=a.test_id AND r.attempt=a.attempt)) AS estimates,
                  COALESCE(json_extract(a.payload,'$.api_limits'),
                    (SELECT COUNT(*) FROM api_requests r WHERE r.test_id=a.test_id AND r.attempt=a.attempt AND
                       r.outcome='rate_limit')) AS rate_limits,
                  COALESCE(json_extract(a.payload,'$.http_429'),
                    (SELECT SUM(r.http_status=429) FROM api_requests r WHERE r.test_id=a.test_id AND r.attempt=a.attempt)) AS http_429"""
        base = f"SELECT {cols} {source}"
        if options.get("attempt_limit"):
            base += " ORDER BY json_extract(a.payload,'$.started_at') DESC,t.id,a.attempt DESC LIMIT ?"
            params.append(options["attempt_limit"])
        elif options.get("test_limit"):
            base = f"""WITH eligible AS ({base}), sampled AS (
                SELECT test_id FROM eligible GROUP BY test_id
                ORDER BY MAX(json_extract(payload,'$.started_at')) DESC LIMIT ?)
                SELECT eligible.* FROM eligible JOIN sampled USING(test_id)"""
            params.append(options["test_limit"])
        with self.store.transaction() as db:
            db.row_factory = Row
            db.execute("BEGIN")
            metrics = [dict(row) for row in db.execute(f"""
                WITH rows AS ({base}), classified AS (
                  SELECT *,json_extract(payload,'$.status') AS status,
                  COALESCE(json_extract(payload,'$.category'),'') AS category,
                  json_extract(payload,'$.reason') AS reason, substr(json_extract(payload,'$.started_at'),1,10) AS day
                  FROM rows)
                SELECT version,provider,model,status,category,reason,day,COUNT(*) AS count,SUM(tokens) AS tokens,
                       SUM(estimates) AS estimates,SUM(rate_limits) AS limits,SUM(http_429) AS http_429,
                       AVG(json_extract(payload,'$.duration_seconds')) AS mean_duration,
                       COUNT(json_extract(payload,'$.duration_seconds')) AS duration_samples,
                       SUM(attempt>1) AS retries,SUM(COALESCE(json_extract(payload,'$.recovered'),0)) AS recovered
                FROM classified GROUP BY version,provider,model,status,category,reason,day ORDER BY version DESC""", params)]
            totals = dict(db.execute(f"""SELECT COUNT(DISTINCT test_id) AS tests,
                     COUNT(DISTINCT CASE WHEN final_status='completed' THEN test_id END) AS completed,
                     COUNT(DISTINCT CASE WHEN attempt>1 THEN test_id END) AS rerun_tests,
                     COUNT(*) FILTER (WHERE attempt=1 AND json_extract(payload,'$.status')='completed') AS first_completed,
                     COUNT(*) FILTER (WHERE attempt=1) AS first_attempts,
                     SUM(tokens) AS tokens,SUM(estimates) AS estimates,SUM(rate_limits) AS limits,SUM(http_429) AS http_429,
                     SUM(json_extract(payload,'$.token_usage.input_tokens')) AS input_tokens,
                     SUM(json_extract(payload,'$.token_usage.output_tokens')) AS output_tokens,
                     SUM(json_extract(payload,'$.token_usage.cached_tokens')) AS cached_tokens,
                     SUM(tokens) FILTER (WHERE json_extract(payload,'$.status') IN ('error','rate_limited')) AS failed_tokens,
                     AVG(json_extract(payload,'$.duration_seconds')) AS mean_duration,
                     AVG(json_extract(payload,'$.timing.chat_load_seconds')) AS mean_load,
                     AVG((SELECT SUM(value) FROM json_each(json_extract(payload,'$.wait_seconds')))) AS mean_wait,
                     AVG(json_extract(payload,'$.wait_seconds."Aguardando disponibilidade da API"')) AS mean_quota_wait,
                     SUM(json_extract(payload,'$.duration_seconds')) FILTER (WHERE attempt>1) AS retry_seconds,
                     SUM(tokens) FILTER (WHERE attempt>1) AS retry_tokens,
                     COUNT(tokens) AS measured_attempts,
                     COUNT(DISTINCT CASE WHEN tokens IS NOT NULL THEN test_id END) AS measured_tests
                     FROM ({base})""", params).fetchone())
            totals["median"] = db.execute(f"""WITH durations AS (
                   SELECT json_extract(payload,'$.duration_seconds') AS duration FROM ({base})
                   WHERE json_extract(payload,'$.duration_seconds') IS NOT NULL),
                   ranked AS (SELECT duration,row_number() OVER (ORDER BY duration) AS position,
                   count(*) OVER () AS size FROM durations)
                   SELECT AVG(duration) FROM ranked WHERE position IN ((size+1)/2,(size+2)/2)""", params).fetchone()[0]
            count = sum(row["count"] for row in metrics)
            suffix, data = (" LIMIT ? OFFSET ?", (*params, size, max(page, 0)*size)) if size else ("", params)
            rows = [dict(row) for row in db.execute(f"""SELECT * FROM ({base})
                     ORDER BY json_extract(payload,'$.started_at') DESC,test_id,attempt{suffix}""", data)]
        for row in rows:
            row.update(json.loads(row.pop("payload")))
        return count, metrics, rows, totals
