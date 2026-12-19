"""背景图片全程使用本地生成的测试色块和隔离目录。"""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFontDatabase, QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog

import backgrounds as bg
import ui


def swatch(color, width=420, height=300):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    return image


def jpeg(color):
    image = swatch(color)
    return bg.encode_crop(image, QRectF(image.rect()), "#111111")


class BackgroundTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        if not QFontDatabase.families():
            for name in ("msyh.ttc", "msyhbd.ttc", "segoeui.ttf"):
                QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + name)

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, YMMT17_HOME=str(self.root)))

    def test_formats_size_and_missing_files(self):
        for ext in ("jpg", "webp", "png"):
            file = self.root / f"背景.{ext}"
            self.assertTrue(swatch("blue").save(str(file)))
            self.assertEqual(bg.read_image(file).size(), QSize(420, 300))
        file.write_bytes(b"!")
        with self.assertRaises(ValueError):
            bg.read_image(file)
        file.write_bytes(b"!" * (bg.MAX_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "5 MB"):
            bg.read_image(file)
        swatch("red", 12_001, 2).save(str(file))
        with self.assertRaisesRegex(ValueError, "像素"):
            bg.read_image(file)
        self.assertTrue(bg.saved_image("main", {"main_image": True}).isNull())
        with self.assertRaises(ValueError):
            bg.image_path("../elsewhere")

    def test_oversized_output_is_rejected_and_partial_changes_restored(self):
        old = jpeg("red")
        bg.save_changes({"main": old})
        with self.assertRaisesRegex(ValueError, "5 MB"):
            bg.save_changes({"main": None, "caption": b"x" * (bg.MAX_BYTES + 1)})
        self.assertEqual(bg.image_path("main").read_bytes(), old)
        self.assertFalse(bg.image_path("caption").exists())

    def test_crop_mouse_zoom_and_encoding(self):
        image = swatch("blue", 3200, 2400)
        canvas = bg.CropCanvas(image, QSize(400, 200))
        self.addCleanup(canvas.close)
        canvas.resize(480, 360)
        canvas.show()
        self.app.processEvents()
        self.assertEqual(canvas.crop, QRectF(0, 400, 3200, 1600))
        output = bg.encode_crop(image, canvas.crop, "#000000")
        self.assertLessEqual(len(output), bg.MAX_BYTES)
        self.assertEqual(QImage.fromData(output).size(), QSize(1920, 960))
        canvas.zoom(0.8)
        self.assertEqual(canvas.crop.width(), 2560)
        original = canvas.crop
        start = canvas._view(original).center().toPoint()
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(canvas, start + QPoint(20, 40))
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=start + QPoint(20, 40))
        self.assertGreater(canvas.crop.left(), original.left())
        self.assertEqual(canvas.crop.size(), original.size())
        left = canvas.crop.left()
        corner = canvas._view(canvas.crop).bottomRight().toPoint()
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=corner)
        QTest.mouseMove(canvas, corner - QPoint(60, 15))
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=corner - QPoint(60, 15))
        self.assertEqual(canvas.crop.left(), left)
        self.assertLess(canvas.crop.width(), original.width())
        self.assertLess(canvas.crop.height(), original.height())
        self.assertNotAlmostEqual(canvas.crop.width() / canvas.crop.height(), 2)
        self.assertTrue(canvas.bounds.contains(canvas.crop))

    def test_pick_cancel_apply_replace_and_clear(self):
        source = self.root / "我的原图.png"
        swatch("red").save(str(source))
        before = source.read_bytes()
        self.enterContext(
            patch.object(bg.QFileDialog, "getOpenFileName", return_value=(str(source), ""))
        )
        w = ui.MainWindow({})
        self.addCleanup(w.close)
        w.show()
        w.overlay.click()
        self.app.processEvents()
        w.appearance_button.click()
        dialog = w._appearance_editor
        baseline = dialog.grab().toImage().pixelColor(1, 1).red()
        with patch.object(bg.CropDialog, "exec", return_value=QDialog.DialogCode.Rejected):
            dialog.pick_image("main")
        self.assertFalse(dialog.image_changes)
        with patch.object(bg.CropDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            dialog.pick_image("main")
        self.assertTrue(dialog.image_enabled("main"))
        dialog.reject()
        self.assertFalse(bg.image_path("main").exists())
        w.appearance_button.click()
        dialog = w._appearance_editor
        with patch.object(bg.CropDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            dialog.pick_image("main")
        dialog.set_image("caption", jpeg("blue"))
        self.assertFalse(bg.image_path("main").exists())
        dialog.accept()
        self.app.processEvents()
        self.assertEqual(source.read_bytes(), before)
        self.assertTrue(w.values()["appearance"]["main_image"])
        self.assertTrue(w.values()["appearance"]["caption_image"])
        self.assertGreater(w.grab().toImage().pixelColor(1, 1).red(), baseline + 20)
        self.assertGreater(w.floating.grab().toImage().pixelColor(38, 35).blue(), 70)
        w.appearance_button.click()
        dialog = w._appearance_editor
        self.assertGreater(dialog.grab().toImage().pixelColor(1, 1).red(), baseline + 20)
        dialog.set_image("main", jpeg("lime"))
        dialog.accept()
        self.assertGreater(w.grab().toImage().pixelColor(1, 1).green(), 50)
        w.appearance_button.click()
        w._appearance_editor.reset()
        w._appearance_editor.reject()
        self.assertTrue(bg.image_path("main").exists())
        self.assertTrue(bg.image_path("caption").exists())
        w.appearance_button.click()
        w._appearance_editor.image_buttons["caption"][1].click()
        w._appearance_editor.accept()
        self.assertFalse(bg.image_path("caption").exists())
        self.assertTrue(w.floating._picture.isNull())
        self.assertTrue(bg.image_path("main").exists())
        w.appearance_button.click()
        w._appearance_editor.reset()
        w._appearance_editor.accept()
        self.assertFalse(bg.image_path("main").exists())
        self.assertEqual(source.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
