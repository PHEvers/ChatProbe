import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from src.chatprobe.desktop_keys import GroqKeyAccess, GroqKeyForm, groq_connection
from src.chatprobe.groq_api import GroqError
from src.chatprobe.provider_catalog import LEGACY_GROQ, ProviderCatalog
from src.chatprobe.providers import PRESETS, ProviderError, ProviderProfile


class GroqSetupTests(unittest.TestCase):
    def test_saved_key_takes_precedence_and_keeps_the_windows_namespace(self):
        credentials = Mock()
        credentials.get.return_value = "legacy"
        access = GroqKeyAccess(credentials, None)
        self.assertEqual(access.key(), "legacy")
        self.assertTrue(access.save_verified("gsk_example"))
        credentials.save.assert_called_once_with("groq", "gsk_example")
        self.assertEqual(access.key(), "gsk_example")

    def test_windows_refusal_allows_the_verified_key_for_this_session(self):
        credentials = Mock()
        credentials.save.side_effect = OSError()
        access = GroqKeyAccess(credentials, None)
        self.assertFalse(access.save_verified("gsk_ephemeral"))
        self.assertEqual(access.key(), "gsk_ephemeral")

    def test_reuses_only_keys_for_the_official_groq_endpoint(self):
        with TemporaryDirectory() as folder:
            catalog = ProviderCatalog(path=Path(folder) / "providers.json")
            other = ProviderProfile("other", "OpenAI", *PRESETS["OpenAI"], model="model")
            catalog.upsert(other)
            catalog.set_default(other.id)
            catalog.set_key(other, "other-key")
            access = GroqKeyAccess(None, catalog)
            self.assertEqual(access.key(), "")
            catalog.set_key(catalog.profiles[LEGACY_GROQ], "gsk_reused")
            self.assertEqual(access.key(), "gsk_reused")

    def test_rejects_bearer_and_xai_keys(self):
        with self.assertRaises(ValueError):
            groq_connection("Bearer gsk_example")
        with self.assertRaises(GroqError):
            groq_connection("xai-example")
        self.assertEqual(groq_connection("gsk_example").profile.base_url, PRESETS["Groq"][1])

    def test_a_rejected_key_does_not_replace_the_working_key(self):
        form = Mock()
        form.pending = None
        form.key_entry.get.return_value = "gsk_invalid"
        with patch("src.chatprobe.desktop_keys.Thread") as thread, patch(
            "src.chatprobe.desktop_keys.Provider.check_connection", side_effect=ProviderError("auth"),
        ):
            thread.side_effect = lambda *, target, daemon: Mock(start=target)
            GroqKeyForm.validate_and_save(form)
        GroqKeyForm.finish(form, "gsk_invalid")
        form.access.save_verified.assert_not_called()
        self.assertIn("recusou", form.message.set.call_args.args[0])

    def test_an_accepted_key_is_saved_and_removed_from_the_form(self):
        form = Mock()
        form.pending = None
        form.key_entry.get.return_value = "gsk_example"
        with patch("src.chatprobe.desktop_keys.Thread") as thread, patch(
            "src.chatprobe.desktop_keys.Provider.check_connection",
        ) as check:
            thread.side_effect = lambda *, target, daemon: Mock(start=target)
            GroqKeyForm.validate_and_save(form)
        form.access.save_verified.assert_not_called()
        check.assert_called_once()
        GroqKeyForm.finish(form, "gsk_example")
        form.access.save_verified.assert_called_once_with("gsk_example")
        form.key_entry.delete.assert_called_once_with(0, "end")
