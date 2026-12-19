"""主窗口主题与双语字幕外观。只依赖 Qt，启动时不加载语音组件。"""

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPalette, QPen
from PyQt6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QDialog,
    QFontComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from backgrounds import TITLES, choose_image, save_changes

DEFAULTS = dict(
    main_image=False,
    caption_image=False,
    theme="dark",
    ui_font="Microsoft YaHei UI",
    ui_size=14,
    caption_font="Microsoft YaHei UI",
    translation_first=False,
    source_size=17,
    source_bold=False,
    source_italic=False,
    source_color="#c6d0e2",
    target_size=23,
    target_bold=True,
    target_italic=False,
    target_color="#ffffff",
    background="#10131d",
    opacity=88,
    border_color="#626883",
    border_width=1,
    outline_color="#000000",
    outline_width=0,
    geometry=[],
)
LIMITS = dict(
    ui_size=(12, 17),
    source_size=(12, 64),
    target_size=(12, 64),
    border_width=(0, 6),
    outline_width=(0, 4),
    opacity=(0, 100),
)


def normalize(values):
    """忽略未知样式和越界值，避免错误的本地配置使字幕无法打开。"""
    normalized = DEFAULTS.copy()
    if not isinstance(values, dict):
        return normalized
    for name, default in DEFAULTS.items():
        value = values.get(name)
        if type(value) is not type(default):
            continue
        if name in LIMITS:
            low, high = LIMITS[name]
            value = min(high, max(low, value))
        elif name == "theme":
            value = "light" if value == "light" else "dark"
        elif name == "geometry":
            if len(value) != 4 or not all(type(x) is int and abs(x) < 100_000 for x in value):
                continue
            value = value.copy()
        elif name.endswith("_font"):
            if not value.strip() or len(value) > 120 or any(c in value for c in '"\\{};\r\n'):
                continue
        elif isinstance(default, str) and default.startswith("#"):
            if not QColor.isValidColorName(value):
                continue
            value = QColor(value).name()
        normalized[name] = value
    return normalized


def font(size, bold=False, family="Microsoft YaHei UI", italic=False):
    f = QFont(family)
    f.setPixelSize(size)
    f.setBold(bold)
    f.setItalic(italic)
    return f


def text_parts(style, original, translation):
    """预览和实际字幕共用排版规则，单语行不为缺失的译文留空。"""
    entries = [("source", original), ("target", translation)]
    if style["translation_first"]:
        entries.reverse()
    for key, value in entries:
        if value:
            yield (
                value,
                font(
                    style[key + "_size"],
                    style[key + "_bold"],
                    style["caption_font"],
                    style[key + "_italic"],
                ),
                style[key + "_color"],
            )


def color_scheme(light):
    """自绘部分和 Qt 控件使用相同的语义色。"""
    if light:
        return dict(
            canvas="#f2f4fa",
            paper="#ffffff",
            field="#ffffff",
            hover="#edeafc",
            text="#22253a",
            dim="#59637c",
            line="#d6dcea",
            edge="#c7cfdf",
            active="#6957bd",
            contrast="#ffffff",
            soft="#efeafd",
            focus="#8977db",
            stop="#fff0f4",
            stop_edge="#f5bdc9",
            stop_text="#b0274d",
            handle="#abb5cd",
            selected="#e3defc",
            draft="#f7f5ff",
            warn="#984d12",
            speakers=("#7054b1", "#007b70", "#97600b", "#1f6596", "#a83869", "#397733"),
        )
    return dict(
        canvas="#101218",
        paper="#191c25",
        field="#202430",
        hover="#2c3241",
        text="#ebecf6",
        dim="#aeb8d0",
        line="#2b3040",
        edge="#383e50",
        active="#b6a7ff",
        contrast="#19152e",
        soft="#342e53",
        focus="#9484ea",
        stop="#422631",
        stop_edge="#653644",
        stop_text="#ffa6b7",
        handle="#41485d",
        selected="#33334b",
        draft="#222336",
        warn="#ffd38a",
        speakers=("#b8a6ff", "#6fdec8", "#ffc895", "#83caff", "#f9a5c3", "#a3dd9a"),
    )


def stylesheet(style):
    """所有以主窗口为 parent 的对话框自动继承同一主题。"""
    size = style["ui_size"]
    colors = color_scheme(style["theme"] == "light")
    if style.get("main_image"):
        paper = QColor(colors["paper"])
        colors["paper"] = f"rgba({paper.red()}, {paper.green()}, {paper.blue()}, 100)"
    return """
    QWidget {{ color: {text}; font: {size}px "{family}"; }}
    QWidget#main, QDialog, QMessageBox {{ background: {canvas}; }}
    QLabel {{ background: transparent; }}
    QLabel#small {{ color: {dim}; font-size: {small}px; }}
    QLabel#logo {{ font-size: {logo}px; font-weight: 600; }}
    QLabel#title {{ font-size: {title}px; font-weight: 600; }}
    QLabel#status {{ color: {dim}; font-size: {small}px; }}
    QLabel#warning {{ color: {warn}; font-size: {small}px; }}
    QFrame#paper {{ background: {paper}; border: 1px solid {line}; border-radius: 14px; }}
    QFrame#rule {{ background: {line}; max-height: 1px; min-height: 1px; }}
    QPushButton, QComboBox, QLineEdit, QPlainTextEdit, QSpinBox, QTextEdit {{
        background: {field}; border: 1px solid {edge}; border-radius: 8px;
        selection-background-color: {active}; selection-color: {contrast};
    }}
    QPushButton {{ padding: 0 12px; min-height: 36px; font-size: {small}px; }}
    QPushButton[flat="true"] {{ background: transparent; border-color: transparent; min-height: 30px;
        padding: 0 7px; color: {dim}; }}
    QPushButton:hover, QComboBox:hover {{ background: {hover}; border-color: {handle}; }}
    QPushButton:checked {{ color: {active}; background: {soft}; border-color: {focus}; }}
    QPushButton#action {{ background: {active}; border-color: {active}; color: {contrast}; font-weight: 600; }}
    QPushButton#action:hover {{ border-color: {contrast}; }}
    QPushButton#stop {{ background: {stop}; border-color: {stop_edge}; color: {stop_text}; font-weight: 600; }}
    QPushButton#stop:hover {{ border-color: {stop_text}; }}
    QPushButton:pressed {{ background: {selected}; }}
    QComboBox, QLineEdit, QSpinBox {{ min-height: 36px; padding: 0 10px; }}
    QSpinBox {{ padding-right: 24px; }}
    QSpinBox::up-button, QSpinBox::down-button {{
        background: transparent; width: 25px; border: 0;
    }}
    QSpinBox::up-arrow, QSpinBox::down-arrow {{ image: none; }}
    QComboBox::drop-down {{ background: transparent; border: none; width: 21px; }}
    QComboBox#choice {{ padding-right: 30px; }}
    QComboBox#choice::drop-down {{ width: 0; border: none; }}
    QComboBox#choice::down-arrow {{ image: none; }}
    QPlainTextEdit {{ padding: 8px 12px; }}
    QPushButton:focus, QComboBox:focus, QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus {{ border-color: {focus}; }}
    QPushButton:disabled, QComboBox:disabled, QLineEdit:disabled {{ color: {dim}; }}
    QComboBox QAbstractItemView, QMenu, QListView, QTreeView, QTableView {{
        color: {text}; background: {field}; selection-background-color: {selected}; selection-color: {text};
        border: 1px solid {edge}; border-radius: 6px; outline: 0;
    }}
    QTabWidget::pane {{ border: 1px solid {edge}; background: {paper}; border-radius: 8px; }}
    QTabBar::tab {{ background: {field}; color: {dim}; padding: 8px 14px; }}
    QTabBar::tab:selected {{ background: {soft}; color: {active}; border-bottom: 2px solid {active}; }}
    QHeaderView::section {{ background: {paper}; border: none; color: {dim}; padding: 5px; }}
    QMenu {{ padding: 5px; }}
    QMenu::item {{ padding: 8px 20px; }}
    QMenu::item:selected {{ background: {selected}; }}
    QListWidget#transcript {{ background: transparent; border: none; }}
    QStackedWidget {{ background: transparent; }}
    QScrollBar:vertical {{ width: 10px; background: transparent; }}
    QScrollBar::handle:vertical {{ background: {handle}; min-height: 24px; border-radius: 4px; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
    QToolTip {{ color: {text}; background: {field}; border: 1px solid {edge}; padding: 4px; }}
    """.format(
        size=size,
        family=style["ui_font"],
        small=max(12, size - 1),
        logo=size + 5,
        title=size + 2,
        **colors,
    )


class Stepper(QSpinBox):
    """在深、浅色下绘制可见的增减箭头。"""

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(
            QPen(self.palette().color(QPalette.ColorRole.Text), 1.4, cap=Qt.PenCapStyle.RoundCap)
        )
        x = self.width() - 15
        for y, sign in ((self.height() // 3, -1), (2 * self.height() // 3, 1)):
            p.drawPolyline(QPoint(x - 3, y - sign), QPoint(x, y + sign), QPoint(x + 3, y - sign))
        p.end()


class ColorButton(QPushButton):
    def __init__(self, title, value):
        super().__init__()
        self.setAccessibleName(title)
        self.setToolTip(title)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self.pick)
        self.set_value(value)

    def set_value(self, value):
        self.value = value
        ink = "#101218" if QColor(value).lightness() > 140 else "white"
        self.setText(value.upper())
        self.setStyleSheet(
            f"background: {value}; color: {ink}; font: 12px 'Consolas';"
            "border: 1px solid #80879b; padding: 0 7px;"
        )

    def pick(self):
        color = QColorDialog.getColor(QColor(self.value), self, self.accessibleName())
        if color.isValid():
            self.set_value(color.name())


class AppearanceDialog(QDialog):
    """只提交确定后的样式。避免每次滚动字号都把整个应用重新布局。"""

    def __init__(self, parent, style):
        super().__init__(parent)
        self.setWindowTitle("窗口与字幕外观")
        self.controls = {}
        self.style = style
        self.image_changes = {}
        self.image_buttons = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(12)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet(
            "QScrollArea, QScrollArea > QWidget > QWidget {background: transparent; border: none;}"
        )
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(10)
        scroll.setWidget(panel)
        outer.addWidget(scroll)

        def title(text):
            label = QLabel(text)
            label.setObjectName("title")
            layout.addWidget(label)

        title("主窗口与设置")
        row = QHBoxLayout()
        row.addWidget(self.choice("theme", "配色", [("深色", "dark"), ("浅色", "light")]))
        row.addWidget(self.family("ui_font", "界面字体"), 1)
        row.addWidget(self.spin("ui_size", "界面字号"))
        layout.addLayout(row)
        layout.addSpacing(4)
        title("字幕与双语顺序")
        row = QHBoxLayout()
        row.addWidget(
            self.choice("translation_first", "上下顺序", [("原文在上", False), ("译文在上", True)])
        )
        row.addWidget(self.family("caption_font", "悬浮字幕字体"), 1)
        layout.addLayout(row)
        fonts = QGridLayout()
        fonts.setHorizontalSpacing(8)
        for i, (key, title_text) in enumerate((("source", "原文"), ("target", "译文"))):
            fonts.addWidget(QLabel(title_text), i, 0)
            fonts.addWidget(self.spin(key + "_size", title_text + "字号"), i, 1)
            for j, (suffix, button_text) in enumerate((("_bold", "加粗"), ("_italic", "斜体"))):
                btn = QPushButton(button_text)
                btn.setCheckable(True)
                btn.setAccessibleName(title_text + button_text)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setChecked(style[key + suffix])
                self.controls[key + suffix] = btn
                fonts.addWidget(btn, i, 2 + j)
            fonts.addWidget(self.swatch(key + "_color", title_text + "颜色"), i, 4)
        fonts.setColumnStretch(1, 1)
        layout.addLayout(fonts)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        for i, (title_text, key, number, label) in enumerate(
            (
                ("字幕背景", "background", "opacity", "不透明度"),
                ("窗口边框", "border_color", "border_width", "边框宽度"),
                ("文字描边", "outline_color", "outline_width", "描边宽度"),
            )
        ):
            grid.addWidget(QLabel(title_text), i, 0)
            grid.addWidget(self.swatch(key, title_text + "颜色"), i, 1)
            grid.addWidget(QLabel(label), i, 2)
            grid.addWidget(self.spin(number, label), i, 3)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        layout.addLayout(grid)
        title("背景图片")
        row = QHBoxLayout()
        for key, name in TITLES.items():
            pick = QPushButton()
            pick.setAutoDefault(False)
            pick.clicked.connect(lambda checked, k=key: self.pick_image(k))
            clear = QPushButton("清除")
            clear.setAccessibleName("清除" + name)
            clear.setFlat(True)
            clear.setAutoDefault(False)
            clear.clicked.connect(lambda checked, k=key: self.set_image(k, None))
            self.image_buttons[key] = (pick, clear)
            self.refresh_image(key)
            row.addWidget(pick, 1)
            row.addWidget(clear)
        layout.addLayout(row)
        hint = QLabel("JPG、PNG 或 WebP，每张不超过 5 MB。主窗口和设置共用界面背景。")
        hint.setWordWrap(True)
        hint.setObjectName("small")
        layout.addWidget(hint)
        layout.addStretch()
        tools = QHBoxLayout()
        reset = QPushButton("恢复默认")
        reset.clicked.connect(self.reset)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        apply = QPushButton("应用外观")
        apply.setObjectName("action")
        apply.setDefault(True)
        apply.clicked.connect(self.accept)
        tools.addWidget(reset)
        tools.addStretch()
        tools.addWidget(cancel)
        tools.addWidget(apply)
        outer.addLayout(tools)
        area = self.screen().availableGeometry()
        self.resize(
            min(560, area.width() - 30), min(layout.sizeHint().height() + 58, area.height() - 60)
        )

    def pick_image(self, key):
        if key == "main":
            target = self.parentWidget().size()
            color = color_scheme(self.controls["theme"].currentData() == "light")["canvas"]
        else:
            target = self.parentWidget().floating.size()
            color = self.controls["background"].value
        image = choose_image(self, key, target, color)
        if image:
            self.set_image(key, image)

    def image_enabled(self, key):
        if key in self.image_changes:
            return self.image_changes[key] is not None
        return self.style.get(key + "_image", False)

    def refresh_image(self, key):
        pick, clear = self.image_buttons[key]
        enabled = self.image_enabled(key)
        pick.setText(("更换" if enabled else "选择") + TITLES[key])
        clear.setEnabled(enabled)

    def set_image(self, key, data):
        self.image_changes[key] = data
        self.refresh_image(key)

    def accept(self):
        try:
            save_changes(self.image_changes)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "未能保存背景", str(exc))
            return
        super().accept()

    def choice(self, key, title, choices):
        field = QComboBox()
        field.setAccessibleName(title)
        for text, value in choices:
            field.addItem(text, value)
        field.setCurrentIndex(field.findData(self.style[key]))
        self.controls[key] = field
        return field

    def family(self, key, title):
        field = QFontComboBox()
        field.setEditable(False)
        field.setAccessibleName(title)
        field.setToolTip(title)
        field.setCurrentFont(QFont(self.style[key]))
        field.setMinimumContentsLength(12)
        field.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        field.setMinimumWidth(136)
        self.controls[key] = field
        return field

    def spin(self, key, title):
        field = Stepper()
        field.setAccessibleName(title)
        field.setToolTip(title)
        field.setRange(*LIMITS[key])
        field.setValue(self.style[key])
        field.setSuffix(" %" if key == "opacity" else " px")
        field.setMinimumWidth(94)
        self.controls[key] = field
        return field

    def swatch(self, key, title):
        self.controls[key] = ColorButton(title, self.style[key])
        return self.controls[key]

    def reset(self):
        for key in TITLES:
            if self.image_enabled(key):
                self.set_image(key, None)
        for key, field in self.controls.items():
            default = DEFAULTS[key]
            if isinstance(field, ColorButton):
                field.set_value(default)
            elif isinstance(field, QSpinBox):
                field.setValue(default)
            elif isinstance(field, QFontComboBox):
                field.setCurrentFont(QFont(default))
            elif isinstance(field, QComboBox):
                field.setCurrentIndex(field.findData(default))
            else:
                field.setChecked(default)

    def values(self):
        result = {key + "_image": self.image_enabled(key) for key in TITLES}
        for key, field in self.controls.items():
            if isinstance(field, ColorButton):
                result[key] = field.value
            elif isinstance(field, QSpinBox):
                result[key] = field.value()
            elif isinstance(field, QFontComboBox):
                result[key] = field.currentFont().family()
            elif isinstance(field, QComboBox):
                result[key] = field.currentData()
            else:
                result[key] = field.isChecked()
        return result
