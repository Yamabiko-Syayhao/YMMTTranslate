"""模型目录、收藏、术语编辑和翻译提示测试。仅使用内存中的模拟服务。"""

import base64
import json
import os
from threading import Event
from unittest import TestCase, mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import httpx
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLineEdit

import settings
from glossary import effective_glossary, make_term, normalize_terms
from market import PROVIDERS, fetch_models, model_list, service_base
from term_editor import TermForm
from translate import request_body
from ui import MainWindow


class MarketTests(TestCase):
    def test_import_reads_only_16_and_recovers_terms_when_key_is_unavailable(self):
        root = settings.Path("simulated")
        config = root / "YumeMitaTranslate-1.6" / "settings.json"
        with mock.patch.object(
            settings.Path, "is_file", autospec=True, return_value=False
        ) as exists:
            with self.assertRaises(ValueError):
                settings.import_profile(root)
            exists.assert_called_once_with(config)

        payload = dict(
            model="chat",
            api_base="https://example.invalid",
            protected="bad!",
            glossary="配信=直播",
            extra="ignore",
        )
        with (
            mock.patch.object(settings.Path, "is_file", return_value=True),
            mock.patch.object(
                settings.Path, "read_text", autospec=True, return_value=json.dumps(payload)
            ) as read,
        ):
            staged = settings.import_profile(root)
            read.assert_called_once_with(config, "utf-8-sig")
        self.assertTrue(staged["credential_warning"])
        self.assertEqual(staged["api_key"], "")
        self.assertEqual(staged["terms"], [make_term("配信", "直播")])
        self.assertNotIn("extra", staged)

    def test_bad_credentials_are_isolated(self):
        def decrypt(data, decrypt):
            self.assertTrue(decrypt)
            if data == b"unavailable":
                raise OSError("simulated credential error")
            return data

        def encoded(raw):
            return base64.b64encode(raw).decode("ascii")

        payload = dict(
            protected=encoded(b"current"),
            profiles=[
                dict(name="A", protected=encoded(b"unavailable")),
                dict(name="B", protected=encoded(b"working")),
                dict(name="C", protected="invalid!"),
                dict(name="D", protected=123),
            ],
            terms=[make_term("配信", "直播", "活动")],
            disabled_categories=["活动"],
            asr="whisper",
        )
        with (
            mock.patch.object(settings, "home") as home,
            mock.patch.object(settings, "protect", side_effect=decrypt),
        ):
            path = home.return_value / "settings.json"
            path.exists.return_value = True
            path.read_text.return_value = json.dumps(payload)
            loaded = settings.load()
            self.assertTrue(loaded["credential_warning"])
            self.assertEqual(loaded["api_key"], "current")
            self.assertEqual([p["api_key"] for p in loaded["profiles"]], ["", "working", "", ""])
            self.assertEqual(loaded["terms"], payload["terms"])
            self.assertEqual(loaded["disabled_categories"], ["活动"])
            self.assertEqual(loaded["glossary"], "")
            self.assertEqual(loaded["asr"], "whisper")
            self.assertEqual(loaded["whisper_variant"], "small")
            path.read_text.return_value = json.dumps(
                dict(protected=encoded(b"unavailable"), profiles=[payload["profiles"][1]])
            )
            loaded = settings.load()
            self.assertTrue(loaded["credential_warning"])
            self.assertEqual(loaded["api_key"], "")
            self.assertEqual(loaded["profiles"][0]["api_key"], "working")

    def test_only_get_models(self):
        seen = []

        def list_models(request):
            seen.append(
                (
                    str(request.url),
                    request.method,
                    request.headers["Authorization"],
                    request.content,
                )
            )
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "zeta"},
                        {"id": "alpha"},
                        {"id": "alpha"},
                        {"id": "bad\nname"},
                        {"id": "voice", "architecture": {"output_modalities": ["audio"]}},
                    ]
                },
            )

        models = fetch_models(
            "https://example.invalid/api/v1/chat/completions/",
            "test-only",
            transport=httpx.MockTransport(list_models),
        )
        self.assertEqual(
            seen, [("https://example.invalid/api/v1/models", "GET", "Bearer test-only", b"")]
        )
        self.assertEqual([m.id for m in models], ["alpha", "zeta"])

    def test_reject_unsafe_or_ambiguous_base(self):
        for url in (
            "file:///abc",
            "https://name@example.invalid",
            "https://example.invalid?q=x",
            "https://example.invalid/#about",
            "http://my-server.invalid",
            "http://127.0.0.1\\fake",
            "https://example.invalid:99999",
        ):
            with self.assertRaises(ValueError, msg=url):
                service_base(url)
        self.assertEqual(
            service_base("http://localhost:8333/v1/models"), "http://localhost:8333/v1"
        )

    def test_do_not_redirect_or_log_response_contents(self):
        seen = []

        def redirect(request):
            seen.append(request.url.host)
            return httpx.Response(
                302, headers={"Location": "https://other.invalid/"}, text="private info"
            )

        with self.assertRaises(ValueError) as error:
            fetch_models(
                "https://first.invalid", "sensitive", transport=httpx.MockTransport(redirect)
            )
        self.assertEqual(seen, ["first.invalid"])
        self.assertNotIn("private", str(error.exception))
        self.assertNotIn("sensitive", str(error.exception))

    def test_empty_or_unsupported_catalog_falls_back_to_manual_input(self):
        for payload in ([], "invalid", dict(models=[{"title": "missing id"}])):
            with self.assertRaises(ValueError):
                model_list(payload)
        self.assertEqual(model_list({"models": [{"name": "local-chat"}]})[0].id, "local-chat")

    def test_legacy_dictionary(self):
        old = dict(glossary="配信=直播\n古い行\n 桜 = 小樱 \n数式=x=y")
        self.assertEqual(len(normalize_terms(old)), 3)
        self.assertEqual(effective_glossary(old), "配信=直播\n桜=小樱\n数式=x=y")
        with self.assertRaises(ValueError):
            make_term("name\nanother", "x")


class EditorTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = MainWindow({})
        self.window.preferences.click()
        self.dialog = self.window._editor
        self.terms = self.dialog.glossary
        self.app.processEvents()

    def tearDown(self):
        if self.window._editor:
            self.dialog.reject()
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_stage_import_preserves_current_terms_and_cancel_discards_changes(self):
        d = self.dialog
        current = [make_term("桜", "小樱", "人名"), make_term("配信", "直播", "活动", False)]
        d.load(dict(terms=current, disabled_categories=["人名"]))
        legacy = dict(
            engine="api",
            model="demo",
            api_base="https://example.invalid",
            glossary="桜=樱花\n配信=配送\n挨拶=问候\n挨拶=招呼",
        )
        d.stage_import(legacy)
        self.assertEqual(d.values()["model"], "demo")
        self.assertEqual(d.values()["terms"], current + [make_term("挨拶", "招呼")])
        self.assertEqual(d.values()["disabled_categories"], ["人名"])
        self.assertEqual(d.values()["glossary"], "挨拶=招呼")
        self.assertIn("新增 1 条", d.import_note.text())
        self.assertIn("跳过 3 条", d.import_note.text())
        d.stage_import(legacy)
        self.assertEqual(len(d.values()["terms"]), 3)
        self.assertIn("新增 0 条", d.import_note.text())
        d.reject()
        self.assertFalse(self.window._settings.get("terms"))
        self.assertFalse(self.window._settings.get("model"))

    def test_terms_only_import_preserves_connection(self):
        d = self.dialog
        d._pick_service(PROVIDERS["OpenRouter"])
        d.fields["model"].setText("chat")
        d.stage_import(dict(terms=[make_term("桜", "小樱", "人名")]))
        self.assertFalse(d.import_note.isHidden())
        d.accept()
        self.assertEqual(self.window._settings["model"], "chat")
        self.assertEqual(self.window._settings["glossary"], "桜=小樱")

    def test_favorite_placeholder_and_credential_repair(self):
        d = self.dialog
        model = dict(name="Demo", model="chat", api_base="https://example.invalid", api_key="good")
        d.load(dict(model, engine="local", profiles=[model]))
        self.assertEqual(d.saved.currentIndex(), 0)
        d.engine.setCurrentIndex(1)
        self.assertEqual(d.saved.currentIndex(), 1)
        d.saved.setCurrentIndex(0)
        d.saved.activated.emit(0)
        self.assertEqual(d.saved.currentIndex(), 1)
        self.assertEqual(d.star.text(), "移除收藏")
        d.engine.setCurrentIndex(0)
        self.assertEqual(d.saved.currentIndex(), 0)
        d.stage_import(dict(model, api_key="", credential_warning=True))
        self.assertIn("重新填写", d.import_note.text())
        self.assertEqual(d.values()["profiles"], [model])
        QTest.keyClicks(d.fields["api_key"], "replacement")
        self.assertEqual(d.values()["profiles"][0]["api_key"], "replacement")
        d.star.click()
        self.assertEqual(d.values()["profiles"], [])

    def test_search_catalog_save_and_switch(self):
        d = self.dialog
        d._pick_service(PROVIDERS["OpenRouter"])
        d.fields["api_key"].setText("example")
        self.assertEqual(d.fields["api_key"].echoMode(), QLineEdit.EchoMode.Password)
        with mock.patch("preferences.fetch_models", return_value=model_list(["A", "B"])) as query:
            d.refresh.click()
            for _ in range(100):
                QTest.qWait(10)
                if d.refresh.isEnabled():
                    break
            query.assert_called_once_with(PROVIDERS["OpenRouter"], "example")
        d.search.setText("b")
        self.assertTrue(d.catalog.item(0).isHidden())
        d.catalog.setCurrentRow(1)
        self.assertEqual(d.fields["model"].text(), "B")
        d.star.click()
        d._pick_service(PROVIDERS["DeepSeek"])
        self.assertEqual(d.fields["api_key"].text(), "")
        self.assertEqual(d.catalog.count(), 0)
        d.fields["model"].setText("manual")
        d.star.click()
        self.assertEqual(len(d.values()["profiles"]), 2)
        d._use_saved(1)
        self.assertEqual(d.fields["model"].text(), "B")
        self.assertEqual(d.fields["api_key"].text(), "example")
        d.star.click()
        self.assertEqual(len(d.values()["profiles"]), 1)
        d.accept()
        self.assertEqual(self.window._settings["model"], "B")
        self.assertEqual(len(self.window._settings["profiles"]), 1)

    def test_stale_queued_response_is_ignored(self):
        d = self.dialog
        d._pick_service(PROVIDERS["DeepSeek"])
        entered, release, done = Event(), Event(), Event()

        def delayed(*args):
            entered.set()
            release.wait(3)
            done.set()
            return model_list(["from-before"])

        with mock.patch("preferences.fetch_models", side_effect=delayed):
            d.refresh.click()
            self.assertTrue(entered.wait(1))
            d._pick_service(PROVIDERS["OpenRouter"])
            release.set()
            self.assertTrue(done.wait(1))
            QTest.qWait(40)
        self.assertEqual(d.catalog.count(), 0)
        self.assertTrue(d.refresh.isEnabled())

    def test_category_and_individual_switches_reach_prompt(self):
        terms = [
            make_term("配信", "直播", "活动"),
            make_term("放送", "广播", "活动", False),
            make_term("桜", "小樱", "人名"),
        ]
        d = self.dialog
        d.load({"terms": terms})
        d.tab_buttons.button(1).click()
        g = self.terms
        g.group.setCurrentIndex(g.group.findData("活动"))
        self.assertTrue(g.table.isRowHidden(2))
        g.enabled.click()
        settings = d.values()
        self.assertEqual(settings["glossary"], "桜=小樱")
        settings.update(target="简体中文", model="demo", api_base="https://example.invalid")
        payload = request_body(settings, "A", "配信放送桜", [], True)
        self.assertEqual(json.loads(payload["messages"][-1]["content"])["术语"], {"桜": "小樱"})
        g.enabled.click()
        self.assertEqual(d.values()["glossary"], "配信=直播\n桜=小樱")
        g.table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(d.values()["glossary"], "桜=小樱")
        g.group.setCurrentIndex(0)
        g.search.setText("小樱")
        self.assertTrue(g.table.isRowHidden(0))
        self.assertFalse(g.table.isRowHidden(2))
        d.reject()
        self.assertFalse(self.window._settings.get("glossary"))

    def test_edit_and_bulk_paste(self):
        g = self.terms
        editor = TermForm(g, bulk=True)
        editor.category.setCurrentText("直播")
        editor.entries.setPlainText("画面=画面\n配信=直播")
        editor.accept()
        self.assertEqual(len(editor.result_rows), 2)
        g.load(dict(terms=editor.result_rows))
        editor = TermForm(g, bulk=True)
        editor.category.setCurrentText("直播")
        editor.entries.setPlainText("新词=译文\n配信=冲突")
        editor.accept()
        self.assertFalse(editor.result_rows)
        self.assertIn("第 2 条", editor.feedback.text())
        self.assertEqual(g.values()["glossary"], "画面=画面\n配信=直播")
        g.table.selectRow(0)
        g.remove.click()
        self.assertEqual(g.values()["glossary"], "配信=直播")
