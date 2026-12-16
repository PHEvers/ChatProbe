from dataclasses import replace
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.chatprobe.browser import smoke
from src.chatprobe.credential_pool import CredentialPool, CredentialUsage
from src.chatprobe.provider_catalog import ProviderCatalog
from src.chatprobe.providers import Action, ProviderError
from src.chatprobe.runner.batch import run_batch
from src.chatprobe.runner.consumption import (ConsumptionLedger, ExecutionOptions, LocalQuotaError, NIGHT_OPTIONS,
                                              Quota, generate_with_controls, quota_scopes)
from src.chatprobe.storage.history import HistoryStore
from src.chatprobe.storage.library import Library, Prompt, import_records
from src.chatprobe.storage.queues import QueueStore
from src.chatprobe.storage.sqlite_store import RunStore


class FakeProvider:
    def __init__(self, name, error=None):
        self.name = name
        self.error = error

    def generate(self, *args, **options):
        if self.error:
            raise ProviderError(self.error)
        return Action("send", self.name, {"total_tokens": 12})


class ModernizationTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name)
        self.store = RunStore(self.path / "db.sqlite3")
        self.catalog = ProviderCatalog(path=self.path / "providers.json", legacy_mode="Groq")
        self.profile = self.catalog.profiles[self.catalog.default]

    def pool(self, strategy, priority="", failover=False, failing=None):
        providers = {name: FakeProvider(name, failing if name == "a" else None) for name in "ab"}
        group = {"strategy": strategy, "priority": priority, "failover": failover}
        return CredentialPool(self.profile, providers, group, self.catalog.lock,
                              {name: CredentialUsage() for name in providers})

    def test_credential_distribution_and_pinning(self):
        for strategy, expected in (("round_robin", "aba"), ("fixed", "bbb"), ("priority", "bbb")):
            with self.subTest(strategy=strategy):
                pool = self.pool(strategy, "b")
                for name in expected:
                    with pool.lease() as credential:
                        self.assertEqual(credential.generate("", []).text, name)
                        self.assertEqual(credential.generate("", []).text, name)
        pool = self.pool("least_load")
        with pool.lease() as one, pool.lease() as two:
            self.assertEqual(one.generate("", []).text, "a")
            self.assertEqual(two.generate("", []).text, "b")

    def test_failover_reserves_each_attempt_and_does_not_rotate_on_rate_limit(self):
        ledger = ConsumptionLedger(self.store)

        def run(pool):
            with pool.lease() as credential:
                return generate_with_controls(credential.generate, "", [], {}, ledger=ledger,
                    scopes=[("shared", Quota())], test_id=None, policy=ExecutionOptions(),
                    checkpoint=lambda: None, wait_for=lambda *args: self.fail("Unexpected wait"), records=[])

        pool = self.pool("priority", "a", True, "auth")
        self.assertEqual(run(pool).text, "b")
        self.assertEqual(pool.usage["a"].failures, 1)
        self.assertEqual(pool.usage["b"].tokens, 12)
        self.assertEqual(ledger.snapshot("shared")[0][0], 2)
        pool = self.pool("priority", "a", True, "rate_limit")
        with self.assertRaises(ProviderError) as error:
            run(pool)
        self.assertEqual(error.exception.code, "rate_limit")
        self.assertEqual(pool.usage["b"].requests, 0)

    def test_catalog_disables_key_and_does_not_store_secret_in_json(self):
        self.catalog.set_credential(self.profile, "Chave A", "example-a")
        self.catalog.set_credential(self.profile, "Chave B", "example-b", enabled=False)
        groups = self.catalog.group(self.profile.id)
        self.assertEqual(len(groups["items"]), 2)
        self.assertEqual(len(self.catalog.credential_pool(self.profile).providers), 1)
        self.assertNotIn("example-", self.catalog.path.read_text(encoding="utf-8"))
        profile = replace(self.profile, quota="12 0 15000 0")
        self.assertEqual(quota_scopes(profile, profile.metadata(), "b", NIGHT_OPTIONS)[0][1].tpm, 10500)

    def test_profile_persistence_and_independent_intervals(self):
        from dataclasses import asdict
        from src.chatprobe import desktop_preferences as preferences
        normal = replace(ExecutionOptions(), request_seconds=4, test_seconds=2)
        night = replace(NIGHT_OPTIONS, request_seconds=72)
        with patch.object(preferences, "SETTINGS_FILE", self.path / "settings.json"):
            preferences.save_preferences(preferences.Preferences(execution=asdict(normal),
                night_execution=asdict(night), queue_profile="Noturno"))
            restored = preferences.load_preferences()
        self.assertEqual(restored.queue_profile, "Noturno")
        self.assertEqual(ExecutionOptions(**restored.execution), normal)
        self.assertEqual(ExecutionOptions(**restored.night_execution), night)
        self.assertEqual(night.interaction_seconds, 20)
        self.assertEqual(night.test_seconds, 180)
        self.assertEqual(NIGHT_OPTIONS.request_seconds, 20)

    def test_moving_usage_uses_zero_minutes_and_shows_estimates(self):
        now = [5000.0]
        ledger = ConsumptionLedger(self.store, lambda: now[0])
        scopes = [("conversation:hourly", Quota())]
        for secs_ago, actual, estimate, status in ((0, 90, 200, "ok"), (61, 60, 120, "ok"),
                                                    (899, None, 150, "ok"), (900, 505, 600, "ok"),
                                                    (30, None, 200, "auth")):
            now[0] = 5000 - secs_ago
            ref, _ = ledger.reserve(scopes, estimate)
            ledger.finish(ref, {} if actual is None else {"total_tokens": actual}, status)
        now[0] = 5000
        stats = ledger.recent_usage()
        self.assertEqual((stats["minute"], stats["mean"], stats["peak"], stats["total"]), (90, 20, 150, 300))
        self.assertEqual((stats["estimated"], stats["unknown"]), (1, 1))

    def test_reservations_remain_active_and_wait_is_shared(self):
        now = [5000.0]
        ledger = ConsumptionLedger(self.store, lambda: now[0])
        scopes = [("shared", Quota(tpm=2000))]
        reserved, _ = ledger.reserve(scopes, 1800, interaction=1, interval=30)
        self.assertEqual(ledger.reserve([("shared", Quota())], 100)[1], 30)
        now[0] += 61
        self.assertFalse(ledger.reserve(scopes, 500)[0])
        ledger.finish(reserved, {"total_tokens": 300}, "ok")
        self.assertTrue(ledger.reserve(scopes, 500)[0])
        with self.assertRaises(LocalQuotaError):
            ledger.reserve(scopes, 2500)

    def test_provider_quota_uses_observed_window(self):
        now = [5000.0]
        ledger = ConsumptionLedger(self.store, lambda: now[0])
        ledger.observe_headers({"x-ratelimit-limit-tokens": "4000", "x-ratelimit-remaining-tokens": "1000",
                                "x-ratelimit-reset-tokens": "1m5s"}, "provider", "model", "demo")
        scopes = [("provider", Quota()), ("model", Quota())]
        self.assertEqual(ledger.reserve(scopes, 1200)[1], 65)
        now[0] += 66
        self.assertTrue(ledger.reserve(scopes, 1200)[0])

    def test_launcher_retry_preserves_single_test_and_attempts(self):
        for side_effect, status, count in (([None], "completed", 1),
            ([smoke.ChatLauncherUnavailable(), None], "completed", 2),
            ([smoke.ChatLauncherUnavailable(), smoke.ChatLauncherUnavailable()], "error", 2)):
            with self.subTest(status=status, count=count):
                events = Queue()
                policy = replace(NIGHT_OPTIONS, launcher_retry_seconds=0)
                with patch.object(smoke, "main", side_effect=side_effect) as browser:
                    run_batch("https://example.invalid", 1, 1, events, product="SELLER",
                              database_path=self.store.path, execution=policy, scenario=("Prompt", []))
                self.assertEqual(browser.call_count, count)
                result = next(value for kind, value in list(events.queue) if kind == "result")
                self.assertEqual(result["status"], status)
                self.assertEqual(result["product"], "SELLER")
                self.assertEqual(len(result["attempts"]), count)
                detail = HistoryStore(self.store).details([result["id"]])[0]
                self.assertEqual(len(detail["attempts"]), count)
                self.assertEqual(detail["settings"]["execution"]["profile"], "Noturno")

    def test_removal_is_atomic_with_dispatch_and_preserves_results(self):
        queue = QueueStore(self.store)
        ref = queue.create({}, ["ativo", "pendente", "encerrado"])
        self.assertTrue(queue.start_item(ref, 1))
        queue.set_item(ref, 3, "completed", {"test": 3})
        self.assertEqual(queue.remove_items(ref, (1, 2, 3)), {2, 3})
        self.assertFalse(queue.start_item(ref, 2))
        self.assertEqual(queue.read(ref)[1][2][3], {"test": 3})

    def test_collection_product_migration_keeps_existing_ids_revisions_and_lineage(self):
        library = Library(self.store)
        source = library.collection("Impressão")
        first = library.save(Prompt("Primeiro", "Texto", product="AUTOSYSTEM", favorite=True), source)
        second = library.save(Prompt("Segundo", "Texto", product="SELLER"), source)
        unknown = library.save(Prompt("Terceiro", "Texto"), source)
        library.migrate_products()
        library.migrate_products()
        ordered = {row[4]: row[0] for row in library.collections(with_product=True)}
        self.assertEqual(len(ordered), 3)
        self.assertEqual(library.prompts(ordered["AUTOSYSTEM"])[0][0], first)
        self.assertEqual(library.prompts(ordered["SELLER"])[0][0], second)
        self.assertEqual(library.prompts(source)[0][0], unknown)
        self.assertTrue(library.versions(first)[0][1].favorite)
        self.assertNotEqual(library.collection("Impressão", product="SELLER"), source)
        with self.assertRaises(ValueError):
            library.save(Prompt("Inválido", "Texto", product="SELLER"), ordered["AUTOSYSTEM"])

    def test_import_bulk_invalid_duplicate_selection_and_rollback(self):
        import json

        payload = [{"titulo": f"Cenário {index}", "tags": ["Ação"], "prompt": f"**Fluxo** {index}\n" + "á" * 7000}
                   for index in range(52)]
        payload.extend(([{"titulo": "Inválido", "prompt": ""}], payload[0]))
        records, simple = import_records(json.dumps(payload, ensure_ascii=False), ".json")
        self.assertTrue(simple)
        self.assertIsNone(records[-2][1])
        prompts = [prompt for _, prompt, _ in records if prompt]
        library = Library(self.store)
        ref = library.collection("Fiscal", product="EMSYS")
        self.assertEqual(library.import_prompts(prompts[:1], ref), (1, 0))
        self.assertEqual(library.import_prompts(prompts, ref), (51, 2))
        self.assertEqual(len(library.prompts(ref)), 52)
        self.assertTrue(all(row[2].product == "EMSYS" for row in library.prompts(ref)))
        self.assertEqual(library.import_prompts(prompts[:1], ref, allow_duplicates=True), (1, 0))
        with self.assertRaises(ValueError):
            library.import_prompts([Prompt("Deve reverter", "Novo"), Prompt("", "Inválido")], ref)
        self.assertFalse(library.prompts(ref, "Deve reverter"))
