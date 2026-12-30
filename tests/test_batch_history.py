import json
import tempfile
import unittest
from pathlib import Path
from queue import Queue
from threading import Event
from unittest.mock import patch

from src.chatprobe.batch_exchange import import_batch, imported_duplicate, parse_batch, serialize_batch
from src.chatprobe.browser import smoke
from src.chatprobe.browser.timing import utc_now
from src.chatprobe.history_reports import plain_batch, plain_conversation
from src.chatprobe.runner import batch
from src.chatprobe.runner.consumption import ConsumptionLedger, ExecutionOptions, Quota
from src.chatprobe.runner.persona import customer_scenario
from src.chatprobe.storage.batches import BatchHistory
from src.chatprobe.storage.queues import QueueStore
from src.chatprobe.storage.sqlite_store import RunStore


class BatchHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = RunStore(Path(self.tmp.name, "runs.sqlite3"))
        self.queues = QueueStore(self.store)
        self.history = BatchHistory(self.store)
        self.events = Queue()
        self.policy = ExecutionOptions(launcher_retry_seconds=0)

    def run_queue(self, identifier, browser):
        self.assertTrue(self.queues.claim(identifier, "owner"))
        with patch.object(smoke, "main", side_effect=browser):
            batch.run_batch("https://example.test/chat", 1, 1, self.events,
                            scenario=("Começo", []), database_path=self.store.path,
                            execution=self.policy, queue_id=identifier, queue_owner="owner",
                            history_items={1: {"title": "Impressão", "prompt_text": "Cenário original", "tags": ["fiscal"]}})

    def test_recovered_attempts_batch_copy_and_round_trip(self):
        stamp = utc_now()
        lines = {"message": "Olá\nsegunda linha", "sent_at": stamp, "replies": ["Emissão ✓"],
                 "reply_received_at": [stamp]}
        count = 0

        def browser(args, *, turns, on_turn, **options):
            nonlocal count
            count += 1
            if count == 1:
                raise smoke.ChatLauncherUnavailable()
            turns.append(lines)
            on_turn(1, lines)

        identifier = self.queues.create({"batch_title": "Homologação", "mode": "Roteiro JSON"}, ["Cenário original"])
        self.run_queue(identifier, browser)
        data = self.history.batch(identifier)
        self.assertEqual((data["status"], data["attempts"], data["retries"]), ("completed", 2, 1))
        self.assertEqual(self.history.page("Emissão")[0][0]["id"], identifier)
        self.assertEqual(self.history.page("fiscal")[0][0]["id"], identifier)
        records = self.history.records(data)
        first, second = records[0]["attempts"]
        self.assertEqual((first["status"], first["category"]), ("error", "browser"))
        self.assertTrue(second["recovered"])
        self.assertEqual(second["turns"][0]["message"], lines["message"])
        self.assertEqual(plain_conversation(records[0]), "CLIENTE:\n\nOlá\nsegunda linha\n\nCHATBOT:\n\nEmissão ✓")
        self.assertIn("Nenhuma conversa registrada", plain_batch(data["title"], records, all_attempts=True))
        count, metrics, rows, totals = self.history.operational({"attempt_limit": 1})
        self.assertEqual((count, rows[0]["attempt"], totals["completed"]), (1, 2, 1))
        payload = json.loads(serialize_batch(data, records))
        preview = parse_batch(payload)
        self.assertEqual((preview.conversations, preview.attempts), (1, 2))
        self.assertTrue(imported_duplicate(self.store, preview))
        self.assertIsNone(import_batch(self.store, preview))
        copy = import_batch(self.store, preview, copy=True)
        imported = self.history.batch(copy)
        self.assertEqual(imported["original_id"], identifier)
        self.assertEqual(self.history.records(imported)[0]["tags"], ["fiscal"])
        self.assertEqual(self.history.records(imported)[0]["attempts"][1]["turns"][0]["replies"], ["Emissão ✓"])
        self.assertEqual(self.queues.available(), [])
        self.history.delete(copy)
        self.assertEqual(len(self.history.page()[0]), 1)

    def test_interrupted_batch_at_restart_preserves_pending_and_partial_turn(self):
        identifier = self.queues.create({"batch_title": "Lote"}, ["A", "B"])
        other = self.queues.create({"batch_title": "Lote"}, ["C"])
        self.assertNotEqual(identifier, other)
        self.queues.claim(identifier, "owner")
        self.queues.start_item(identifier, 1)
        test_id = self.store.start_test(identifier, 1, "ai", utc_now())
        self.store.save_attempt(test_id, {"attempt": 1, "status": "running", "started_at": utc_now()})
        self.store.save_turn(test_id, 1, {"message": "Parcial", "sent_at": utc_now(), "replies": [],
                                        "reply_received_at": []}, 1)
        with self.store.transaction() as db:
            db.execute("UPDATE execution_queues SET updated_at='2000-01-01' WHERE id=?", (identifier,))
        self.queues.recover_stale()
        data = self.history.batch(identifier)
        self.assertEqual((data["status"], data["pending"], data["interrupted"]), ("interrupted", 1, 1))
        records = self.history.records(data)
        self.assertEqual(records[0]["attempts"][0]["reason"], "unexpected_interruption")
        self.assertEqual(records[0]["turns"][0]["message"], "Parcial")
        self.assertEqual(records[1]["attempts"], [])

    def test_quota_snapshot_never_moves_into_live_usage_on_import(self):
        identifier = self.queues.create({"batch_title": "API"}, ["A"])
        self.queues.claim(identifier, "owner")
        self.queues.start_item(identifier, 1)
        test_id = self.store.start_test(identifier, 1, "ai", utc_now(), history={"title": "Teste", "prompt_text": "A"})
        self.store.save_attempt(test_id, {"attempt": 1, "status": "rate_limited", "reason": "rate_limit",
                                           "category": "api", "started_at": utc_now(), "ended_at": utc_now()})
        ledger = ConsumptionLedger(self.store)
        scopes = (("provider:internal", Quota(rpm=10)),)
        request, _ = ledger.reserve(scopes, 27, test_id, interaction=1)
        ledger.finish(request, {}, "rate_limit")
        ledger.capture(test_id, 1, "rate_limit", scopes)
        self.queues.set_item(identifier, 1, "rate_limited")
        self.queues.close(identifier, "owner")
        data = self.history.batch(identifier)
        payload = serialize_batch(data, self.history.records(data))
        self.assertNotIn("provider:internal", payload)
        preview = parse_batch(json.loads(payload))
        imported = import_batch(self.store, preview, copy=True)
        record = self.history.records(self.history.batch(imported))[0]
        self.assertEqual(record["attempts"][0]["quota"][0]["phase"], "rate_limit")
        self.assertEqual(ledger.snapshot("provider:internal")[0][0], 1)
        with self.store.transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM api_requests").fetchone()[0], 1)

    def test_structured_opening_bypasses_ai_and_context_is_passed_for_followup(self):
        prompt = ("CARACTERÍSTICAS DO CLIENTE:\nIniciante\n\nRELATO INICIAL:\nMeu cupom não saiu!\n"
                  "Já conferi a fila.\n\nFRASES DE CONTEXTUALIZAÇÃO:\n1. A impressora está ligada.")
        with patch.object(batch, "legacy_provider", return_value=lambda *args, **kwargs: None), \
                patch.object(batch, "generate_with_controls") as generate:
            generate.return_value.kind = "send"
            generate.return_value.text = "A impressora está ligada."
            generate.return_value.usage = {}
            def browser(args, *, turns, next_message, **kwargs):
                opening = next_message(turns)
                self.assertEqual(opening, "Meu cupom não saiu!\nJá conferi a fila.")
                generate.assert_not_called()
                turns.append({"message": opening, "replies": ["A impressora está ligada?"]})
                self.assertEqual(next_message(turns), "A impressora está ligada.")
            with patch.object(smoke, "main", side_effect=browser):
                result = batch.run_test(1, "https://example.test", None, prompt, "key", Event(), self.events)
            self.assertEqual(result["status"], "completed")
            self.assertIn("mantenha durante toda a conversa", generate.call_args.args[1])
            self.assertIsNone(customer_scenario("Prompt antigo em texto livre"))

    def test_invalid_archive_fails_before_creating_batch(self):
        with self.assertRaises(ValueError):
            parse_batch({"schema_version": 99, "export_type": "chatprobe_batch_history"})
        self.assertEqual(self.history.page()[2], 0)



    def test_twenty_test_batch_reports_seventeen_completions_and_stays_isolated(self):
        other = self.queues.create({"batch_title": "Fiscal"}, ["Cenário externo"])
        identifier = self.queues.create({"batch_title": "Fiscal"}, [f"Cenário {i}" for i in range(20)])
        self.queues.claim(identifier, "qa")
        for number in range(1, 21):
            self.queues.start_item(identifier, number)
            status = "completed" if number <= 17 else "error"
            test_id = self.store.start_test(identifier, number, "json", utc_now(),
                                            history={"application_version": "9.2.18"})
            self.store.save_attempt(test_id, {"attempt": 1, "status": status, "started_at": utc_now()})
            self.store.finish_test(test_id, {"status": status, "duration_seconds": 2, "ended_at": utc_now(),
                                              "termination_reason": "completed" if status == "completed" else "technical_error"})
            self.queues.set_item(identifier, number, status)
        self.queues.close(identifier, "qa")
        data = self.history.batch(identifier)
        self.assertEqual((data["status"], data["completed"], data["failed"], data["rate"]),
                         ("completed_with_failures", 17, 3, .85))
        self.assertEqual(len(data["items"]), 20)
        self.assertTrue(all(row["batch_id"] != other for row in data["items"]))
        count, metrics, _, totals = self.history.operational({"version": "9.2.18", "test_limit": 10})
        self.assertEqual((count, totals["tests"]), (10, 10))
        self.assertEqual({group["version"] for group in metrics}, {"9.2.18"})

    def test_v8_migration_keeps_legacy_records_without_backfilling_attempts(self):
        import sqlite3
        from contextlib import closing

        from src.chatprobe.storage.sqlite_store import MIGRATIONS

        path = Path(self.tmp.name, "legacy.sqlite3")
        with closing(sqlite3.connect(path)) as db, db:
            for migration in MIGRATIONS[:8]:
                for statement in migration:
                    db.execute(statement)
            db.execute("PRAGMA user_version=8")
            db.execute("INSERT INTO tests(id,batch_id,test_number,mode,started_at,status) VALUES (?,?,?,?,?,?)",
                       ("legacy", "unknown", 1, "json", utc_now(), "completed"))
            db.execute("INSERT INTO messages VALUES (?,?,?,?,?,?)", ("legacy", 1, "user", 0, "Original", utc_now()))
        with RunStore(path).transaction() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 10)
            self.assertEqual(db.execute("SELECT text FROM messages").fetchone()[0], "Original")
            self.assertEqual(db.execute("SELECT count(*) FROM batch_history").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM test_attempts").fetchone()[0], 0)
