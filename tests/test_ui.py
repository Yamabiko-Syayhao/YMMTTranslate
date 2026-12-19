"""Exercise the 1.7 interface without audio hardware, models, keys or network."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QFontDatabase, QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLineEdit

import ui


class InterfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        if not QFontDatabase.families():
            for name in ("msyh.ttc", "msyhbd.ttc", "segoeui.ttf"):
                QFontDatabase.addApplicationFont(str(Path("C:/Windows/Fonts") / name))

    def setUp(self):
        self.window = ui.MainWindow({"extra": "preserved"})
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_start_stop_and_user_changes(self):
        w, calls, changes = self.window, [], []
        w.startRequested.connect(calls.append)
        w.stopRequested.connect(lambda: calls.append("stop"))
        w.closing.connect(lambda: calls.append("close"))
        w.settingsChanged.connect(changes.append)
        w.apply_settings({"target": "英语", "source": "tab", "speakers": "identify"})
        self.assertEqual(changes, [])  # programmatic updates do not feed back
        self.assertEqual(w.choices["target"].currentData(), "简体中文")
        self.assertFalse(w.choices["target"].isEnabled())
        w.choices["language"].setCurrentIndex(1)
        self.assertTrue(w._language_note.isVisible())
        w.translate.click()
        self.assertFalse(w._language_note.isVisible())
        w.action.click()
        settings = calls[0]
        self.assertEqual(settings["extra"], "preserved")
        self.assertEqual(settings["engine"], "local")
        self.assertEqual(
            (settings["source"], settings["speakers"], settings["language"]),
            ("tab", "identify", "en"),
        )
        self.assertFalse(settings["translate"])
        w.set_running(True)
        self.assertFalse(any(c.isEnabled() for c in w.choices.values()))
        self.assertFalse(w.preferences.isEnabled())
        self.assertFalse(w.translate.isEnabled())
        w.overlay.click()
        self.assertTrue(changes[-1]["overlay"])
        self.assertFalse(settings["overlay"])
        w.action.click()
        w.set_running(False)
        self.assertTrue(w.preferences.isEnabled())
        w.close()
        self.assertEqual(calls[1:], ["stop", "close"])
        self.assertFalse(w.floating.isVisible())

    def test_translation_service_import_glossary_and_cancel(self):
        w, changes, imports = self.window, [], []
        w.settingsChanged.connect(changes.append)
        w.importRequested.connect(lambda: imports.append(True))
        w.preferences.click()
        dialog = w._editor
        self.assertTrue(dialog.local_note.isVisible())
        self.assertFalse(dialog.api_fields.isVisible())
        dialog.import_btn.click()
        self.assertEqual(imports, [True])
        w.apply_settings(
            {
                "engine": "api",
                "api_base": "https://example.invalid/v1",
                "api_key": "dummy",
                "model": "example",
                "target": "韩语",
            }
        )
        self.assertTrue(dialog.api_fields.isVisible())
        self.assertEqual(dialog.fields["api_key"].echoMode(), QLineEdit.EchoMode.Password)
        self.assertEqual(dialog.fields["model"].text(), "example")
        self.assertEqual(changes, [])
        glossary = "配信=直播\n生放送=直播"
        dialog.load({"glossary": glossary})
        dialog.accept()
        self.assertEqual(changes[-1]["glossary"], glossary)
        self.assertEqual(changes[-1]["extra"], "preserved")
        self.assertEqual(w.choices["target"].currentData(), "韩语")
        self.assertTrue(w.choices["target"].isEnabled())
        w.preferences.click()
        w._editor.engine.setCurrentIndex(0)
        w._editor.reject()
        self.assertTrue(w.choices["target"].isEnabled())
        self.assertEqual(len(changes), 1)
        w.preferences.click()
        w._editor.engine.setCurrentIndex(0)
        w._editor.accept()
        self.assertEqual(changes[-1]["target"], "简体中文")
        self.assertEqual(changes[-1]["glossary"], glossary)

    def test_staged_import_is_discarded_on_cancel(self):
        w, changes = self.window, []
        w.settingsChanged.connect(changes.append)
        profile = dict(
            engine="api", model="demo", api_base="https://example.invalid/v1", api_key="dummy"
        )
        w.importRequested.connect(lambda: w.stage_profile(profile))
        w.preferences.click()
        w._editor.import_btn.click()
        self.assertEqual(w._editor.fields["model"].text(), "demo")
        self.assertTrue(w._editor.api_fields.isVisible())
        w._editor.reject()
        self.assertFalse(w.choices["target"].isEnabled())
        self.assertEqual(changes, [])
        w.preferences.click()
        self.assertFalse(w._editor.api_fields.isVisible())
        self.assertEqual(w._editor.fields["api_key"].text(), "")
        w._editor.import_btn.click()
        w._editor.accept()
        self.assertEqual(changes[-1]["api_key"], "dummy")
        self.assertTrue(w.choices["target"].isEnabled())
        w.stage_profile({"engine": "local"})
        self.assertFalse(w.choices["target"].isEnabled())

    def test_live_revision_deletion_and_export(self):
        w = self.window
        w.update_line("a", "", "お", "", False)
        first = w.transcript.item(0)
        w.update_line("b", "嘉宾", "こんにちは", "你好", False)
        self.assertFalse(w.export_button.isEnabled())
        w.update_line("a", "主播", "おはよう", "早上好", True)
        self.assertIs(first, w.transcript.item(0))
        self.assertEqual(w.transcript.count(), 2)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "完成记录.txt"
            with (
                patch.object(ui, "home", return_value=Path(tmp)),
                patch.object(
                    ui.QFileDialog, "getSaveFileName", return_value=(str(path), "")
                ) as ask,
            ):
                w.export_button.click()
                proposal = Path(ask.call_args.args[2])
                self.assertEqual(proposal.parent, Path(tmp) / "translations")
                self.assertTrue(proposal.name.startswith("听译-"))
            text = path.read_text("utf-8-sig")
        self.assertIn("主播\nおはよう\n早上好", text)
        self.assertNotIn("你好", text)
        w.update_line("a", "", "", "", True)
        self.assertEqual(w.transcript.count(), 1)
        self.assertFalse(w.export_button.isEnabled())
        w.clear_button.click()
        w.update_line("b", "嘉宾", "こんにちは", "你好", True)
        self.assertEqual(w.transcript.count(), 0)
        self.assertFalse(w.clear_button.isEnabled())

    def test_bounded_history_resize_and_scroll(self):
        w = self.window
        w.update_line("live", "甲", "草稿", "", False)
        for i in range(ui.MAX_LINES + 5):
            w.update_line(f"k{i}", "乙", f"原文{i}", f"译文{i}", True)
        self.assertEqual(w.transcript.count(), ui.MAX_LINES)
        self.assertIn("live", w._items)
        self.assertNotIn("k1", w._items)
        bar = w.transcript.verticalScrollBar()
        # 一次突发 300 条记录，排版时间受并发推理负载影响。等待实际滚动完成。
        for _ in range(50):
            QTest.qWait(12)
            if (
                bar.maximum() > 0
                and bar.value() == bar.maximum()
                and not w.transcript._scroll.isActive()
            ):
                break
        self.assertGreater(bar.maximum(), 0)
        self.assertEqual(bar.value(), bar.maximum())
        bar.setValue(0)
        w.update_line("live", "甲", "かな " * 35, "测试翻译 " * 20, True)
        QTest.qWait(45)
        self.assertEqual(bar.value(), 0)
        tall = w.transcript.sizeHintForRow(0)
        w.resize(460, 510)
        QTest.qWait(45)
        self.assertGreater(w.transcript.sizeHintForRow(0), tall)
        self.assertLess(
            w.choices["source"].mapTo(w, QPoint()).y(), w.choices["language"].mapTo(w, QPoint()).y()
        )

    @staticmethod
    def wheel(widget, steps):
        center = widget.rect().center()
        event = QWheelEvent(
            QPointF(center),
            QPointF(widget.mapToGlobal(center)),
            QPoint(),
            QPoint(0, steps * 120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(widget, event)

    def test_return_to_latest_buttons_follow_independently(self):
        w = self.window
        w.overlay.click()
        sub, view = w.floating, w.transcript
        for i in range(16):
            w.update_line(str(i), "系统", f"原文 {i}", f"译文 {i}", True)
        QTest.qWait(50)
        bar = view.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        self.assertFalse(view.latest.isVisible())
        self.assertFalse(sub.latest.isVisible())
        self.wheel(view.viewport(), 2)
        self.wheel(sub, 2)
        pos = bar.value()
        self.assertTrue(view.latest.isVisible())
        self.assertTrue(sub.latest.isVisible())
        w.update_line("live", "系统", "今", "现在", False)
        QTest.qWait(50)
        self.assertEqual(bar.value(), pos)
        self.assertGreater(sub._offset, 0)
        QTest.mouseClick(view.latest, Qt.MouseButton.LeftButton)
        self.assertFalse(view.latest.isVisible())
        self.assertEqual(bar.value(), bar.maximum())
        self.assertTrue(sub.latest.isVisible())
        QTest.mouseClick(sub.latest, Qt.MouseButton.LeftButton)
        self.assertFalse(sub.latest.isVisible())
        self.assertEqual(sub._offset, 0)
        w.update_line("next", "系统", "またね", "再见", True)
        QTest.qWait(50)
        self.assertEqual(bar.value(), bar.maximum())
        self.assertEqual(sub._offset, 0)
        self.assertFalse(sub.latest.isVisible())
        self.assertFalse(view.latest.isVisible())

    def test_return_to_latest_resize_and_clear(self):
        w = self.window
        w.apply_settings({"appearance": {"theme": "light", "background": "#ffffff"}})
        w.overlay.click()
        sub, view = w.floating, w.transcript
        w.update_line("0", "系统", "発言", "发言", True)
        QTest.qWait(30)
        self.wheel(sub, 1)
        self.wheel(view.viewport(), 1)
        self.assertFalse(sub.latest.isVisible())
        self.assertFalse(view.latest.isVisible())
        for i in range(1, 18):
            w.update_line(str(i), "系统", "原文", "译文", True)
        QTest.qWait(50)
        self.wheel(sub, 2)
        self.wheel(view.viewport(), 2)
        sub.resize(280, 90)
        w.resize(475, 538)
        QTest.qWait(50)
        self.assertTrue(sub.latest.isVisible())
        self.assertTrue(view.latest.isVisible())
        self.assertTrue(view.viewport().geometry().contains(view.latest.geometry()))
        self.assertFalse(sub.latest.geometry().intersects(sub._close.geometry()))
        self.assertEqual(sub._edges(sub.latest.geometry().bottomRight()), (0, 0))
        # Qt 每次滚轮事件最多滚动一页。用真实滚轮而非直接改内部偏移量。
        for _ in range(32):
            self.wheel(view.viewport(), -3)
            self.wheel(sub, -3)
            if not view.latest.isVisible() and not sub.latest.isVisible():
                break
        self.assertFalse(view.latest.isVisible())
        self.assertFalse(sub.latest.isVisible())
        self.wheel(view.viewport(), 2)
        self.wheel(sub, 2)
        w.clear_lines()
        self.app.processEvents()
        self.assertFalse(view.latest.isVisible())
        self.assertFalse(sub.latest.isVisible())

    def test_multiple_live_captions_drag_and_close(self):
        w = self.window
        w.set_running(True)
        w.overlay.click()
        overlay = w.floating
        self.assertTrue(overlay.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        w.update_line("a", "麦克风", "おはよう", "", False)
        w.update_line("b", "系统", "はい", "是", False)
        self.assertTrue(overlay.isVisible())
        self.assertEqual([r.speaker for r in overlay._lines], ["麦克风", "系统"])
        start = overlay.pos()
        QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=QPoint(30, 30))
        QTest.mouseMove(overlay, QPoint(55, 20))
        QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=QPoint(30, 30))
        self.assertNotEqual(start, overlay.pos())
        w.update_line("a", "麦克风", "おはよう", "早安", True)
        self.assertEqual([r.speaker for r in overlay._lines], ["麦克风", "系统"])
        w.update_line("b", "", "", "", False)
        self.assertTrue(overlay.isVisible())
        w.update_line("a", "", "", "", True)
        self.assertFalse(overlay.isVisible())
        w.update_line("c", "平台", "声", "", False)
        overlay._close.click()
        self.assertFalse(w.overlay.isChecked())
        self.assertFalse(overlay.isVisible())

    def test_same_voice_appends_and_revises_only_latest_cue(self):
        w = self.window
        w.overlay.click()
        subtitle = w.floating
        w.update_line("a", "系统", "春ですね", "春天到了", True)
        w.update_line("b", "系统", "桜", "樱", False)
        w.update_line("b", "系统", "桜が咲きました", "樱花开了", True)
        self.assertEqual([item.translation for item in subtitle._lines], ["春天到了", "樱花开了"])
        w.update_line("c", "系统", "また", "", False)
        w.update_line("c", "系统", "", "", True)
        self.assertEqual([item.translation for item in subtitle._lines], ["春天到了", "樱花开了"])
        # 停止不丢掉已经读完的记录，清空动作才移除字幕。
        w.set_running(False)
        self.assertTrue(subtitle.isVisible())
        size = subtitle.size()
        for i in range(55):
            w.update_line(str(i), "系统", "桜が咲きました", str(i), True)
        self.assertEqual(len(subtitle._lines), subtitle.MAX_ROWS)
        self.assertEqual(subtitle.size(), size)
        self.assertGreater(subtitle._scroll_max, 0)
        w.clear_lines()
        self.assertFalse(subtitle.isVisible())

    def test_resize_edges_and_save_geometry(self):
        w, changes = self.window, []
        w.settingsChanged.connect(changes.append)
        w.overlay.click()
        sub = w.floating
        sub.setGeometry(125, 110, 460, 205)
        self.app.processEvents()
        old = sub.geometry()
        # 左上角缩放时右下角必须固定。释放鼠标只写入一次。
        count = len(changes)
        QTest.mousePress(sub, Qt.MouseButton.LeftButton, pos=QPoint(4, 4))
        QTest.mouseMove(sub, QPoint(22, 18))
        QTest.mouseRelease(sub, Qt.MouseButton.LeftButton, pos=QPoint(4, 4))
        self.assertEqual(len(changes), count + 1)
        self.assertEqual(sub.geometry().bottomRight(), old.bottomRight())
        self.assertEqual(sub.size(), old.adjusted(18, 14, 0, 0).size())
        last = sub.geometry()
        start = QPoint(sub.width() - 4, sub.height() - 4)
        QTest.mousePress(sub, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(sub, start - QPoint(20, 17))
        QTest.mouseRelease(sub, Qt.MouseButton.LeftButton, pos=start)
        self.assertEqual(sub.pos(), last.topLeft())
        self.assertEqual(sub.size(), last.adjusted(0, 0, -20, -17).size())
        self.assertEqual(changes[-1]["appearance"]["geometry"], list(sub.geometry().getRect()))
        other = ui.MainWindow(changes[-1])
        self.assertEqual(other.floating.geometry(), sub.geometry())
        other.close()

    def test_caption_style_and_order(self):
        w, changes = self.window, []
        w.settingsChanged.connect(changes.append)
        w.overlay.click()
        w.update_line("cue", "系统", "星がきれい", "星星真漂亮", True)
        sub = w.floating
        self.assertEqual([p[0].text() for p in sub._parts], ["星がきれい", "星星真漂亮"])
        w.appearance_button.click()
        dialog = w._appearance_editor
        dialog.controls["theme"].setCurrentIndex(1)
        dialog.controls["translation_first"].setCurrentIndex(1)
        dialog.controls["target_size"].setValue(30)
        dialog.controls["source_color"].set_value("#eeaa77")
        dialog.controls["source_italic"].click()
        dialog.controls["outline_width"].setValue(2)
        dialog.accept()
        self.app.processEvents()
        self.assertEqual(changes[-1]["appearance"]["theme"], "light")
        self.assertEqual([p[0].text() for p in sub._parts], ["星星真漂亮", "星がきれい"])
        self.assertEqual(sub._parts[0][0].font().pixelSize(), 30)
        self.assertTrue(sub._parts[1][0].font().italic())
        self.assertEqual(sub._parts[1][1], "#eeaa77")
        self.assertFalse(sub.grab().isNull())
        w.appearance_button.click()
        w._appearance_editor.reset()
        w._appearance_editor.reject()
        self.assertEqual(w.values()["appearance"]["theme"], "light")

    def test_action_signals_and_malformed_settings(self):
        w, events = self.window, []
        w.asrRequested.connect(lambda: events.append("asr"))
        w.cleanupRequested.connect(lambda: events.append("cleanup"))
        w.asr_button.click()
        w.cleanup_button.click()
        self.assertEqual(events, ["asr", "cleanup"])
        w.apply_settings(
            {
                "appearance": dict(geometry=["q"], source_size=-26, target_color="wrong"),
                "asr": "whisper",
            }
        )
        self.assertEqual(w.values()["appearance"]["source_size"], 12)
        self.assertEqual(w.values()["appearance"]["geometry"], [])
        self.assertIn("Whisper", w.asr_button.text())
        w.set_running(True)
        self.assertFalse(w.cleanup_button.isEnabled())
        self.assertFalse(w.asr_button.isEnabled())
        self.assertTrue(w.appearance_button.isEnabled())


if __name__ == "__main__":
    unittest.main()
