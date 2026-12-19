"""用临时目录、假权重和模拟 HTTP 验证 1.7 数据管理，全程不读取实际配置。"""

import io
import json
import os
import re
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase, mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox, QScrollArea

import data_dialogs
import resources
import settings
from appearance import DEFAULTS, color_scheme, stylesheet
from glossary import make_term
from translate import request_body


class DataFixture(TestCase):
    """屏蔽环境路径、发布包和网络，所有可删除的文件都创建在本例专用目录内。"""

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.user = root / "user"
        self.app = root / "portable" / "app"
        self.bundled = root / "portable" / "models" / "whisper-small"
        self.outside = root / "other"
        self.name = "fake-encoder.onnx"
        self.payload = b"0123456789"
        size = len(self.payload)
        self.enterContext(mock.patch.dict(os.environ, YMMT17_HOME=str(self.user)))
        for module in (resources, data_dialogs, settings):
            self.enterContext(mock.patch.object(module, "home", return_value=self.user))
        self.enterContext(
            mock.patch.multiple(
                resources,
                APP=self.app,
                BUNDLED=self.bundled,
                CHUNK=4,
                FILES={self.name: (size, sha256(self.payload).hexdigest())},
                TOTAL=size,
            )
        )
        self.enterContext(mock.patch.object(data_dialogs, "TOTAL", size))
        self.http = self.enterContext(
            mock.patch.object(
                resources, "urlopen", side_effect=AssertionError("没有准备 HTTP 模拟响应")
            )
        )
        self.destination = self.user / "models" / "whisper-small" / self.name
        self.partial = self.user / "cache" / (self.name + ".part")
        self.config = self.user / "settings.json"
        self.history = self.user / "translations" / "听译-20261219-080000.txt"

    @staticmethod
    def create(path, data=b"sample"):
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(data)
        return path


class CleanupTests(DataFixture):
    def test_categories_protect_unmanaged_and_unselected_files(self):
        bundle = self.create(self.bundled / self.name)
        history = self.create(self.history)
        downloaded = self.create(self.destination)
        partial = self.create(self.partial)
        settings_file = self.create(self.config)
        temp = self.create(self.user / "settings.333.tmp")
        preserved = [
            self.create(self.outside / self.history.name),
            self.create(history.parent / "个人翻译.txt"),
            self.create(history.parent / "听译-记录.md"),
            self.create(downloaded.parent / "自备模型.bin"),
            self.create(partial.parent / "other.part"),
            self.create(self.user / "settings.manual.tmp"),
        ]
        # 缺少 .portable 标记时，开发目录中的模型不应进入清理清单。
        self.assertNotIn("bundle", resources.inventory())
        self.create(self.app / ".portable", b"1.7.0")
        snapshot = resources.inventory()
        self.assertEqual({e.path for e in snapshot["cache"]}, {partial, temp})
        self.assertEqual([e.path for e in snapshot["history"]], [history])
        removed, problems = resources.clean(snapshot, {"download", "history"})
        self.assertEqual((removed, problems), (2 * len(b"sample"), []))
        self.assertFalse(history.exists())
        self.assertFalse(downloaded.exists())
        for path in [bundle, partial, temp, settings_file, *preserved]:
            self.assertEqual(path.read_bytes(), b"sample")
        _, problems = resources.clean(snapshot, {"cache", "bundle", "settings"})
        self.assertFalse(problems)
        self.assertTrue(all(not p.exists() for p in (partial, temp, bundle, settings_file)))
        self.assertTrue(all(p.is_file() for p in preserved))

    def test_snapshot_does_not_authorize_later_changes_or_foreign_paths(self):
        self.create(self.history)
        snapshot = resources.inventory()
        self.history.write_bytes(b"changed after preview")
        later = self.create(self.history.parent / "听译-新记录.txt")
        outside = self.create(self.outside / self.history.name)
        snapshot["history"].append(resources._info(outside))
        removed, errors = resources.clean(snapshot, {"history"})
        self.assertEqual(removed, 0)
        self.assertCountEqual(errors, [outside, self.history])
        self.assertTrue(all(p.exists() for p in (self.history, later, outside)))

    def test_linked_directories_are_excluded_without_following_them(self):
        self.create(self.history)
        self.create(self.partial)
        snapshot = resources.inventory()
        # 不需要提升权限创建实际联接，模拟目录在预览后被替换为联接的情形。
        with mock.patch.object(Path, "is_junction", lambda p: p == self.user):
            self.assertFalse(any(resources.inventory().values()))
            removed, errors = resources.clean(snapshot, {"history", "cache"})
            self.assertEqual(removed, 0)
            self.assertCountEqual(errors, [self.history, self.partial])
            with self.assertRaises(OSError):
                resources.install_whisper()
        self.http.assert_not_called()
        self.assertTrue(self.history.exists())
        self.assertTrue(self.partial.exists())


class DownloadTests(DataFixture):
    def respond(self, request, timeout):
        """响应小型分块请求，保留真实的范围判断、写入和散列校验。"""
        self.assertGreater(timeout, 0)
        self.assertIn(resources.REVISION, request.full_url)
        part = request.get_header("Range")
        match = re.fullmatch(r"bytes=(\d+)-(\d+)", part)
        self.assertIsNotNone(match)
        first, last = map(int, match.groups())
        data = io.BytesIO(self.payload[first : last + 1])
        data.status = 206
        data.getheader = lambda name: f"bytes {first}-{last}/{len(self.payload)}"
        return data

    def test_variant_import_and_clean_only_local_copy(self):
        filename = "large-v3-encoder.int8.onnx"
        metadata = {"files": {filename: (10, sha256(self.payload).hexdigest())}}
        with mock.patch.dict(resources.CATALOG, {"large-v3": metadata}):
            self.create(self.bundled / self.name, self.payload)
            original = self.create(self.outside / filename, self.payload)
            folder = resources.whisper_folder("large-v3")
            self.assertNotEqual(folder, self.bundled)
            progress = []
            resources.install_whisper(
                source=self.outside, variant="large-v3", progress=progress.append
            )
            self.assertEqual(progress, [4, 8, 10])
            self.assertTrue(resources.complete(folder, "large-v3"))
            self.assertEqual(
                resources.clean(resources.inventory(), {"download:large-v3"}), (10, [])
            )
            self.assertTrue(original.is_file())
            self.assertTrue((self.bundled / self.name).is_file())
            self.assertFalse((folder / filename).exists())
            self.http.assert_not_called()

    def test_portable_optional_model_can_be_removed_independently(self):
        filename = "large-v3-encoder.int8.onnx"
        metadata = {"files": {filename: (10, sha256(self.payload).hexdigest())}}
        with mock.patch.dict(resources.CATALOG, {"large-v3": metadata}):
            self.create(self.app / ".portable", b"1.7.0")
            folder = self.bundled.parent / "whisper-large-v3"
            self.create(folder / filename, self.payload)
            small = self.create(self.bundled / self.name, self.payload)
            self.assertEqual(resources.whisper_folder("large-v3"), folder)
            self.assertEqual(resources.clean(resources.inventory(), {"bundle:large-v3"}), (10, []))
            self.assertTrue(small.is_file())
            self.assertFalse((folder / filename).exists())

    def test_import_rejects_missing_or_wrong_weights_without_destroying_cache(self):
        self.create(self.partial, b"1234")
        with self.assertRaises(ValueError):
            resources.install_whisper(source=self.outside)
        self.create(self.outside / self.name, b"x" * 10)
        with self.assertRaisesRegex(ValueError, "校验"):
            resources.install_whisper(source=self.outside)
        self.assertFalse(self.destination.exists())
        self.assertEqual(self.partial.read_bytes(), b"1234")
        self.http.assert_not_called()

    def test_background_whitelist(self):
        folder = self.user / "backgrounds"
        original = self.create(folder / "my_photo.jpg")
        self.create(folder / "main.jpg")
        self.create(folder / "caption.jpg")
        removed, errors = resources.clean(resources.inventory(), {"backgrounds"})
        self.assertEqual((removed, errors), (12, []))
        self.assertTrue(original.is_file())

    def test_cancel_resume_then_reuse_verified_model(self):
        self.http.side_effect = self.respond
        stop = Event()
        with self.assertRaises(InterruptedError):
            resources.install_whisper(stop=stop, progress=lambda n: stop.set() if n >= 4 else None)
        self.assertEqual(self.partial.read_bytes(), self.payload[:4])
        self.assertFalse(self.destination.exists())
        self.http.reset_mock()
        progress = []
        resources.install_whisper(progress=progress.append)
        ranges = [call.args[0].get_header("Range") for call in self.http.call_args_list]
        self.assertCountEqual(ranges, ["bytes=4-7", "bytes=8-9"])
        self.assertEqual(progress, [4, 8, 10])
        self.assertEqual(self.destination.read_bytes(), self.payload)
        self.assertFalse(self.partial.exists())
        self.assertTrue(resources.complete(resources.whisper_folder()))
        self.assertEqual(resources.whisper_folder(), self.destination.parent)
        self.http.reset_mock()
        resources.install_whisper()
        self.http.assert_not_called()

    def test_misaligned_cache_restarts_and_bad_range_is_rejected(self):
        self.create(self.partial, b"abc")

        def invalid(request, timeout):
            reply = self.respond(request, timeout)
            reply.getheader = lambda name: "bytes 2-3/10"
            return reply

        self.http.side_effect = invalid
        with self.assertRaises(OSError):
            resources.install_whisper()
        self.assertFalse(self.destination.exists())
        self.assertEqual(self.partial.read_bytes(), b"")
        self.http.side_effect = self.respond
        resources.install_whisper()
        self.assertEqual(self.destination.read_bytes(), self.payload)

    def test_bad_digest_never_replaces_existing_file(self):
        self.create(self.destination, b"original")
        self.create(self.partial, b"notamodel!")
        with self.assertRaisesRegex(OSError, "校验"):
            resources.install_whisper()
        self.http.assert_not_called()
        self.assertEqual(self.destination.read_bytes(), b"original")
        self.assertFalse(self.partial.exists())


class DialogTests(DataFixture):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QApplication.instance() or QApplication([])

    def dialog(self, typ, *args):
        window = typ(None, *args)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        return window

    def test_cleanup_rendered_colors_and_mouse_preview(self):
        """直接对渲染后的像素作检查，防止滚动区域再次盖上系统默认的浅色背景。"""
        from ui import MainWindow

        self.create(self.partial)
        for theme in ("dark", "light", "standalone", "background"):
            with self.subTest(theme=theme):
                light = theme == "light"
                palette = color_scheme(light)
                parent = None
                if theme != "standalone":
                    parent = MainWindow({"appearance": {"theme": theme}})
                    self.addCleanup(parent.deleteLater)
                    self.addCleanup(parent.close)
                    if theme == "background":
                        parent._backdrop.image = QImage(16, 16, QImage.Format.Format_RGB32)
                        parent._backdrop.image.fill(QColor("white"))
                    parent.show()
                dialog = data_dialogs.CleanupDialog(parent)
                self.addCleanup(dialog.deleteLater)
                self.addCleanup(dialog.close)
                if not parent:
                    dialog.setStyleSheet(stylesheet(DEFAULTS) + dialog.styleSheet())
                dialog.show()
                self.qt_app.processEvents()
                cache = dialog.checks["cache"]
                self.assertTrue(cache.isVisible())
                for key, text in (("download", "dim"), ("cache", "text")):
                    box = dialog.checks[key]
                    # 抓取整个窗口而非单个透明控件，以获得实际叠加的底色。
                    pos = box.mapTo(dialog, QPoint(box.width() - 8, box.height() // 2))
                    image = dialog.grab().toImage()
                    at = pos * image.devicePixelRatio()
                    self.assertEqual(image.pixelColor(at).name(), palette["field"])
                    self.assertEqual(box.palette().windowText().color().name(), palette[text])
                QTest.mouseClick(
                    cache, Qt.MouseButton.LeftButton, pos=QPoint(12, cache.height() // 2)
                )
                self.assertEqual(dialog.selected, {"cache"})
                self.assertEqual(dialog.files.item(0).text(), str(self.partial))
                self.assertEqual(dialog.files.item(0).toolTip(), str(self.partial))
                self.assertTrue(dialog.confirm.isEnabled())
                dialog.close()
                if parent:
                    parent.close()

    def test_cleanup_scroll_to_last_category_and_last_file(self):
        self.create(self.app / ".portable", b"1.7.1")
        self.create(self.config)
        for variant in resources.CATALOG:
            for file in resources.files_for(variant):
                self.create(resources.downloaded(variant) / file)
                self.create(self.bundled.parent / ("whisper-" + variant) / file)
        dialog = self.dialog(data_dialogs.CleanupDialog)
        dialog.setStyleSheet(stylesheet(DEFAULTS) + dialog.styleSheet())
        dialog.resize(530, 465)
        dialog.show()
        self.qt_app.processEvents()
        options = dialog.findChild(QScrollArea, "cleanupOptions")
        self.assertGreater(options.verticalScrollBar().maximum(), 0)
        options.verticalScrollBar().setValue(options.verticalScrollBar().maximum())
        self.qt_app.processEvents()
        box = dialog.checks["settings"]
        self.assertTrue(
            options.viewport().rect().contains(box.mapTo(options.viewport(), box.rect().center()))
        )
        QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=QPoint(12, box.height() // 2))
        self.assertEqual(dialog.selected, {"settings"})
        QTest.mouseClick(dialog.toggle, Qt.MouseButton.LeftButton)
        self.qt_app.processEvents()
        self.assertGreater(dialog.files.verticalScrollBar().maximum(), 0)
        dialog.files.scrollToBottom()
        last = dialog.files.item(dialog.files.count() - 1)
        self.assertEqual(last.text(), str(self.config))
        self.assertTrue(
            dialog.files.visualItemRect(last).intersects(dialog.files.viewport().rect())
        )
        self.assertTrue(self.config.is_file())

    def test_select_all_cancel_then_confirm_only_cache(self):
        self.create(self.history)
        self.create(self.config)
        self.create(self.partial)
        dialog = self.dialog(data_dialogs.CleanupDialog)
        self.assertFalse(dialog.confirm.isEnabled())
        self.assertFalse(dialog.checks["download"].isEnabled())
        dialog.toggle.click()
        self.assertEqual(dialog.selected, {"history", "settings", "cache"})
        self.assertEqual(dialog.files.count(), 3)
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            dialog.confirm.click()
        self.assertTrue(all(p.exists() for p in (self.history, self.config, self.partial)))
        dialog.toggle.click()
        self.assertFalse(dialog.selected)
        dialog.checks["cache"].click()
        self.assertEqual(dialog.files.item(0).text(), str(self.partial))
        with mock.patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
        ):
            dialog.confirm.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertFalse(self.partial.exists())
        self.assertTrue(self.history.exists())
        self.assertTrue(self.config.exists())

    def test_installed_whisper_never_uses_network(self):
        self.create(self.bundled / self.name, self.payload)
        dialog = self.dialog(data_dialogs.RecognitionDialog, "balanced")
        dialog.modes["whisper"].click()
        self.assertEqual(dialog.mode(), "whisper")
        dialog.use.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.http.assert_not_called()


class ConfigTests(DataFixture):
    def test_secrets_round_trip_and_disabled_terms_do_not_reach_model(self):
        """模拟保护接口，不使用用户的 Windows 密钥或任何旧配置。"""
        items = [
            make_term("配信", "直播", "常用"),
            make_term("画面", "屏幕", "常用", False),
            make_term("桜", "小樱", "角色"),
        ]
        saved = dict(
            name="示例",
            model="test",
            api_base="https://example.invalid",
            api_key="fake-favorite-secret",
        )
        values = dict(
            settings.DEFAULT,
            engine="api",
            api_key="fake-active-secret",
            profiles=[dict(saved, extra="discard")],
            terms=items,
            disabled_categories=["角色"],
            glossary="废弃=旧词",
        )
        # 以可逆占位变换隔离系统加密，验证两个密钥均经过保护接口。
        with mock.patch.object(
            settings, "protect", side_effect=lambda raw, decrypt=False: raw[::-1]
        ) as protect:
            settings.save(values)
            payload = self.config.read_text("utf-8")
            self.assertNotIn("fake-active-secret", payload)
            self.assertNotIn("fake-favorite-secret", payload)
            raw = json.loads(payload)
            self.assertNotIn("api_key", raw)
            self.assertNotIn("api_key", raw["profiles"][0])
            self.assertNotIn("glossary", raw)
            result = settings.load()
            self.assertEqual(protect.call_count, 4)
        self.assertEqual(result["profiles"], [saved])
        self.assertEqual(result["api_key"], values["api_key"])
        self.assertEqual(result["terms"], items)
        self.assertEqual(result["disabled_categories"], ["角色"])
        self.assertEqual(result["glossary"], "配信=直播")
        request = request_body(result, "A", "配信、画面、桜", [], True)
        content = json.loads(request["messages"][-1]["content"])
        self.assertEqual(content["术语"], {"配信": "直播"})

    def test_failed_encryption_does_not_overwrite_saved_configuration(self):
        self.create(self.config, b"existing")
        with mock.patch.object(settings, "protect", side_effect=OSError("unavailable")):
            with self.assertRaises(OSError):
                settings.save(dict(settings.DEFAULT, api_key="dummy"))
        self.assertEqual(self.config.read_bytes(), b"existing")
        self.assertFalse(list(self.user.glob("*.tmp")))
