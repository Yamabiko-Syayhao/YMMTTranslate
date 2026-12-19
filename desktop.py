"""Qt entry point. Audio, neural runtimes and HTTP clients load only after Start."""

import json
import os
import sys
import threading
import time
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QMessageBox

import settings
from ui import MainWindow

# Limit native library thread pools before NumPy or CTranslate2 is imported.
# The portable x64 wheel supports the lighter non-MKL int8 implementation.
for name, value in (
    ("OPENBLAS_NUM_THREADS", "1"),
    ("OMP_NUM_THREADS", "1"),
    ("MKL_NUM_THREADS", "2"),
    ("CT2_USE_MKL", "0"),
):
    os.environ[name] = value


class Desktop(QObject):
    line = pyqtSignal(str, str, str, str, bool)
    message = pyqtSignal(str)
    finished = pyqtSignal(str)

    def __init__(self, window, testing=False):
        super().__init__(window)
        self.window = window
        self.testing = testing
        self.thread = None
        self.session = None
        self.serial = 0
        self.stopping = False
        self.closing = False
        self.measurements = []
        self.line.connect(window.update_line)
        self.finished.connect(self.done)
        self.message.connect(window.status)
        window.startRequested.connect(self.start)
        window.stopRequested.connect(self.stop)
        window.settingsChanged.connect(self.save)
        window.closing.connect(self.shutdown)
        window.importRequested.connect(self.import_old)
        window.asrRequested.connect(self.pick_asr)
        window.cleanupRequested.connect(self.cleanup)

    def pick_asr(self):
        if self.thread:
            return
        from data_dialogs import RecognitionDialog

        values = self.window.values()
        dialog = RecognitionDialog(self.window, values["asr"], values["whisper_variant"])
        if dialog.exec():
            values["asr"] = dialog.mode()
            values["whisper_variant"] = dialog.variant()
            self.window.apply_settings(values)
            self.save(values)
            self.window.status("识别模型已切换，下次开始时生效。")
        dialog.deleteLater()

    def cleanup(self):
        if self.thread:
            return
        from data_dialogs import CleanupDialog
        from resources import complete, size_text, whisper_folder

        try:
            dialog = CleanupDialog(self.window)
        except OSError:
            self.window.status("无法读取数据文件，请检查权限。")
            return
        if dialog.exec():
            if "settings" in dialog.selected:
                # 不允许窗口退出时将刚清掉的密钥和个人配置重新写回。
                self.closing = True
                self.window.close()
                return
            values = self.window.values()
            variant = values["whisper_variant"]
            reset = "backgrounds" in dialog.selected
            if reset:
                values["appearance"] = dict(
                    values["appearance"], main_image=False, caption_image=False
                )
            if values["asr"] == "whisper" and not complete(whisper_folder(variant), variant):
                values["asr"] = "balanced"
                reset = True
            if reset:
                self.window.apply_settings(values)
                self.save(values)
            self.window.status("已清理 " + size_text(dialog.removed))
        dialog.deleteLater()

    def save(self, values):
        if self.testing or self.closing:
            return
        try:
            settings.save(values)
        except (ValueError, OSError):
            self.window.status("无法保存设置，请检查当前用户权限。")

    def import_old(self):
        try:
            self.window.stage_profile(settings.import_profile())
        except (OSError, ValueError, AttributeError, TypeError):
            QMessageBox.information(self.window, "导入配置", "没有找到可导入的 1.6 模型或术语。")

    def start(self, values):
        if self.thread or self.closing:
            return
        from glossary import effective_glossary
        from resources import complete, whisper_folder
        from translate import validate

        # 仅传递当前启用的术语。工作线程无需访问其他收藏中的密钥。
        values = dict(values, glossary=effective_glossary(values))
        variant = values.get("whisper_variant", "small")
        if values["asr"] == "whisper" and not complete(whisper_folder(variant), variant):
            self.window.status("请在识别模型中安装 Whisper 或切换到日语增强。")
            self.pick_asr()
            return
        try:
            validate(values)
        except ValueError as exc:
            self.window.status(str(exc))
            return
        self.serial += 1
        self.stopping = False
        self.window.set_running(True)
        self.window.status("正在准备识别…")
        self.save(values)
        for name in ("terms", "profiles", "disabled_categories", "appearance"):
            values.pop(name, None)

        def show(key, who, src, dst, final):
            if self.testing:
                self.measurements.append(
                    (round(time.monotonic() - self.started, 3), key, src, dst, final)
                )
            self.line.emit(f"{self.serial}-{key}", who, src, dst, final)

        def listen():
            error = ""
            try:
                from pipeline import Session

                self.session = Session(
                    values, show, self.message.emit, self.fixture if self.testing else None
                )
                if not self.stopping:
                    self.session.run()
            except Exception as exc:
                error = (
                    str(exc)
                    if isinstance(exc, RuntimeError)
                    else f"启动失败，请检查程序文件。{type(exc).__name__}"
                )
            finally:
                self.finished.emit(error)

        self.started = time.monotonic()
        self.thread = threading.Thread(target=listen, name="stream", daemon=True)
        self.thread.start()

    def stop(self):
        self.stopping = True
        if self.session:
            self.session.stop.set()
        self.window.status("正在完成最后一句…")

    def shutdown(self):
        self.closing = True
        if self.thread:
            self.stop()
            # 真正关窗时无须让用户等待大模型，正常点“停止识别”仍会在后台收尾。
            self.thread.join(3)

    def done(self, error):
        self.thread = self.session = None
        self.window.set_running(False)
        self.window.status(error or "已停止")
        if self.testing:
            report = {
                "error": error,
                "events": self.measurements,
                "start_audio": getattr(self, "start_audio", 0),
                "visible_lines": len(self.window._lines()),
            }
            settings.home().mkdir(parents=True, exist_ok=True)
            (settings.home() / "streaming-check.json").write_text(
                json.dumps(report, ensure_ascii=False), "utf-8"
            )
            QTimer.singleShot(50, self.window.close)

    def fixture(self, source, emit, status, stop):
        import wave

        import numpy as np

        name = os.environ.get("YMMT17_TEST_WAV")
        if name:
            with wave.open(name, "rb") as f:
                if f.getparams()[:3] != (1, 2, 16000):
                    raise RuntimeError("自测音频应为 16 kHz 单声道 PCM16")
                audio = np.frombuffer(f.readframes(16000 * 60), "<i2").astype(np.float32) / 32768.0
        else:
            audio = np.zeros(16000, np.float32)
        self.start_audio = time.monotonic() - self.started
        audio = np.pad(audio, (0, 16384 + (-audio.size % 512)))
        for n in range(0, len(audio), 512):
            if stop.wait(max(0, self.started + self.start_audio + n / 16000 - time.monotonic())):
                return
            emit("测试", audio[n : n + 512])


def claim_instance():
    """主窗口和清理器共享锁，避免清理后其他窗口重新写回已删除的内容。"""
    if os.name != "nt":
        return True
    import ctypes
    import hashlib

    suffix = hashlib.sha256(str(settings.home().resolve()).casefold().encode()).hexdigest()[:16]
    create = ctypes.WinDLL("kernel32", use_last_error=True).CreateMutexW
    create.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    create.restype = ctypes.c_void_p
    # 句柄由当前进程持有至退出，避免引入锁文件。
    ctypes.set_last_error(0)
    handle = create(None, False, "Local\\YumeMitaTranslate-1.7.1-" + suffix)
    return bool(handle) and ctypes.get_last_error() != 183


def main():
    test = "--self-test" in sys.argv
    app = QApplication(sys.argv[:1])
    app.setApplicationName("YumeMita Translate")
    app.setApplicationVersion("1.7.1")
    app.setWindowIcon(QIcon(str(Path(__file__).parent / "assets" / "yumemita.png")))
    if not test and not claim_instance():
        QMessageBox.information(
            None, "YumeMita Translate", "请先退出已打开的 1.7.1，或在主窗口点「清理数据」。"
        )
        return 0
    if "--cleanup" in sys.argv and not test:
        # 单独启动清理工具时不读取个人密钥，不初始化采集、ASR 或翻译。
        from data_dialogs import CleanupDialog
        from resources import size_text

        try:
            dialog = CleanupDialog(None)
            from appearance import DEFAULTS, stylesheet

            dialog.setStyleSheet(stylesheet(DEFAULTS) + dialog.styleSheet())
            if dialog.exec():
                QMessageBox.information(None, "清理完成", "本次已清理 " + size_text(dialog.removed))
            return 0
        except OSError:
            QMessageBox.warning(None, "清理数据", "无法读取数据文件，请检查当前用户权限。")
            return 1
    warning = ""
    try:
        values = settings.DEFAULT.copy() if test else settings.load()
        if values.pop("credential_warning", False):
            warning = "部分密钥无法解密。请在翻译设置中重新填写并保存。"
        if test:
            values["asr"] = os.environ.get("YMMT17_TEST_ASR", "balanced")
            values["whisper_variant"] = os.environ.get("YMMT17_TEST_VARIANT", "small")
    except (ValueError, TypeError, OSError):
        values = settings.DEFAULT.copy()
        warning = "无法读取配置，已恢复为本地日译中。"
    window = MainWindow(values)
    controller = Desktop(window, test)
    window.show()
    if warning:
        window.status(warning)
    if test:
        QTimer.singleShot(100, lambda: controller.start(values))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
