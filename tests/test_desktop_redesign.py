import json
import unittest
from dataclasses import replace
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from src.chatprobe import desktop_preferences as prefs
from src.chatprobe.browser import smoke
from src.chatprobe.browser.version import RELEASE_LABEL, VERSION, load_release_label, load_version, windows_resource
from src.chatprobe.runner.batch import run_test
from src.chatprobe.runner.reports import legacy_conversation


class ReleaseTests(unittest.TestCase):
    def test_same_version_can_be_loaded_from_bundle_root_and_windows_metadata(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "VERSION").write_text(RELEASE_LABEL + "\n", encoding="ascii")
            self.assertEqual(load_release_label(root), RELEASE_LABEL)
            self.assertEqual(load_version(root), VERSION)
            resource = windows_resource(load_version(root))
            self.assertIn(f"StringStruct('ProductVersion', {VERSION!r})", resource)
            self.assertIn(f"prodvers={(*map(int, VERSION.split('.')), 0)}", resource)
            (root / "VERSION").write_text("release one", encoding="ascii")
            with self.assertRaises(ValueError):
                load_version(root)

    def test_report_version_preserves_array_and_turn_shape(self):
        def execute(*args, turns, **kwargs):
            turns.append({"message": "Cliente", "replies": ["Chatbot"]})

        with patch.object(smoke, "main", side_effect=execute):
            result = run_test(1, "https://example.invalid", ("Cliente", []), "", None, Event(), Queue())
        report = json.loads(json.dumps(legacy_conversation(result)))
        self.assertEqual(report[0]["test_metadata"]["application_version"], VERSION)
        self.assertEqual(report[0]["replies"], ["Chatbot"])

    def test_legacy_appearance_and_prompt_order_survive_title_migration(self):
        long_prompt = "\n   Teste com acentuação e uma pausa\n" * 1000
        with TemporaryDirectory() as directory, patch.object(prefs, "SETTINGS_FILE", Path(directory) / "settings.json"):
            prefs.SETTINGS_FILE.write_text(json.dumps(
                {"dark_mode": True, "night_prompts": [long_prompt, "Segundo"], "mode": "Ollama"}), encoding="utf-8")
            legacy = prefs.load_preferences()
            self.assertTrue(legacy.dark_mode)
            self.assertEqual(legacy.night_prompts, (long_prompt, "Segundo"))
            self.assertEqual(legacy.night_prompt_titles, ())
            prefs.save_preferences(replace(legacy, night_prompt_titles=("Primeiro", "Segundo")))
            loaded = prefs.load_preferences()
            self.assertEqual(loaded.night_prompts, legacy.night_prompts)
            self.assertEqual(loaded.night_prompt_titles, ("Primeiro", "Segundo"))
            self.assertTrue(loaded.dark_mode)


class TkTests(unittest.TestCase):
    def setUp(self):
        try:
            import tkinter as tk
        except ImportError:
            self.skipTest("Tk indisponível.")
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("Sessão gráfica indisponível.")
        self.addCleanup(self.root.destroy)
        self.root.geometry("800x620")

    def test_provider_dialogs_follow_theme_and_test_the_expected_key(self):
        import tkinter as tk
        from types import SimpleNamespace

        from src.chatprobe.desktop_providers import CredentialDialog, ProviderManager
        from src.chatprobe.desktop_theme import DesktopTheme
        from src.chatprobe.provider_catalog import ProviderCatalog
        from src.chatprobe.providers import Provider, ProviderError

        with TemporaryDirectory() as directory:
            theme = DesktopTheme(self.root)
            dark = theme.apply(True)
            catalog = ProviderCatalog(path=Path(directory) / "providers.json", legacy_mode="Groq")
            profile = catalog.profiles[catalog.default]
            catalog.set_credential(profile, "Chave de teste", "gsk_fake_saved")
            manager = ProviderManager(self.root, catalog, lambda: None)
            self.root.update()
            self.assertEqual(manager.cget("background"), dark["canvas"])

            def run_now(*, target, daemon):
                return SimpleNamespace(start=target)

            with patch("src.chatprobe.desktop_providers.Thread", side_effect=run_now), patch.object(
                Provider, "list_models", autospec=True, return_value=["test-model"],
            ) as request:
                manager.probe("connection")
                manager.after_cancel(manager.poll_timer)
                manager.poll()
                self.assertEqual(request.call_args.args[0].key, "gsk_fake_saved")
                self.assertEqual(manager.fields["model"].cget("values"), ("test-model",))
                self.assertIn("Chave de teste", manager.status.get())
                manager.fields["key"].insert(0, "gsk_fake_draft")
                manager.probe("connection")
                manager.after_cancel(manager.poll_timer)
                manager.poll()
                self.assertEqual(request.call_args.args[0].key, "gsk_fake_draft")
                self.assertEqual(manager.preset.get(), "Groq")

                dialog = CredentialDialog(manager, catalog, profile, None, initial_key="gsk_fake_candidate")
                self.root.update()
                self.assertEqual(dialog.cget("background"), dark["canvas"])
                light = theme.apply(False)
                self.root.update()
                self.assertEqual(manager.cget("background"), light["canvas"])
                self.assertEqual(dialog.cget("background"), light["canvas"])

                def finish_probe():
                    done = tk.BooleanVar(self.root)
                    self.root.after(140, lambda: done.set(True))
                    self.root.wait_variable(done)

                dialog.test()
                finish_probe()
                self.assertEqual(request.call_args.args[0].key, "gsk_fake_candidate")
                self.assertIn("Salvar chave", dialog.status.get())
                selected = dialog.rows.get_children()[0]
                dialog.rows.selection_set(selected)
                dialog.select()
                request.side_effect = ProviderError("auth")
                dialog.test()
                finish_probe()
                self.assertEqual(request.call_args.args[0].key, "gsk_fake_saved")
                self.assertIn("o provedor recusou a chave", dialog.status.get())
                self.assertNotIn("gsk_fake", dialog.status.get())
                dialog.destroy()
            manager.destroy()

    def test_expanded_editor_preserves_unicode_title_and_whitespace(self):
        from src.chatprobe.desktop_prompt import PromptEditor
        from src.chatprobe.desktop_theme import DesktopTheme

        theme = DesktopTheme(self.root)
        editor = PromptEditor(self.root)
        editor.pack(fill="both", expand=True)
        editor.apply_palette(theme.apply(True))
        original = "  Ação e informações especiais ☀\n" * 5000
        editor.set_value(original, "Roteiro extenso")
        editor.set_ai_mode(True)
        self.root.update()
        enlarged = editor.expand()
        self.root.update()
        self.assertEqual(enlarged.value(), original)
        enlarged.text.insert("end", "\n Versão final  ")
        popup = enlarged.winfo_toplevel()
        next(child for child in popup.winfo_children() if child.winfo_class() == "TButton").invoke()
        self.assertEqual(editor.value(), original + "\n Versão final  ")
        self.assertEqual(editor.title_var.get(), "Roteiro extenso")
        self.assertIn("tokens estimados", editor.stats.cget("text"))
        self.assertIsNone(editor.expanded)

    def test_queue_reorder_preserves_original_contents_and_freezes_controls(self):
        from src.chatprobe.desktop_night_queue import NightQueue

        saved = []
        first = "   Ação\n\n" * 1000
        queue = NightQueue(self.root, (first, "Próximo"),
                           lambda *value: bool(saved.append(value) or True), lambda message: None,
                           titles=("Longo", "Breve"))
        queue.pack(fill="both", expand=True)
        queue.load_prompt(1)
        current = queue.ids[1]
        queue.update_attempt(current, 2)
        self.assertEqual(queue.items.selection(), (current,))
        self.assertIn("Tentativa 2/2", queue.items.item(current, "text"))
        queue.move_prompt(-1)
        self.assertEqual(saved[-1], (("Próximo", first), ("Breve", "Longo"), (None, None)))
        queue.set_running(True)
        self.assertEqual(queue.editor.cget("state"), "disabled")
        self.assertTrue(queue.down.instate(["disabled"]))

    def test_conversation_allows_selection_and_expanded_copy(self):
        from src.chatprobe.desktop_conversation import ConversationView
        from src.chatprobe.desktop_theme import DesktopTheme

        view = ConversationView(self.root)
        view.pack(fill="both", expand=True)
        view.apply_palette(DesktopTheme(self.root).apply(False))
        view.show([{"message": "Oi\n   cliente", "replies": ["  Resposta"]}])
        view.select_all()
        self.assertIn("Oi\n   cliente", view.text.get("sel.first", "sel.last"))
        expanded = view.expand()
        self.assertEqual(expanded.messages, view.messages)
        expanded.copy()
        self.assertIn("CHATBOT:\n\n  Resposta", self.root.clipboard_get())


    def test_conversation_search_can_navigate_and_keep_the_full_transcript(self):
        from src.chatprobe.desktop_conversation import ConversationView
        from src.chatprobe.desktop_theme import DesktopTheme

        view = ConversationView(self.root, searchable=True)
        view.pack(fill="both", expand=True)
        view.apply_palette(DesktopTheme(self.root).apply(True))
        view.show([{"message": "Rejeição na emissão",
                    "replies": ["Confira a rejeição", "Verifique também o cadastro"]}])
        self.root.update()
        view.query.set("REJEICAO")
        self.assertEqual(view.matches, [0, 1])
        self.assertEqual(view.search_count.cget("text"), "1/2")
        view.move_match(1)
        self.assertEqual(view.search_count.cget("text"), "2/2")
        view.toggle_selection()
        self.assertEqual(len(view.text.tag_ranges("search_match")), 4)
        view.copy()
        self.assertIn("Verifique também o cadastro", self.root.clipboard_get())
        view.query.set("cadastro inexistente")
        self.assertEqual(view.search_count.cget("text"), "Nenhum")
        self.assertTrue(view.search_next.instate(["disabled"]))

    def test_small_window_keeps_primary_actions_and_execution_states(self):
        from app import desktop
        from src.chatprobe.provider_catalog import ProviderCatalog
        from src.chatprobe.runner.batch import BatchControl

        self.root.tk.call("tk", "scaling", 5 / 3)
        with TemporaryDirectory() as directory:
            path = Path(directory)
            with patch.object(prefs, "SETTINGS_FILE", path / "settings.json"), patch.object(
                desktop, "DEFAULT_DATABASE", path / "tests.sqlite3",
            ), patch.object(desktop, "ProviderCatalog", side_effect=lambda *args, **kwargs: ProviderCatalog(
                *args, **kwargs, path=path / "providers.json",
            )):
                window = desktop.ChatProbeWindow(self.root)
                self.root.geometry("800x620")
                self.root.update()
                self.assertEqual(window.mode, desktop.GROQ_MODE)
                window.open_groq_settings()
                self.root.update()
                self.assertTrue(window.groq_setup.key_entry.winfo_ismapped())
                self.assertEqual(window.advanced_panel.winfo_manager(), "")
                window.tabs.select(window.test_tab)
                self.root.update()
                self.assertLess(window.prompt_editor.winfo_rootx(), window.conversation.winfo_rootx())
                self.assertGreaterEqual(window.expand_conversation.winfo_width(),
                                        window.expand_conversation.winfo_reqwidth())
                self.assertTrue(window.conversation.search_entry.winfo_ismapped())
                self.assertTrue(window.run_button.winfo_ismapped())
                self.assertEqual(window.test_execution_badge.cget("text"), "Pronto para iniciar")
                self.assertLess(window.test_scroll.canvas.yview()[1], 1.0)
                window.test_scroll.canvas.yview_moveto(1)
                self.root.update()
                self.assertTrue(window.run_button.winfo_viewable())
                window.advanced_providers.set(True)
                window.toggle_advanced_providers()
                window.switch_mode(desktop.AI_MODE)
                self.assertEqual(window.prompt_editor.scenario_label.cget("text"), "Prompt inicial")
                self.assertIn("tokens estimados", window.prompt_editor.estimate.cget("text"))
                window.prompt_editor.set_value("Relate o problema.", "Cupom")
                window.prompt_editor.clear_button.invoke()
                self.assertEqual(window.prompt_editor.value(), "")
                self.assertEqual(window.prompt_editor.title_var.get(), "Cupom")
                window.prompt_editor.text.edit_undo()
                self.assertEqual(window.prompt_editor.value(), "Relate o problema.")
                window.test_library_button.invoke()
                self.assertIs(window.tabs.select(), window.library_tab)
                window.tabs.select(window.test_tab)
                window.test_scroll.canvas.yview_moveto(0)
                window.active_prompt_title = ""
                window.queue_row_ids = {}
                titles = {3: "Primeiro resultado", 9: "Falha de homologação"}
                for number, title in titles.items():
                    window.add_result({"test": number, "title": title, "status": "completed" if number == 3 else "error",
                                       "detail": "", "turns": [{"message": "Olá", "replies": ["Oi"]}],
                                       "duration_seconds": 154, "token_usage": {"total_tokens": 3240}})
                self.root.update()
                self.assertEqual(window.result_position.get(), "Resultado 1 de 2")
                self.assertEqual(window.result_metrics.cget("text"), "02:34 · 3.240 tokens · 2 mensagens")
                self.assertEqual(window.result_strip.statuses, ["completed", "error"])
                track = window.result_strip
                track.event_generate("<Motion>", x=3 * track.winfo_width() // 4, y=6)
                track.event_generate("<Button-1>", x=3 * track.winfo_width() // 4, y=6)
                self.assertEqual(window.result_field.get(), "09 — Falha de homologação")
                window.first_result.invoke()
                window.last_result.invoke()
                self.assertEqual(window.result_field.get(), "09 — Falha de homologação")
                self.assertTrue(window.next_result.instate(["disabled"]))
                window.add_result({"test": 2, "title": "Chegou depois", "status": "completed",
                                   "detail": "", "turns": []})
                self.assertEqual(window.result_field.get(), "09 — Falha de homologação")
                self.assertEqual(window.result_position.get(), "Resultado 3 de 3")
                window.first_result.invoke()
                self.assertEqual(window.result_field.get(), "02 — Chegou depois")
                self.assertTrue(window.previous_result.instate(["disabled"]))
                self.assertFalse(window.total_field.winfo_ismapped())
                window.options_button.invoke()
                self.root.update()
                self.assertTrue(window.total_field.winfo_ismapped())
                window.options_button.invoke()
                window.hourly_ruler.set(0)
                window.apply_hourly_preset()
                self.assertEqual(prefs.load_preferences().execution["tokens_per_minute"], 2_000)
                window.tabs.token_meter.set_usage(4000, 1, 10_000)
                self.assertEqual(window.tabs.token_meter.value.cget("text"), "≈ 4.000 / 10.000")
                self.assertTrue(window.tabs.token_meter.winfo_ismapped())
                self.assertTrue(window.tabs.pages[window.settings_tab].winfo_ismapped())
                window.tabs.select(window.library_tab)
                self.root.update()
                editor_panel = window.library.editor.master
                save_buttons = [button for row in editor_panel.winfo_children()
                                for button in row.winfo_children()
                                if button.winfo_class() == "TButton" and button.cget("text") == "Salvar prompt"]
                self.assertEqual(len(save_buttons), 1)
                self.assertTrue(save_buttons[0].winfo_ismapped())
                library = window.library
                menu = library.collections_menu
                menu.post(library.collections_button.winfo_rootx(), library.collections_button.winfo_rooty())
                self.assertEqual(menu.index("end"), 0)
                self.assertEqual(menu.entrycget(0, "label"), "Criar coleção")
                menu.unpost()
                menu.invoke(0)
                self.root.update()
                self.assertTrue(library.inline.winfo_viewable())
                self.assertIs(library.inline.winfo_toplevel(), self.root)
                fields = library.inline.body.winfo_children()
                next(field for field in fields if field.winfo_class() == "TEntry").insert(0, "Cupons")
                next(field for field in fields if field.winfo_class() == "TCombobox").set("AUTOSYSTEM")
                save_collection = next(button for button in fields if button.winfo_class() == "TButton")
                self.assertGreaterEqual(save_collection.winfo_height(), save_collection.winfo_reqheight())
                save_collection.invoke()
                self.root.update()
                group = library.groups[library.group.get()]
                self.assertTrue(group)
                self.assertEqual(library.collection_data[group][0], "Cupons")
                self.assertFalse(library.inline.winfo_ismapped())
                library.update_collection_menu()
                self.assertEqual(menu.entrycget(2, "label"), "Editar coleção")
                menu.invoke(2)
                fields = library.inline.body.winfo_children()
                name = next(field for field in fields if field.winfo_class() == "TEntry")
                name.insert("end", " fiscais")
                next(button for button in fields if button.winfo_class() == "TButton").invoke()
                self.assertEqual(library.collection_data[group][0], "Cupons fiscais")
                product = library.fields["product"]
                self.assertEqual(tuple(product["values"])[1:], smoke.PRODUCT_OPTIONS)
                library.editor.set_value("Rascunho")
                expanded = library.editor.expand()
                self.assertIs(expanded.winfo_toplevel(), self.root)
                expanded.text.insert("end", " preservado")
                library.inline.back.invoke()
                self.assertEqual(library.editor.value(), "Rascunho preservado")
                library.edit_filters()
                self.root.update()
                apply_filters = next(button for row in library.inline.body.winfo_children()
                                     for button in row.winfo_children()
                                     if button.winfo_class() == "TButton" and button.cget("text") == "Aplicar filtros")
                self.assertGreaterEqual(apply_filters.winfo_height(), apply_filters.winfo_reqheight())
                library.inline.back.invoke()
                library.new_draft()
                self.assertEqual(library.inline.title.cget("text"), "Alterações no prompt")
                library.inline.back.invoke()
                self.assertEqual(library.editor.value(), "Rascunho preservado")
                for title, chosen in (("Primeiro", "AUTOSYSTEM"), ("Segundo", "AUTOSYSTEM")):
                    library.editor.set_value("Relate o erro do cupom.", title)
                    product.set(chosen)
                    save_buttons[0].invoke()
                    self.root.update()
                    self.assertEqual(library.editor.value(), "")
                    self.assertEqual(library.editor.title_var.get(), "")
                    self.assertEqual(product.get(), chosen)
                    self.assertIsNone(library.identifier)
                    self.assertEqual(library.groups[library.group.get()], group)
                self.assertEqual(len(library.library.prompts(group)), 2)
                source = path / "importacao.json"
                source.write_text('[{"titulo":"Terceiro","tags":[],"prompt":"Novo cenário"}]', encoding="utf-8")
                with patch("src.chatprobe.desktop_library.filedialog.askopenfilename", return_value=str(source)):
                    library.import_file(json_only=True)
                self.root.update()
                self.assertEqual(library.inline.title.cget("text"), "Prévia da importação")
                self.assertIs(library.inline.winfo_toplevel(), self.root)
                confirm_import = next(button for row in library.inline.body.winfo_children()
                                      for button in row.winfo_children()
                                      if button.winfo_class() == "TButton" and button.cget("text") == "Importar selecionados")
                self.assertGreaterEqual(confirm_import.winfo_height(), confirm_import.winfo_reqheight())
                library.inline.back.invoke()
                self.assertEqual(len(library.library.prompts(group)), 2)
                window.mode_field.set(desktop.AI_MODE)
                window.change_mode(None)
                window.tabs.select(list(window.tabs.pages)[1])
                self.root.update()
                for control in (window.night_queue.save_button, window.night_queue.prompt_editor.expander,
                                window.night_run_button, window.schedule_button, window.load_collection_button):
                    self.assertTrue(control.winfo_ismapped())
                    self.assertGreaterEqual(control.winfo_height(), control.winfo_reqheight(), control.cget("text"))
                window.load_collection_button.invoke()
                self.root.update()
                self.assertTrue(window.queue_inline.winfo_viewable())
                self.assertIs(window.queue_inline.winfo_toplevel(), self.root)
                add = next(button for button in window.queue_inline.body.winfo_children()
                           if button.winfo_class() == "TButton" and button.cget("text") == "Adicionar à fila")
                add.invoke()
                self.root.update()
                self.assertFalse(window.queue_inline.winfo_ismapped())
                self.assertEqual(window.night_queue.titles, ("Primeiro", "Segundo"))
                self.assertEqual([item["library_product"] for item in window.night_queue.origins],
                                 ["AUTOSYSTEM", "AUTOSYSTEM"])
                window.run_control = BatchControl()
                window.set_running(True)
                window.toggle_pause()
                self.assertEqual(window.indicators.state.get(), "Pausado")
                self.assertEqual(window.test_execution_badge.cget("text"), "Pausado")
                self.assertTrue(window.prompt_editor.clear_button.instate(["disabled"]))
                self.assertEqual(window.pause_buttons[0]["text"], "Retomar")
                window.toggle_pause()
                self.assertEqual(window.indicators.state.get(), "Em execução")
                window.stop_batch()
                self.assertTrue(window.stop_buttons[0].instate(["disabled"]))
                self.assertTrue(window.night_run_button.instate(["disabled"]))
