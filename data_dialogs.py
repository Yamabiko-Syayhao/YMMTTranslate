"""识别模型与卸载前清理。网络、文件校验和导入在后台线程进行。"""

from pathlib import Path
from threading import Event, Thread

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from appearance import color_scheme
from resources import TOTAL, clean, complete, install_whisper, inventory, size_text, whisper_folder
from settings import home
from whisper_asr import CATALOG


def description(text, role="small"):
    label = QLabel(text)
    label.setObjectName(role)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def action(text):
    button = QPushButton(text)
    button.setObjectName("action")
    return button


def mark_style():
    check = (Path(__file__).parent / "assets" / "term-check.svg").as_posix()
    return """
    QRadioButton, QCheckBox { spacing: 9px; min-height: 23px; }
    QRadioButton::indicator, QCheckBox::indicator { width:16px; height:16px; border:1px solid #898da6; border-radius:5px; }
    QRadioButton::indicator { border-radius:9px; }
    QRadioButton::indicator:checked, QCheckBox::indicator:checked {
        border-color:#7961de; background-color:#7961de; image: url("@check");
    }
    QProgressBar { border:1px solid #898da6; border-radius:5px; min-height:10px; }
    QProgressBar::chunk { background:#8872ef; border-radius:4px; }
    """.replace("@check", check)


class RecognitionDialog(QDialog):
    progress = pyqtSignal(object)
    finished_download = pyqtSignal(str)

    def __init__(self, parent, current, variant="small"):
        super().__init__(parent)
        self.setWindowTitle("识别模型")
        self.setStyleSheet(mark_style())
        self.setMinimumWidth(510)
        self.busy = False
        self.stop = Event()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 22)
        layout.setSpacing(9)
        layout.addWidget(description("选择语音识别方式", "title"))
        self.modes = {}
        for mode, title, note in (
            (
                "balanced",
                "日语增强  ·  推荐",
                "日语边听边复核，稳定后显示。中英文使用轻量流式识别。",
            ),
            ("fast", "轻量流式", "只运行 Vosk，出字更快。适合低配置设备，短词可能反复修正。"),
            ("whisper", "Whisper 校正", "说话时继续流式显示，停顿后再由所选的 Whisper 模型校正。"),
        ):
            button = QRadioButton(title)
            self.modes[mode] = button
            button.setChecked(mode == current)
            button.toggled.connect(self.refresh)
            layout.addWidget(button)
            label = description(note)
            label.setContentsMargins(26, 0, 0, 4)
            layout.addWidget(label)
        self.options = QWidget()
        group = QVBoxLayout(self.options)
        group.setContentsMargins(26, 0, 0, 4)
        from ui import _Choice

        self.models = _Choice("Whisper 规格", [])
        for key, entry in CATALOG.items():
            size = sum(s for s, _ in entry["files"].values())
            state = "已安装" if complete(whisper_folder(key), key) else "可下载"
            self.models.addItem(f"{entry['title']}   ·   {size_text(size)}   ·   {state}", key)
        self.models.setCurrentIndex(max(0, self.models.findData(variant)))
        self.models.currentIndexChanged.connect(self.refresh)
        group.addWidget(self.models)
        row = QHBoxLayout()
        tutorial = QPushButton("手动下载教程")
        tutorial.clicked.connect(self.tutorial)
        self.local = QPushButton("导入本地文件夹")
        self.local.clicked.connect(self.import_local)
        row.addWidget(tutorial)
        row.addWidget(self.local)
        group.addLayout(row)
        layout.addWidget(self.options)
        self.info = description("")
        self.info.setMinimumHeight(44)
        layout.addWidget(self.info)
        self.bar = QProgressBar()
        self.bar.hide()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        layout.addWidget(self.bar)
        row = QHBoxLayout()
        row.addStretch()
        self.back = QPushButton("取消")
        self.back.clicked.connect(self.reject)
        self.use = action("使用此模式")
        self.use.clicked.connect(self.apply)
        row.addWidget(self.back)
        row.addWidget(self.use)
        layout.addLayout(row)
        self.progress.connect(self.report)
        self.finished_download.connect(self.download_done)
        self.refresh()

    def variant(self):
        return self.models.currentData()

    def mode(self):
        return next((k for k, b in self.modes.items() if b.isChecked()), "balanced")

    def refresh(self):
        if not hasattr(self, "use") or self.busy:
            return
        key = self.variant()
        whisper = self.mode() == "whisper"
        self.options.setVisible(whisper)
        needs = whisper and not complete(whisper_folder(key), key)
        self.use.setText("下载并使用" if needs else "使用此模式")
        tips = (
            "从 Hugging Face 或 HF Mirror 下载，可续传。"
            if needs
            else "模型已就绪，音频在本机处理。"
        )
        if whisper and key in ("medium", "turbo", "large-v3"):
            tips += "\n大模型更占内存，CPU 定稿可能较慢。卡顿时请改用 Small。"
        self.info.setText(tips)
        self.adjustSize()

    def tutorial(self):
        model = CATALOG[self.variant()]
        url = f"https://huggingface.co/{model['repo']}/tree/{model['revision']}"
        box = QDialog(self)
        box.setWindowTitle("手动下载教程")
        layout = QVBoxLayout(box)
        layout.setContentsMargins(22, 22, 22, 22)
        layout.addWidget(description(model["title"], "title"))
        link = QLabel(
            f'<a style="color:#9582fc" href="{url}">第 1 步　点这里打开 Hugging Face 文件列表 ↗</a>'
        )
        link.setOpenExternalLinks(True)
        layout.addWidget(link)
        layout.addWidget(description("第 2 步　点这三个文件右侧的下载箭头，原名放进同一个文件夹。"))
        for name in model["files"]:
            label = QLabel("    " + name)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(label)
        layout.addWidget(
            description(
                "第 3 步　关掉此提示，点「导入本地文件夹」，选刚才的文件夹。文件会复制到本机，原件保留。"
            )
        )
        layout.addWidget(description("请勿选择 .pt、.safetensors、model.bin 或其他型号文件。"))
        close = action("知道了")
        close.clicked.connect(box.accept)
        layout.addWidget(close)
        box.resize(495, 315)
        box.exec()

    def import_local(self):
        path = QFileDialog.getExistingDirectory(self, "选择放有三个模型文件的文件夹")
        if path:
            self.transfer(Path(path))

    def apply(self):
        key = self.variant()
        if self.mode() != "whisper" or complete(whisper_folder(key), key):
            self.accept()
            return
        self.transfer(None)

    def report(self, count):
        fraction = min(1, count / self.total)
        self.bar.setValue(round(1000 * fraction))
        self.info.setText(
            f"{self.task}　{fraction:.1%}　{size_text(count)} / {size_text(self.total)}\n"
            + ("正在校验…" if fraction >= 1 else "完成后自动校验并使用。")
        )

    def transfer(self, source):
        self.busy = True
        self.stop.clear()
        key = self.variant()
        self.total = TOTAL if key == "small" else sum(s for s, _ in CATALOG[key]["files"].values())
        self.task = "正在导入" if source else "正在下载"
        self.use.setEnabled(False)
        self.options.setEnabled(False)
        for b in self.modes.values():
            b.setEnabled(False)
        self.bar.show()
        self.back.setText("停止导入" if source else "停止下载")
        self.report(0)

        def download():
            try:
                install_whisper(
                    variant=key, source=source, stop=self.stop, progress=self.progress.emit
                )
                self.finished_download.emit("")
            except InterruptedError:
                self.finished_download.emit(
                    "导入已取消。" if source else "下载已暂停，下次点击下载可继续。"
                )
            except ValueError as exc:
                self.finished_download.emit(str(exc))
            except Exception as exc:
                self.finished_download.emit(
                    f"操作失败（{type(exc).__name__}），请检查磁盘空间或网络，也可以尝试手动下载。"
                )

        Thread(target=download, daemon=True).start()

    def reject(self):
        if self.busy:
            self.stop.set()
            self.info.setText("正在等待当前操作结束…")
            return
        super().reject()

    def download_done(self, error):
        self.busy = False
        if not error:
            self.accept()
            return
        self.info.setText(error)
        self.bar.hide()
        self.options.setEnabled(True)
        self.use.setEnabled(True)
        for b in self.modes.values():
            b.setEnabled(True)
        self.back.setText("取消")


def cleanup_style(light):
    """主窗口和独立清理程序使用同一组颜色，避免 Windows 浅色调色板覆盖深色主题。"""
    return (
        mark_style()
        + """
    QScrollArea#cleanupOptions {{
        background: {field}; border: 1px solid {edge}; border-radius: 8px;
    }}
    QScrollArea#cleanupOptions QCheckBox {{
        color: {text}; background: transparent; padding: 2px 6px; border-radius: 5px;
    }}
    QScrollArea#cleanupOptions QCheckBox:checked {{ background: {selected}; }}
    QScrollArea#cleanupOptions QCheckBox:enabled:hover {{ background: {hover}; }}
    QScrollArea#cleanupOptions QCheckBox:disabled {{ color: {dim}; }}
    QScrollArea#cleanupOptions QCheckBox::indicator:disabled {{ border-color: {handle}; }}
    QPushButton#action:disabled {{ color: {dim}; background: {field}; border-color: {edge}; }}
    QScrollBar:horizontal {{ height: 10px; background: transparent; }}
    QScrollBar::handle:horizontal {{ background: {handle}; min-width: 24px; border-radius: 4px; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}
    """.format(**color_scheme(light))
    )


class CleanupDialog(QDialog):
    """只允许删除明确选中的类别。预览文件路径，避免把外部存档纳入清理。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("清理数据")
        light = parent is not None and parent.values()["appearance"]["theme"] == "light"
        self.setStyleSheet(cleanup_style(light))
        self.resize(580, 580)
        self.snapshot = inventory()
        self.selected = set()
        self.failed = []
        self.checks = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(10)
        layout.addWidget(description("选择要移除的 1.7.1 数据", "title"))
        layout.addWidget(description(str(home())))
        self.toggle = QPushButton("全选")
        self.toggle.clicked.connect(self.toggle_all)
        scroll = QScrollArea()
        scroll.setObjectName("cleanupOptions")
        scroll.setAccessibleName("可清理的数据类别")
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setMinimumHeight(148)
        groups = QWidget()
        group_layout = QVBoxLayout(groups)
        group_layout.setContentsMargins(5, 4, 5, 4)
        group_layout.setSpacing(2)
        group_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(groups)
        # setWidget() 会重新打开子控件的自动填充，必须在它之后关闭。
        # 让视口和内容都透出专门设置的底色，保留窗口其他地方的自选背景图。
        scroll.viewport().setAutoFillBackground(False)
        groups.setAutoFillBackground(False)
        layout.addWidget(scroll, 3)
        for kind, title in [
            ("download", "已下载的 Whisper Small"),
            *[
                ("download:" + key, "已下载的 " + entry["title"])
                for key, entry in CATALOG.items()
                if key != "small" and self.snapshot.get("download:" + key)
            ],
            ("backgrounds", "主窗口和字幕背景副本（保留原图）"),
            ("bundle", "便携目录内的 Whisper Small（可重新下载）"),
            *[
                ("bundle:" + key, "便携目录内的 " + entry["title"])
                for key, entry in CATALOG.items()
                if key != "small" and self.snapshot.get("bundle:" + key)
            ],
            ("history", "翻译文件（默认目录中的 听译-*.txt）"),
            ("cache", "下载缓存与临时文件"),
            ("settings", "设置、收藏、密钥与术语表（清理后退出）"),
        ]:
            if kind not in self.snapshot:
                continue
            entries = self.snapshot[kind]
            box = QCheckBox(f"{title}    {size_text(sum(item.size for item in entries))}")
            box.setEnabled(bool(entries))
            box.toggled.connect(self.refresh)
            group_layout.addWidget(box)
            self.checks[kind] = box
        self.files = QListWidget()
        self.files.setAccessibleName("将清理的文件路径")
        self.files.setHorizontalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        layout.addWidget(self.files, 2)
        layout.addWidget(
            description(
                "不会清理旧版本、其他目录的导出或必备组件。卸载时请在清理后退出并移走整个便携目录。"
            )
        )
        row = QHBoxLayout()
        row.addWidget(self.toggle)
        row.addStretch()
        back = QPushButton("取消")
        back.clicked.connect(self.reject)
        self.confirm = action("清理所选")
        self.confirm.clicked.connect(self.apply)
        row.addWidget(back)
        row.addWidget(self.confirm)
        layout.addLayout(row)
        self.refresh()

    def toggle_all(self):
        select = any(b.isEnabled() and not b.isChecked() for b in self.checks.values())
        for b in self.checks.values():
            b.setChecked(select and b.isEnabled())

    def refresh(self):
        self.files.clear()
        self.selected = {k for k, b in self.checks.items() if b.isChecked()}
        entries = [e for k in self.checks if k in self.selected for e in self.snapshot[k]]
        for item in entries:
            self.files.addItem(str(item.path))
            self.files.item(self.files.count() - 1).setToolTip(str(item.path))
        if not entries:
            self.files.addItem(
                "勾选类别后可预览完整文件路径。"
                if any(self.snapshot.values())
                else "当前没有可清理的数据。"
            )
        available = [b for b in self.checks.values() if b.isEnabled()]
        self.toggle.setEnabled(bool(available))
        self.toggle.setText(
            "取消全选" if available and all(b.isChecked() for b in available) else "全选"
        )
        self.confirm.setEnabled(bool(entries))
        self.confirm.setText("清理所选  " + size_text(sum(e.size for e in entries)))

    def apply(self):
        if not self.selected:
            return
        count = sum(len(self.snapshot[k]) for k in self.selected)
        warning = f"将永久删除上方列出的 {count} 个文件，无法撤销。"
        if "settings" in self.selected:
            warning += "\n清理配置后程序将退出。"
        if (
            QMessageBox.question(
                self,
                "确认清理",
                warning,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        self.removed, self.failed = clean(self.snapshot, self.selected)
        if self.failed:
            QMessageBox.warning(
                self,
                "部分文件已保留",
                "文件正在使用、发生变化或无权移除。\n" + "\n".join(str(p) for p in self.failed[:5]),
            )
        self.accept()
