"""Armazenamento local de execuções com migrações transacionais."""

import json
import os
import sqlite3
from contextlib import closing, contextmanager
from uuid import uuid4

from src.chatprobe.browser.timing import utc_now
from src.chatprobe.desktop_preferences import SETTINGS_FILE
from src.chatprobe.storage.history_metadata import PROVIDER_FIELDS, fields, public_detail, public_settings, public_url, utc_value


DEFAULT_DATABASE = SETTINGS_FILE.with_name("chatprobe.sqlite3")

MIGRATIONS = (
    (
        """CREATE TABLE tests (
            id TEXT PRIMARY KEY NOT NULL,
            batch_id TEXT NOT NULL,
            test_number INTEGER NOT NULL,
            mode TEXT NOT NULL,
            started_at TEXT NOT NULL,
            ended_at TEXT,
            duration_seconds REAL,
            status TEXT NOT NULL,
            termination_reason TEXT,
            UNIQUE (batch_id, test_number)
        )""",
        """CREATE TABLE messages (
            test_id TEXT NOT NULL REFERENCES tests(id),
            turn_number INTEGER NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('user', 'bot')),
            position INTEGER NOT NULL,
            text TEXT NOT NULL,
            occurred_at TEXT NOT NULL,
            PRIMARY KEY (test_id, turn_number, role, position)
        )""",
        """CREATE TABLE events (
            id INTEGER PRIMARY KEY,
            test_id TEXT NOT NULL REFERENCES tests(id),
            kind TEXT NOT NULL,
            occurred_at TEXT NOT NULL
        )""",
        "CREATE INDEX events_by_test ON events (test_id, id)",
    ),
    (
        """CREATE TABLE prompts (
            id INTEGER PRIMARY KEY,
            title TEXT NOT NULL,
            mode TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""",
    ),
    (
        "ALTER TABLE tests ADD COLUMN provider_json TEXT",
        "ALTER TABLE tests ADD COLUMN token_usage_json TEXT",
    ),
    (
        """CREATE TABLE api_requests (
            id TEXT PRIMARY KEY, test_id TEXT REFERENCES tests(id), started REAL NOT NULL,
            estimated INTEGER NOT NULL, actual INTEGER, usage_json TEXT, outcome TEXT,
            retry_after REAL, interaction INTEGER, model TEXT
        )""",
        """CREATE TABLE api_scopes (
            request_id TEXT REFERENCES api_requests(id), scope TEXT NOT NULL,
            PRIMARY KEY(request_id,scope)
        )""",
        "CREATE INDEX api_scopes_by_scope ON api_scopes(scope)",
        "CREATE INDEX api_requests_by_start ON api_requests(started)",
        "CREATE TABLE api_cooldowns (scope TEXT PRIMARY KEY, until REAL NOT NULL)",
        """CREATE TABLE execution_queues (
            id TEXT PRIMARY KEY, snapshot TEXT NOT NULL, status TEXT NOT NULL,
            scheduled_at REAL, owner TEXT, updated_at TEXT NOT NULL
        )""",
        """CREATE TABLE queue_items (
            queue_id TEXT REFERENCES execution_queues(id), position INTEGER,
            prompt TEXT NOT NULL, status TEXT NOT NULL, result TEXT,
            PRIMARY KEY(queue_id,position)
        )""",
    ),

    (
        "ALTER TABLE tests ADD COLUMN title TEXT",
        "ALTER TABLE tests ADD COLUMN prompt_text TEXT",
        "ALTER TABLE tests ADD COLUMN product TEXT",
        "ALTER TABLE tests ADD COLUMN target_url TEXT",
        "ALTER TABLE tests ADD COLUMN execution_type TEXT",
        "ALTER TABLE tests ADD COLUMN settings_json TEXT",
        "ALTER TABLE tests ADD COLUMN application_version TEXT",
        "ALTER TABLE tests ADD COLUMN detail TEXT",
        "ALTER TABLE tests ADD COLUMN wait_json TEXT",
        "ALTER TABLE tests ADD COLUMN processing_seconds REAL",
        "ALTER TABLE tests ADD COLUMN source_test_id TEXT REFERENCES tests(id) ON DELETE SET NULL",
        "ALTER TABLE tests ADD COLUMN library_prompt_id TEXT",
        "ALTER TABLE tests ADD COLUMN library_collection_id TEXT",
        "ALTER TABLE tests ADD COLUMN library_collection_run_id TEXT",
        "ALTER TABLE tests ADD COLUMN import_hash TEXT",
        "ALTER TABLE tests ADD COLUMN imported_at TEXT",
        "ALTER TABLE tests ADD COLUMN imported_metrics_json TEXT",
        "ALTER TABLE tests ADD COLUMN interactions_recorded INTEGER",
        "ALTER TABLE tests ADD COLUMN requests_recorded INTEGER",
        "ALTER TABLE api_requests ADD COLUMN processing_seconds REAL",
        "CREATE UNIQUE INDEX tests_import_hash ON tests(import_hash)",
        "CREATE INDEX tests_by_start ON tests(started_at DESC,id DESC)",
        "CREATE INDEX tests_by_status ON tests(status,started_at DESC)",
        "CREATE INDEX tests_by_product ON tests(product,started_at DESC)",
        "CREATE INDEX tests_by_provider ON tests(json_extract(provider_json,'$.name'),started_at DESC)",
        "CREATE INDEX tests_by_model ON tests(json_extract(provider_json,'$.model'),started_at DESC)",
        "CREATE INDEX tests_by_type ON tests(execution_type,started_at DESC)",
        "CREATE INDEX tests_by_version ON tests(application_version,started_at DESC)",
        "CREATE INDEX tests_by_origin ON tests(source_test_id)",
        "CREATE INDEX api_requests_by_test ON api_requests(test_id)",
        """UPDATE tests SET (title,prompt_text,product,execution_type,application_version) =
           (SELECT json_extract(snapshot,'$.prompt_titles[' || (position-1) || ']'),
              prompt,json_extract(snapshot,'$.product'),'queue',json_extract(result,'$.application_version')
            FROM queue_items JOIN execution_queues ON execution_queues.id=queue_items.queue_id
            WHERE queue_id=tests.batch_id AND position=tests.test_number)
           WHERE EXISTS (SELECT 1 FROM queue_items WHERE queue_id=tests.batch_id AND position=tests.test_number)""",
        """UPDATE tests SET started_at=substr(started_at,1,23)||'000'||substr(started_at,24)
            WHERE length(started_at)=29 AND started_at LIKE '%+00:00'""",
        """UPDATE tests SET interactions_recorded=(SELECT COUNT(*) FROM messages
            WHERE messages.test_id=tests.id AND role='user')
            WHERE EXISTS (SELECT 1 FROM messages WHERE messages.test_id=tests.id)""",
    ),

    (
        """CREATE TABLE library_collections (
           id TEXT PRIMARY KEY,name TEXT NOT NULL,description TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL)""",
        "ALTER TABLE prompts ADD COLUMN collection_id TEXT REFERENCES library_collections(id) ON DELETE SET NULL",
        "ALTER TABLE prompts ADD COLUMN metadata TEXT",
        """CREATE TABLE prompt_revisions (
           prompt_id INTEGER REFERENCES prompts(id) ON DELETE CASCADE, version INTEGER, snapshot TEXT NOT NULL,
           created_at TEXT NOT NULL, PRIMARY KEY(prompt_id,version))""",
        "ALTER TABLE tests ADD COLUMN library_prompt_version INTEGER",
        "ALTER TABLE tests ADD COLUMN library_expected TEXT",
        "CREATE INDEX tests_by_library_prompt ON tests(library_prompt_id,started_at)",
        "CREATE INDEX tests_by_library_collection ON tests(library_collection_id,started_at)",
    ),

    (
        """CREATE TABLE evaluation_rubrics(scope TEXT PRIMARY KEY, revision INTEGER NOT NULL, snapshot TEXT NOT NULL)""",
        """CREATE TABLE evaluations(id TEXT PRIMARY KEY,test_id TEXT REFERENCES tests(id) ON DELETE CASCADE,
             created_at TEXT NOT NULL,payload TEXT NOT NULL)""",
        "CREATE INDEX evaluations_by_test ON evaluations(test_id,created_at DESC)",
        """CREATE TABLE evaluation_reviews(id INTEGER PRIMARY KEY, evaluation_id TEXT REFERENCES evaluations(id)
             ON DELETE CASCADE, created_at TEXT NOT NULL,payload TEXT NOT NULL)""",
        "CREATE TABLE evaluation_baselines(scope TEXT PRIMARY KEY,payload TEXT NOT NULL)",
    ),

    (
        "ALTER TABLE library_collections ADD COLUMN product TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE library_collections ADD COLUMN source_collection_id TEXT",
        """CREATE TABLE credential_usage (
            profile_id TEXT NOT NULL, credential_id TEXT NOT NULL, last_used REAL NOT NULL,
            requests INTEGER NOT NULL, tokens INTEGER NOT NULL, failures INTEGER NOT NULL,
            PRIMARY KEY(profile_id,credential_id)
        )""",
        """CREATE TABLE api_provider_quotas (
            scope TEXT NOT NULL, metric TEXT NOT NULL, remaining INTEGER NOT NULL,
            cap INTEGER NOT NULL, until REAL NOT NULL, model TEXT NOT NULL, PRIMARY KEY(scope,metric)
        )""",
        """CREATE TABLE test_attempts (
            test_id TEXT REFERENCES tests(id) ON DELETE CASCADE, attempt INTEGER, payload TEXT NOT NULL,
            PRIMARY KEY(test_id,attempt)
        )""",
    ),
    (
        """CREATE TABLE batch_history (
           id TEXT PRIMARY KEY REFERENCES execution_queues(id) ON DELETE CASCADE,
           title TEXT NOT NULL, created_at TEXT NOT NULL, started_at TEXT, ended_at TEXT,
           version TEXT, source_id TEXT, imported_at TEXT, original_id TEXT,
           settings TEXT NOT NULL DEFAULT '{}', paused INTEGER NOT NULL DEFAULT 0)""",
        "CREATE INDEX batch_history_by_date ON batch_history(created_at DESC)",
        "CREATE INDEX batch_history_by_origin ON batch_history(original_id, source_id)",
        "ALTER TABLE tests ADD COLUMN tags_json TEXT",
        "ALTER TABLE tests ADD COLUMN owner_pid INTEGER",
        "CREATE INDEX tests_running ON tests(status,owner_pid) WHERE status='running'",
        "ALTER TABLE api_requests ADD COLUMN attempt INTEGER",
        "ALTER TABLE api_requests ADD COLUMN http_status INTEGER",
        "CREATE INDEX api_requests_by_attempt ON api_requests(test_id,attempt)",
        """CREATE TABLE attempt_turns (
           test_id TEXT NOT NULL, attempt INTEGER NOT NULL, position INTEGER NOT NULL,
           payload TEXT NOT NULL, PRIMARY KEY(test_id,attempt,position),
           FOREIGN KEY(test_id,attempt) REFERENCES test_attempts(test_id,attempt) ON DELETE CASCADE)""",
        """CREATE TABLE quota_history (
           id INTEGER PRIMARY KEY, test_id TEXT NOT NULL, attempt INTEGER NOT NULL,
           phase TEXT NOT NULL, occurred_at TEXT NOT NULL, payload TEXT NOT NULL,
           FOREIGN KEY(test_id,attempt) REFERENCES test_attempts(test_id,attempt) ON DELETE CASCADE)""",
        "CREATE INDEX quota_history_by_attempt ON quota_history(test_id,attempt,id)",
        """CREATE INDEX attempts_by_status ON test_attempts(
           json_extract(payload,'$.status'),json_extract(payload,'$.started_at'))""",
    ),
    (
        """CREATE TABLE api_local_quota_reset (
            id INTEGER PRIMARY KEY CHECK (id=1), reset_at REAL NOT NULL
        )""",
    ),
)


def process_exists(pid):
    if os.name == "nt":
        from ctypes import WinDLL, get_last_error
        from ctypes.wintypes import BOOL, DWORD, HANDLE

        kernel = WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = (DWORD, BOOL, DWORD)
        kernel.OpenProcess.restype = HANDLE
        kernel.CloseHandle.argtypes = (HANDLE,)
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return get_last_error() != 87
        kernel.CloseHandle(handle)
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class RunStore:
    def __init__(self, path=DEFAULT_DATABASE, *, timeout=10):
        self.path = path
        self.timeout = timeout
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as connection:
            connection.execute("BEGIN IMMEDIATE")
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version > len(MIGRATIONS):
                raise sqlite3.DatabaseError("O banco foi criado por uma versão mais recente do ChatProbe.")
            for migration in MIGRATIONS[version:]:
                for statement in migration:
                    connection.execute(statement)
                version += 1
                connection.execute(f"PRAGMA user_version = {version}")

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path, timeout=self.timeout)) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            with connection:
                yield connection

    def recover_individuals(self):
        with self.transaction() as db:
            rows = db.execute("""SELECT id,owner_pid FROM tests WHERE status='running' AND owner_pid IS NOT NULL
                           AND NOT EXISTS (SELECT 1 FROM execution_queues WHERE id=tests.batch_id)""").fetchall()
        for identifier, pid in rows:
            if process_exists(pid):
                continue
            stamp = utc_now()
            with self.transaction() as db:
                changed = db.execute("""UPDATE tests SET status='stopped',ended_at=?,termination_reason='interrupted'
                                        WHERE id=? AND owner_pid=? AND status='running'""",
                                     (stamp, identifier, pid)).rowcount
                if changed:
                    db.execute("""UPDATE test_attempts SET payload=json_set(payload,'$.status','stopped',
                         '$.reason','unexpected_interruption','$.ended_at',?) WHERE test_id=?
                         AND json_extract(payload,'$.status')='running'""", (stamp, identifier))
                    db.execute("INSERT INTO events(test_id,kind,occurred_at) VALUES (?,'unexpected_interruption',?)",
                               (identifier, stamp))

    def start_test(self, batch_id, number, mode, started_at, provider=None, history=None):
        test_id = uuid4().hex
        history = history or {}
        with self.transaction() as connection:
            source = history.get("source_test_id")
            if source and not connection.execute("SELECT 1 FROM tests WHERE id=?", (source,)).fetchone():
                source = None
            connection.execute(
                """INSERT INTO tests (id,batch_id,test_number,mode,started_at,status,provider_json,
                   title,prompt_text,product,target_url,execution_type,settings_json,application_version,
                   source_test_id,interactions_recorded,requests_recorded)
                   VALUES (?,?,?,?,?,'running',?,?,?,?,?,?,?,?,?,0,?)""",
                (test_id, batch_id, number, mode, utc_value(started_at) or started_at,
                 json.dumps(fields(provider, PROVIDER_FIELDS)) if provider else None,
                 history.get("title"), history.get("prompt_text"), history.get("product"),
                 public_url(history.get("url")), history.get("execution_type"),
                 json.dumps(public_settings(history.get("settings"))), history.get("application_version"), source,
                 0 if mode == "json" else None),
            )
            connection.execute("""UPDATE tests SET library_prompt_id=?,library_collection_id=?,
                library_collection_run_id=?,library_prompt_version=?,library_expected=? WHERE id=?""",
                (history.get("library_prompt_id"),history.get("library_collection_id"),
                 history.get("library_collection_run_id"),history.get("library_prompt_version"),history.get("library_expected"),test_id))
            connection.execute("UPDATE tests SET owner_pid=? WHERE id=?", (os.getpid(), test_id))
            tags = history.get("tags")
            if isinstance(tags, (list, tuple)):
                connection.execute("UPDATE tests SET tags_json=? WHERE id=?",
                                   (json.dumps([tag for tag in tags if isinstance(tag, str)]), test_id))
            connection.execute(
                "INSERT INTO events (test_id, kind, occurred_at) VALUES (?, 'started', ?)",
                (test_id, started_at),
            )
        return test_id

    def save_turn(self, test_id, number, turn, attempt=None):
        replies = zip(turn["replies"], turn["reply_received_at"], strict=True)
        with self.transaction() as connection:
            if attempt is not None:
                connection.execute("""INSERT INTO attempt_turns VALUES (?,?,?,?)
                    ON CONFLICT(test_id,attempt,position) DO UPDATE SET payload=excluded.payload""",
                                   (test_id, attempt, number, json.dumps(turn)))
            connection.execute(
                """INSERT INTO messages VALUES (?, ?, 'user', 0, ?, ?)
                   ON CONFLICT (test_id, turn_number, role, position) DO NOTHING""",
                (test_id, number, turn["message"], turn["sent_at"]),
            )
            connection.execute(
                "DELETE FROM messages WHERE test_id = ? AND turn_number = ? AND role = 'bot'",
                (test_id, number),
            )
            connection.execute("UPDATE tests SET interactions_recorded=MAX(COALESCE(interactions_recorded,0),?) WHERE id=?",
                               (number, test_id))
            connection.executemany(
                "INSERT INTO messages VALUES (?, ?, 'bot', ?, ?, ?)",
                ((test_id, number, position, text, timestamp)
                 for position, (text, timestamp) in enumerate(replies)),
            )

    def event(self, test_id, kind, stamp=None):
        with self.transaction() as connection:
            connection.execute(
                "INSERT INTO events (test_id, kind, occurred_at) VALUES (?, ?, ?)",
                (test_id, kind, stamp or utc_now()),
            )

    def save_attempt(self, test_id, attempt):
        with self.transaction() as connection:
            connection.execute("""INSERT INTO test_attempts VALUES (?,?,?)
                ON CONFLICT(test_id,attempt) DO UPDATE SET payload=excluded.payload""",
                               (test_id, attempt["attempt"], json.dumps(attempt)))

    def finish_test(self, test_id, result):
        with self.transaction() as connection:
            connection.execute(
                """UPDATE tests SET ended_at = ?, duration_seconds = ?, status = ?,
                   termination_reason = ?, token_usage_json = ?, detail=?, wait_json=?,
                   processing_seconds=?, requests_recorded=COALESCE(?,requests_recorded) WHERE id = ?""",
                (utc_value(result["ended_at"]) or result["ended_at"], result["duration_seconds"], result["status"],
                 result["termination_reason"],
                 json.dumps(result["token_usage"]) if "token_usage" in result else None,
                 public_detail(result.get("detail")), json.dumps(result.get("wait_seconds")),
                 result.get("processing_seconds"), len(result["api_calls"]) if "api_calls" in result else None,
                 test_id),
            )
            connection.execute(
                "INSERT INTO events (test_id, kind, occurred_at) VALUES (?, 'finished', ?)",
                (test_id, result["ended_at"]),
            )
