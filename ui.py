"""Qt 6 interface for YumeMita Translate. No audio or model imports here."""

from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime
from itertools import islice
from pathlib import Path

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QShortcut,
    QTextCharFormat,
    QTextLayout,
    QTextOption,
)
from PyQt6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from appearance import AppearanceDialog, color_scheme, normalize, stylesheet, text_parts
from appearance import font as _font
from backgrounds import Backdrop, draw_picture, saved_image
from settings import DEFAULT, home

MAX_LINES = 300
_USER = Qt.ItemDataRole.UserRole


def _glyph(name, color="#c0c7dc", size=18):
    """Paint at 2x resolution so toolbar symbols stay sharp on high-DPI screens."""
    pix = QPixmap(size * 2, size * 2)
    pix.setDevicePixelRatio(2)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 24, size / 24)
    ink = QColor(color)
    p.setPen(QPen(ink, 1.8, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin))
    if name in ("brand", "wave"):
        for i, height in enumerate((5, 13, 20, 10, 15, 6)):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#7ce6cf") if name == "brand" and i > 3 else ink)
            p.drawRoundedRect(QRectF(0.7 + i * 4, 12 - height / 2, 2.6, height), 1.3, 1.3)
    elif name == "overlay":
        p.drawRoundedRect(QRectF(2, 4, 20, 16), 3, 3)
        p.drawLine(6, 12, 9, 12)
        p.drawLine(12, 12, 18, 12)
        p.drawLine(7, 16, 17, 16)
    elif name == "settings":
        for y, x in ((5, 9), (12, 16), (19, 8)):
            p.drawLine(3, y, x - 2, y)
            p.drawLine(x + 2, y, 21, y)
            p.drawEllipse(QPoint(x, y), 2, 2)
    elif name == "palette":
        p.drawArc(QRectF(2, 2, 20, 20), 0, 270 * 16)
        p.drawPolyline(
            QPoint(12, 22), QPoint(10, 18), QPoint(14, 15), QPoint(20, 15), QPoint(22, 12)
        )
        for x, y in [(7, 11), (11, 7), (16, 8)]:
            p.drawEllipse(QPoint(x, y), 1, 1)
    elif name == "export":
        p.drawLine(12, 3, 12, 15)
        p.drawPolyline(QPoint(7, 10), QPoint(12, 15), QPoint(17, 10))
        p.drawPolyline(QPoint(4, 15), QPoint(4, 20), QPoint(20, 20), QPoint(20, 15))
    elif name == "clear":
        p.drawPolyline(QPoint(5, 6), QPoint(6, 21), QPoint(18, 21), QPoint(19, 6))
        p.drawLine(3, 6, 21, 6)
        p.drawLine(9, 3, 15, 3)
        p.drawLine(10, 10, 10, 17)
        p.drawLine(14, 10, 14, 17)
    else:
        p.setBrush(ink)
        if name == "play":
            p.drawPolygon(QPolygonF([QPointF(7, 4), QPointF(20, 12), QPointF(7, 20)]))
        elif name == "stop":
            p.drawRoundedRect(QRectF(5, 5, 14, 14), 2, 2)
    p.end()
    return pix


def _label(text="", name="small"):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setObjectName(name)
    return label


def _button(title, icon=None, *, flat=False, checkable=False):
    btn = QPushButton(title)
    btn.setAccessibleName(title)
    btn.setToolTip(title)
    btn.setCheckable(checkable)
    btn.setProperty("flat", flat)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon:
        btn.setProperty("glyph", icon)
        btn.setIcon(QIcon(_glyph(icon)))
        btn.setIconSize(QSize(18, 18))
    return btn


class _Choice(QComboBox):
    def __init__(self, title, choices):
        super().__init__()
        self.setAccessibleName(title)
        self.setObjectName("choice")
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for text, value in choices:
            self.addItem(text, value)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor("#9aa3bb"), 1.6, cap=Qt.PenCapStyle.RoundCap))
        x, y = self.width() - 17, self.height() // 2
        p.drawPolyline(QPoint(x - 4, y - 2), QPoint(x, y + 2), QPoint(x + 4, y - 2))

    def wheelEvent(self, event):
        event.ignore()


class _SourceChoice(_Choice):
    """拉开时才枚举设备，避免普通启动为设备扫描和音频库支付开销。"""

    def __init__(self, title, choices):
        super().__init__(title, choices)
        self.builtins = self.count()

    def refresh_speakers(self):
        try:
            from capture import playback_devices

            devices = playback_devices()
        except Exception:
            return
        current = self.currentData()
        old = self.blockSignals(True)
        try:
            while self.count() > self.builtins:
                self.removeItem(self.count() - 1)
            for name, device in devices:
                self.addItem("播放设备 · " + name, "speaker:" + device)
            if current and current.startswith("speaker:") and self.findData(current) < 0:
                self.addItem("已断开 · 请重新选择", current)
            self.setCurrentIndex(max(0, self.findData(current)))
        finally:
            self.blockSignals(old)

    def showPopup(self):
        self.refresh_speakers()
        self.view().setMinimumWidth(
            min(530, max(self.width(), self.view().sizeHintForColumn(0) + 38))
        )
        super().showPopup()


def _wrap(text, font, width, centered=False):
    """Cache shaped text per visible row until its contents or width change."""
    layout = QTextLayout(text, font)
    option = QTextOption()
    if centered:
        option.setAlignment(Qt.AlignmentFlag.AlignHCenter)
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(option)
    layout.beginLayout()
    y = 0
    while True:
        line = layout.createLine()
        if not line.isValid():
            break
        line.setLineWidth(max(30, width))
        line.setPosition(QPointF(0, y))
        y += int(line.height()) + 3
    layout.endLayout()
    return layout, y


@dataclass
class _Line:
    speaker: str
    original: str
    translation: str
    done: bool
    color: str
    stamp: str
    width: int = 0
    height: int = 0
    parts: list = field(default_factory=list)

    def prepare(self, width, style, colors):
        if self.width == width:
            return
        self.width = width
        self.parts.clear()
        self.height = 14
        size = style["ui_size"]
        texts = [
            (self.original, size + 1, colors["dim"]),
            (self.translation, size + 4, colors["text"]),
        ]
        if not self.translation:
            texts = [(self.original, size + 3, colors["text"])]
        elif style["translation_first"]:
            texts.reverse()
        for value, pixels, color in texts:
            layout, h = _wrap(value, _font(pixels, pixels == size + 4, style["ui_font"]), width)
            self.parts.append((layout, self.height, QColor(color)))
            self.height += h + 3
        self.height = max(64 if self.speaker else 52, self.height + 10)

    def plain(self):
        caption = f"[{self.stamp}] {self.speaker}".rstrip()
        return "\n".join(t for t in (caption, self.original, self.translation) if t)


class _LatestButton(QAbstractButton):
    """只在回看历史时显示，使用逻辑像素绘制，避免箭头依赖所选字体。"""

    SIZE = 32
    MARGIN = 10
    GUTTER = SIZE + MARGIN + 4

    def __init__(self, parent, on_click):
        super().__init__(parent)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setAccessibleName("回到最新字幕")
        self.setToolTip("回到底部并跟随最新字幕")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(on_click)
        self.hide()

    def place(self, rect):
        self.move(
            rect.right() + 1 - self.width() - self.MARGIN,
            rect.bottom() + 1 - self.height() - self.MARGIN,
        )

    def paintEvent(self, event):
        colors = self.parent().colors
        fill, ink = QColor(colors["active"]), QColor(colors["contrast"])
        if self.isDown():
            fill = fill.darker(115)
        elif self.underMouse():
            fill = fill.lighter(110)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(fill)
        painter.setPen(QPen(ink, 2 if self.hasFocus() else 1))
        painter.drawEllipse(QRectF(1, 1, 30, 30))
        painter.setPen(QPen(ink, 2.2, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin))
        painter.drawLine(16, 9, 16, 22)
        painter.drawPolyline(QPoint(10, 16), QPoint(16, 22), QPoint(22, 16))


class _LinePainter(QStyledItemDelegate):
    """Virtualized transcript. Only paint the rows currently in the viewport."""

    def _measure(self, index):
        line = index.data(_USER)
        view = self.parent()
        # 右侧留出回到底部按钮的位置，显示和隐藏时都不改变断行。
        width = view.viewport().width() - 116 - _LatestButton.GUTTER
        line.prepare(max(60, width), view.text_style, view.colors)
        return line

    def sizeHint(self, option, index):
        return QSize(1, self._measure(index).height)

    def paint(self, p, option, index):
        line = self._measure(index)
        view = self.parent()
        colors = view.colors
        p.save()
        p.translate(option.rect.topLeft())
        rect = option.rect.translated(-option.rect.topLeft())
        p.setClipRect(rect)
        if option.state & QStyle.StateFlag.State_Selected:
            p.fillRect(rect, QColor(colors["selected"]))
        elif not line.done:
            p.fillRect(rect, QColor(colors["draft"]))
        if not line.done:
            p.fillRect(0, 10, 3, rect.height() - 20, QColor(colors["active"]))
        p.setFont(_font(13, family="Segoe UI"))
        p.setPen(QColor(colors["dim"]))
        p.drawText(16, 31, line.stamp)
        if line.speaker:
            p.setFont(_font(13, True, view.text_style["ui_font"]))
            p.setPen(QColor(view.speaker_colors.get(line.speaker, colors["dim"])))
            p.drawText(
                16, 52, p.fontMetrics().elidedText(line.speaker, Qt.TextElideMode.ElideRight, 91)
            )
        for layout, y, color in line.parts:
            p.setPen(color)
            layout.draw(p, QPointF(116, y))
        p.setPen(QColor(colors["line"]))
        p.drawLine(16, rect.bottom(), rect.right() - 16, rect.bottom())
        p.restore()


class _Transcript(QListWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("transcript")
        self.text_style = normalize({})
        self.colors = color_scheme(False)
        self.speaker_colors = {}
        self.setItemDelegate(_LinePainter(self))
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAccessibleName("实时记录")
        QShortcut(QKeySequence.StandardKey.Copy, self, activated=self.copy_selected)
        self._scroll = QTimer(self)
        self._scroll.setSingleShot(True)
        self._scroll.timeout.connect(self._follow_bottom)
        self.latest = _LatestButton(self, self._follow_bottom)
        bar = self.verticalScrollBar()
        bar.sliderPressed.connect(self._scroll.stop)
        bar.actionTriggered.connect(self._scroll.stop)
        bar.valueChanged.connect(self._sync_latest)
        bar.rangeChanged.connect(self._sync_latest)

    def _sync_latest(self):
        self.latest.setVisible(self.count() > 0 and not self.at_bottom())

    def _follow_bottom(self):
        # 批量追加或改变窗口宽度时，先等 Qt 算好所有行高，再滚到真实的末尾。
        self._scroll.stop()
        self.executeDelayedItemsLayout()
        self.scrollToBottom()
        self._sync_latest()

    def at_bottom(self):
        bar = self.verticalScrollBar()
        return self._scroll.isActive() or bar.maximum() - bar.value() <= 4

    def resizeEvent(self, event):
        follow = self.at_bottom()
        super().resizeEvent(event)
        self.latest.place(self.viewport().geometry())
        self.scheduleDelayedItemsLayout()
        if follow:
            self._scroll.start(0)

    def copy_selected(self):
        rows = sorted(self.selectedItems(), key=self.row)
        if rows:
            QApplication.clipboard().setText("\n\n".join(item.data(_USER).plain() for item in rows))

    def contextMenuEvent(self, event):
        item = self.itemAt(event.pos())
        if not item:
            return
        if not item.isSelected():
            self.setCurrentItem(item)
        menu = QMenu(self)
        menu.addAction("复制所选记录", self.copy_selected)
        line = item.data(_USER)
        menu.addAction("复制原文", lambda: QApplication.clipboard().setText(line.original))
        if line.translation:
            menu.addAction("复制译文", lambda: QApplication.clipboard().setText(line.translation))
        menu.exec(event.globalPos())
        menu.deleteLater()


class FloatingCaptions(QWidget):
    """固定大小的字幕区。新句向下追加，重绘草稿不改变窗口大小。"""

    dismissed = pyqtSignal()
    geometrySaved = pyqtSignal(list)
    MAX_ROWS = 32
    GRIP = 9

    def __init__(self):
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("YumeMita 悬浮字幕")
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self._drag = None
        self._lines = []
        self._parts = []
        self._cache = {}
        self._offset = 0
        self._style = normalize({})
        self._picture = QImage()
        self.colors = color_scheme(False)
        self.latest = _LatestButton(self, self._follow_bottom)
        self._close = QPushButton("×", self)
        self._close.setAccessibleName("关闭悬浮字幕")
        self._close.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close.setStyleSheet(
            "color: #e0e3f0; background: #383c4e; font-size: 19px; border: none; border-radius: 12px;"
        )
        self._close.setFixedSize(24, 24)
        self._close.clicked.connect(self.dismissed.emit)
        self._close.hide()
        self.setMinimumSize(280, 90)
        area = self.screen().availableGeometry()
        self.resize(min(900, round(area.width() * 0.8)), min(260, area.height() - 50))
        self.move(area.center().x() - self.width() // 2, area.bottom() - self.height() - 54)

    def configure(self, style):
        self._style = style
        self.colors = color_scheme(QColor(style["background"]).lightness() >= 128)
        self._picture = saved_image("caption", style)
        if not self._picture.isNull():
            # 只在切换外观时预混底色，字幕滚动时直接按用户选择的不透明度绘制。
            tint = QColor(style["background"])
            tint.setAlphaF(0.58)
            painter = QPainter(self._picture)
            painter.fillRect(self._picture.rect(), tint)
            painter.end()
        self._cache.clear()
        # 已断开显示器上的旧坐标要拉回可见区域，避免用户找不到窗口。
        if style["geometry"]:
            pos = QRect(*style["geometry"])
            screen = QApplication.screenAt(pos.center()) or self.screen()
            area = screen.availableGeometry()
            w = min(area.width(), max(self.minimumWidth(), pos.width()))
            h = min(area.height(), max(self.minimumHeight(), pos.height()))
            x = max(area.left(), min(pos.x(), area.right() - w + 1))
            y = max(area.top(), min(pos.y(), area.bottom() - h + 1))
            self.setGeometry(x, y, w, h)
        self._arrange()

    def display(self, lines, *, hint=False):
        # 说话人不会用作去重键。即便连续由同一人发言，也保留各自的记录。
        self._lines = lines[-self.MAX_ROWS :]
        if not self._lines and not hint:
            self.clear()
            return
        self._arrange()
        if not self.isVisible():
            self.show()

    def clear(self):
        self._lines.clear()
        self._parts.clear()
        self._cache.clear()
        self._offset = 0
        self._scroll_max = 0
        self.latest.hide()
        self.hide()

    def _shape(self, row, label):
        width = self.width() - 2 * _LatestButton.GUTTER
        key = (row.original, row.translation, label, row.color, width)
        if key in self._cache:
            return key, self._cache[key]
        content = []
        if label:
            title = _font(14, True, self._style["caption_font"])
            content.append((label, title, row.color))
        content.extend(text_parts(self._style, row.original, row.translation))
        lines = []
        y = 0
        for text, font, color in content:
            layout, h = _wrap(text, font, width, centered=True)
            lines.append((layout, color, y))
            y += h + 1
        return key, (lines, y)

    def _arrange(self):
        """从上往下追加，填满后跟随最新句。沿用不变句子的排版缓存，滚轮向上可查看历史。"""
        self._close.move(self.width() - 36, 10)
        self.latest.place(self.rect())
        previous_max = getattr(self, "_scroll_max", 0)
        self._parts = []
        self._rules = []
        bottom = self.height() - 12
        labels = {row.speaker for row in self._lines}
        cache = {}
        if not self._lines:
            layout, h = _wrap(
                "拖动窗口移动位置，拖动边缘调整大小",
                _font(15),
                self.width() - 2 * _LatestButton.GUTTER,
                centered=True,
            )
            self._parts = [(layout, self._style["target_color"], (self.height() - h) // 2)]
            self._scroll_max = 0
        else:
            for row in reversed(self._lines):
                label = row.speaker if len(labels) > 1 or "·" in row.speaker else ""
                key, (parts, height) = self._shape(row, label)
                cache[key] = parts, height
                if self._parts:
                    self._rules.append(bottom - 9)
                    bottom -= 18
                bottom -= height
                self._parts.extend((layout, color, bottom + y) for layout, color, y in parts)
            self._scroll_max = max(0, 12 - bottom)
            # 未填满时从顶部写入。新句放在上一句的下方，填满后才向上滚动。
            if bottom > 12:
                self._parts = [(layout, color, y - bottom + 12) for layout, color, y in self._parts]
                self._rules = [y - bottom + 12 for y in self._rules]
        self._cache = cache
        if self._offset:
            self._offset = max(
                0, min(self._scroll_max, self._offset + self._scroll_max - previous_max)
            )
        self.latest.setVisible(self._offset > 0)
        self.update()

    def _follow_bottom(self):
        self._offset = 0
        self.latest.hide()
        self.update()

    def wheelEvent(self, event):
        delta = event.pixelDelta().y() or event.angleDelta().y() // 2
        self._offset = min(self._scroll_max, max(0, self._offset + delta))
        self.latest.setVisible(self._offset > 0)
        self.update()
        event.accept()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        style = self._style
        stroke = style["border_width"]
        p.setPen(QPen(QColor(style["border_color"]), stroke) if stroke else Qt.PenStyle.NoPen)
        bg = QColor(style["background"])
        # Windows 上完全透明的像素会让鼠标穿透，保留最低的点击区域。
        bg.setAlpha(max(1, round(style["opacity"] * 2.55)))
        inset = max(1, stroke / 2)
        frame = QRectF(self.rect()).adjusted(inset, inset, -inset, -inset)
        if self._picture.isNull():
            p.setBrush(bg)
        else:
            p.save()
            clip = QPainterPath()
            clip.addRoundedRect(frame, 12, 12)
            p.setClipPath(clip)
            draw_picture(p, frame, self._picture, bg.alphaF())
            p.restore()
        p.drawRoundedRect(frame, 12, 12)
        p.setClipRect(self.rect().adjusted(10, 10, -10, -10))
        rule = QColor(style["source_color"])
        rule.setAlpha(45)
        p.setPen(rule)
        for y in self._rules:
            y += self._offset
            p.drawLine(30, y, self.width() - 30, y)
        contour = None
        if style["outline_width"]:
            contour = QTextLayout.FormatRange()
            fmt = QTextCharFormat()
            fmt.setTextOutline(
                QPen(
                    QColor(style["outline_color"]),
                    2 * style["outline_width"],
                    join=Qt.PenJoinStyle.RoundJoin,
                )
            )
            contour.format = fmt
        for layout, color, y in self._parts:
            y += self._offset
            if y > self.height() or y + layout.boundingRect().height() < 0:
                continue
            p.setPen(QColor(color))
            # 跟随直播时只露出完整的文字行，主动滚动回看时允许平滑穿过边缘。
            p.save()
            if not self._offset and y < 10:
                for index in range(layout.lineCount()):
                    top = y + layout.lineAt(index).y()
                    if top >= 10:
                        p.setClipRect(
                            QRectF(0, top, self.width(), self.height()),
                            Qt.ClipOperation.IntersectClip,
                        )
                        break
                else:
                    p.restore()
                    continue
            pos = QPointF(_LatestButton.GUTTER, y)
            if contour:
                contour.start = 0
                end = layout.lineAt(layout.lineCount() - 1)
                contour.length = end.textStart() + end.textLength()
                layout.draw(p, pos, [contour])
            layout.draw(p, pos)
            p.restore()
        if self._offset:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(style["target_color"]))
            full = self.height() - 40
            thumb = max(14, full * full // (full + self._scroll_max))
            y = 20 + (full - thumb) * (1 - self._offset / self._scroll_max)
            p.drawRoundedRect(QRectF(11, y, 4, thumb), 2, 2)
        p.end()

    def _edges(self, pt):
        horizontal = -1 if pt.x() < self.GRIP else 1 if pt.x() >= self.width() - self.GRIP else 0
        vertical = -1 if pt.y() < self.GRIP else 1 if pt.y() >= self.height() - self.GRIP else 0
        return horizontal, vertical

    def enterEvent(self, event):
        self._close.show()

    def leaveEvent(self, event):
        self._close.hide()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = event.globalPosition().toPoint(), self.geometry(), self._edges(event.pos())

    def mouseMoveEvent(self, event):
        if not self._drag:
            dx, dy = self._edges(event.pos())
            if dx and dy:
                cursor = (
                    Qt.CursorShape.SizeFDiagCursor if dx == dy else Qt.CursorShape.SizeBDiagCursor
                )
            elif dx:
                cursor = Qt.CursorShape.SizeHorCursor
            elif dy:
                cursor = Qt.CursorShape.SizeVerCursor
            else:
                cursor = Qt.CursorShape.SizeAllCursor
            self.setCursor(cursor)
            return
        origin, rect, (dx, dy) = self._drag
        point = event.globalPosition().toPoint()
        area = (QApplication.screenAt(point) or self.screen()).availableGeometry()
        delta = point - origin
        if not dx and not dy:
            dest = rect.topLeft() + delta
            self.move(
                max(area.left(), min(area.right() - rect.width() + 1, dest.x())),
                max(area.top(), min(area.bottom() - rect.height() + 1, dest.y())),
            )
            return

        # 相对于按下鼠标那一刻的原始矩形计算，左边和上边缩放时对侧保持固定。
        box = QRect(rect)
        if dx < 0:
            box.setLeft(
                min(
                    rect.right() - self.minimumWidth() + 1,
                    max(area.left(), rect.left() + delta.x()),
                )
            )
        if dx > 0:
            box.setRight(
                max(
                    rect.left() + self.minimumWidth() - 1,
                    min(area.right(), rect.right() + delta.x()),
                )
            )
        if dy < 0:
            box.setTop(
                min(
                    rect.bottom() - self.minimumHeight() + 1,
                    max(area.top(), rect.top() + delta.y()),
                )
            )
        if dy > 0:
            box.setBottom(
                max(
                    rect.top() + self.minimumHeight() - 1,
                    min(area.bottom(), rect.bottom() + delta.y()),
                )
            )
        self.setGeometry(box)

    def mouseReleaseEvent(self, event):
        if self._drag and self.geometry() != self._drag[1]:
            self.geometrySaved.emit(list(self.geometry().getRect()))
        self._drag = None

    def closeEvent(self, event):
        self.clear()
        self.dismissed.emit()
        super().closeEvent(event)


class _Switch(QPushButton):
    def __init__(self):
        super().__init__()
        self.setCheckable(True)
        self.setAccessibleName("开启翻译")
        self.setToolTip("切换翻译和仅转写")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(36, 20)
        self.setStyleSheet("min-height: 0; padding: 0; border: none;")

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor("#ece5ff")) if self.hasFocus() else Qt.PenStyle.NoPen)
        p.setBrush(QColor("#b6a7ff" if self.isChecked() else "#3e465b"))
        p.drawRoundedRect(QRectF(1, 1, 34, 18), 9, 9)
        p.setBrush(QColor("#211a3f" if self.isChecked() else "#d4d9e6"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPoint(26 if self.isChecked() else 10, 10), 6, 6)


class MainWindow(QWidget):
    startRequested = pyqtSignal(dict)
    stopRequested = pyqtSignal()
    settingsChanged = pyqtSignal(dict)
    importRequested = pyqtSignal()
    cleanupRequested = pyqtSignal()
    asrRequested = pyqtSignal()
    closing = pyqtSignal()

    def __init__(self, settings: dict):
        super().__init__()
        self._backdrop = Backdrop(self)
        self.setObjectName("main")
        self.setWindowTitle("YumeMita Translate 1.7.1")
        self._appearance = None
        self._appearance_editor = None
        self._running = self._syncing = False
        self._settings = dict(DEFAULT)
        self._items = OrderedDict()
        self._ignored = set()
        self._speakers = {}
        self._editor = None
        self._narrow = None
        self.floating = FloatingCaptions()
        self.floating.geometrySaved.connect(self._save_geometry)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 19, 22, 15)
        root.setSpacing(17)
        head = QHBoxLayout()
        head.setSpacing(9)
        self._logo = _label()
        head.addWidget(self._logo)
        self._brand = _label("YumeMita Translate", "logo")
        head.addWidget(self._brand)
        head.addStretch()
        self.overlay = _button("悬浮字幕", "overlay", checkable=True)
        self.overlay.toggled.connect(self._overlay_changed)
        self.floating.dismissed.connect(lambda: self.overlay.setChecked(False))
        head.addWidget(self.overlay)
        self.appearance_button = _button("外观", "palette")
        self.appearance_button.clicked.connect(self._open_appearance)
        head.addWidget(self.appearance_button)
        self.preferences = _button("翻译设置", "settings")
        self.preferences.clicked.connect(self._open_preferences)
        head.addWidget(self.preferences)
        self.action = _button("开始识别")
        self.action.clicked.connect(self._run_clicked)
        head.addWidget(self.action)
        root.addLayout(head)

        self.translate = _Switch()
        self.translate.toggled.connect(self._changed)
        self._controls = QGridLayout()
        self._controls.setHorizontalSpacing(12)
        self._controls.setVerticalSpacing(12)
        self._fields = {}
        self.choices = {}
        for key, title, choices in (
            (
                "source",
                "声音来源",
                [
                    ("系统声音", "system"),
                    ("麦克风", "mic"),
                    ("系统 + 麦克风", "both"),
                    ("浏览器标签页", "tab"),
                ],
            ),
            (
                "speakers",
                "说话人",
                [("不区分", "off"), ("按声音标记", "identify"), ("双人分离", "separate")],
            ),
            ("language", "识别语言", [("日语", "ja"), ("英语", "en"), ("中文", "zh")]),
            (
                "target",
                "翻译为",
                [(t, t) for t in ("简体中文", "繁體中文", "英语", "日语", "韩语")],
            ),
        ):
            block = QWidget()
            stack = QVBoxLayout(block)
            stack.setContentsMargins(0, 0, 0, 0)
            stack.setSpacing(6)
            field_header = QHBoxLayout()
            label = _label(title)
            label.setFixedHeight(20)
            field_header.addWidget(label, 1)
            if key == "target":
                field_header.addWidget(self.translate)
            stack.addLayout(field_header)
            factory = _SourceChoice if key == "source" else _Choice
            combo = self.choices[key] = factory(title, choices)
            combo.currentIndexChanged.connect(self._changed)
            stack.addWidget(combo)
            self._fields[key] = block
        self.choices["speakers"].setToolTip(
            "轮流发言时按声音标记。两人同时讲话可尝试双人分离，处理时间会增加。"
        )
        root.addLayout(self._controls)
        self._language_note = _label("本地仅支持日语。请在「翻译设置」切换到模型接口，或关闭翻译。")
        self._language_note.setObjectName("warning")
        self._language_note.setWordWrap(True)
        root.addWidget(self._language_note)

        paper = QFrame()
        paper.setObjectName("paper")
        content = QVBoxLayout(paper)
        content.setContentsMargins(1, 1, 1, 10)
        content.setSpacing(0)
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(16, 9, 10, 9)
        toolbar.addWidget(_label("实时记录", "title"))
        self.count = _label()
        toolbar.addWidget(self.count)
        toolbar.addStretch()
        self.export_button = _button("导出", "export", flat=True)
        self.export_button.setToolTip("导出已完成的记录")
        self.export_button.clicked.connect(self._export)
        toolbar.addWidget(self.export_button)
        self.clear_button = _button("清空", "clear", flat=True)
        self.clear_button.clicked.connect(self.clear_lines)
        toolbar.addWidget(self.clear_button)
        content.addLayout(toolbar)
        rule = QFrame()
        rule.setObjectName("rule")
        content.addWidget(rule)
        self._body = QStackedWidget()
        blank = QWidget()
        empty = QVBoxLayout(blank)
        empty.addStretch()
        wave = _label()
        rocket = QPixmap(str(Path(__file__).parent / "assets" / "deco_kit-rocket.webp"))
        if rocket.isNull():
            wave.setPixmap(_glyph("wave", "#786cb2", 48))
        else:
            wave.setPixmap(
                rocket.scaled(
                    72,
                    72,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
            wave.setToolTip("梦限大みゅーたいぷ · ©BanG Dream! Project　非官方工具，与官方无关联")
        empty.addWidget(wave, 0, Qt.AlignmentFlag.AlignCenter)
        self._prompt = _label()
        empty.addWidget(self._prompt, 0, Qt.AlignmentFlag.AlignCenter)
        empty.addStretch()
        self._body.addWidget(blank)
        self.transcript = _Transcript()
        self._body.addWidget(self.transcript)
        content.addWidget(self._body, 1)
        root.addWidget(paper, 1)
        self._footer = QHBoxLayout()
        self._dot = _label("●")
        self._footer.addWidget(self._dot)
        self._status = _label("", "status")
        self._status.setWordWrap(True)
        self._footer.addWidget(self._status, 1)
        self._engine_note = _label()
        self._footer.addWidget(self._engine_note)
        self.asr_button = _button("识别模型", flat=True)
        self.asr_button.clicked.connect(self.asrRequested.emit)
        self._footer.addWidget(self.asr_button)
        self.cleanup_button = _button("清理数据", flat=True)
        self.cleanup_button.clicked.connect(self.cleanupRequested.emit)
        self._footer.addWidget(self.cleanup_button)
        root.addLayout(self._footer)

        self.setMinimumSize(450, 470)
        geo = self.screen().availableGeometry()
        self.resize(min(880, geo.width() - 24), min(668, geo.height() - 50))
        self._reflow()
        self._refresh_count()
        self.apply_settings(settings)
        self.set_running(False)

    def childEvent(self, event):
        # 只监听本窗口直接打开的设置弹窗，不影响文件选择器、系统消息框等。
        if event.type() == QEvent.Type.ChildPolished:
            child = event.child()
            if isinstance(child, QDialog) and not isinstance(child, (QFileDialog, QMessageBox)):
                child.installEventFilter(self._backdrop)
        super().childEvent(event)

    def _reflow(self):
        margin = max(0, self._settings["appearance"].get("ui_size", 14) - 14) * 38
        self._engine_note.setVisible(self.width() >= 630 + margin)
        narrow = self.width() < 790 + margin
        if narrow == self._narrow:
            return
        self._narrow = narrow
        self._brand.setText("YumeMita" if narrow else "YumeMita Translate")
        for button in (self.overlay, self.appearance_button, self.preferences):
            button.setText("" if narrow else button.accessibleName())
        columns = 2 if narrow else 4
        for i, block in enumerate(self._fields.values()):
            self._controls.removeWidget(block)
            self._controls.addWidget(block, i // columns, i % columns)
            self._controls.setColumnStretch(i, 1 if i < columns else 0)

    def resizeEvent(self, event):
        self._reflow()
        super().resizeEvent(event)

    def values(self):
        return dict(self._settings)

    def _save_geometry(self, geometry):
        # 只在释放鼠标时保存一次，拖动过程中没有磁盘写入。
        style = dict(self._settings["appearance"], geometry=geometry)
        self._settings["appearance"] = self._appearance = style
        self._changed()

    def _open_appearance(self):
        dialog = self._appearance_editor = AppearanceDialog(self, self._appearance)
        dialog.finished.connect(self._finish_appearance)
        dialog.open()

    def _finish_appearance(self, result):
        dialog = self._appearance_editor
        if result == QDialog.DialogCode.Accepted:
            value = dict(self._appearance, **dialog.values())
            if dialog.image_changes:
                # 替换图片时开关值仍为 True，也要重新加载刚写入的文件。
                self._appearance = None
            self.apply_settings({"appearance": value})
            self._changed()
        dialog.deleteLater()
        self._appearance_editor = None

    def _apply_appearance(self, value):
        style = normalize(value)
        self._settings["appearance"] = style
        if self._appearance == style:
            return
        self._appearance = style
        self._backdrop.image = saved_image("main", style)
        self._backdrop.light = style["theme"] == "light"
        self.update()
        colors = color_scheme(style["theme"] == "light")
        self.setStyleSheet(stylesheet(dict(style, main_image=not self._backdrop.image.isNull())))
        self._logo.setPixmap(_glyph("brand", colors["active"], 30))
        for button in (
            self.overlay,
            self.preferences,
            self.appearance_button,
            self.clear_button,
            self.export_button,
        ):
            button.setIcon(QIcon(_glyph(button.property("glyph"), colors["dim"])))
        self._narrow = None
        self._reflow()
        self.transcript.colors = colors
        self.transcript.text_style = style
        self.transcript.speaker_colors = {
            who: colors["speakers"][i] for who, i in self._speakers.items()
        }
        for row in self._lines():
            row.width = 0
        self.transcript.scheduleDelayedItemsLayout()
        self.transcript.viewport().update()
        self.floating.configure(style)

    def apply_settings(self, settings: dict):
        self._syncing = True
        try:
            self._settings.update(settings)
            self._apply_appearance(self._settings.get("appearance"))
            if self._settings["engine"] != "api":
                self._settings.update(engine="local", target="简体中文")
            for key, combo in self.choices.items():
                if (
                    key == "source"
                    and self._settings[key].startswith("speaker:")
                    and combo.findData(self._settings[key]) < 0
                ):
                    combo.refresh_speakers()
                index = combo.findData(self._settings[key])
                combo.setCurrentIndex(max(0, index))
                self._settings[key] = combo.currentData()
            self.translate.setChecked(bool(self._settings["translate"]))
            self.overlay.setChecked(bool(self._settings["overlay"]))
            if self._editor is not None:
                self._editor.load(settings)
            self._enable_fields()
        finally:
            self._syncing = False

    def _enable_fields(self):
        local = self._settings["engine"] == "local"
        translating = self.translate.isChecked()
        for key, combo in self.choices.items():
            combo.setEnabled(not self._running and (key != "target" or (translating and not local)))
        self.translate.setEnabled(not self._running)
        self.preferences.setEnabled(not self._running)
        self.asr_button.setEnabled(not self._running)
        self.cleanup_button.setEnabled(not self._running)
        self.cleanup_button.setToolTip(
            "停止识别后可清理数据" if self._running else "选择要清理的文件"
        )
        self.asr_button.setToolTip("停止识别后可切换模型" if self._running else "选择识别模型")
        asr = self._settings.get("asr")
        modes = dict(
            balanced="日语增强" if self.choices["language"].currentData() == "ja" else "流式",
            whisper="Whisper " + self._settings.get("whisper_variant", "small"),
            fast="轻量",
        )
        self.asr_button.setText("识别模型 · " + modes.get(asr, "流式"))
        self._engine_note.setText(
            "仅转写" if not translating else ("本地日译中" if local else "模型接口")
        )
        self._language_note.setVisible(
            translating and local and self.choices["language"].currentData() != "ja"
        )

    def stage_profile(self, profile: dict):
        """Preview an import in the open editor without committing it on cancel."""
        if self._editor is not None:
            self._editor.stage_import(profile)
        else:
            self.apply_settings(profile)

    def _changed(self):
        if self._syncing:
            return
        self._settings.update({k: field.currentData() for k, field in self.choices.items()})
        self._settings.update(
            overlay=self.overlay.isChecked(), translate=self.translate.isChecked()
        )
        self._enable_fields()
        self.settingsChanged.emit(dict(self._settings))

    def _overlay_changed(self, enabled):
        if enabled:
            self.floating.display(self._recent_lines(), hint=True)
        else:
            self.floating.clear()
        self._changed()

    def _open_preferences(self):
        from preferences import TranslationDialog

        self._editor = TranslationDialog(self)
        self._editor.load(self._settings)
        self._editor.finished.connect(self._finish_preferences)
        self._editor.open()

    def _finish_preferences(self, result):
        if result == QDialog.DialogCode.Accepted:
            self.apply_settings(self._editor.values())
            self.settingsChanged.emit(dict(self._settings))
        self._editor.deleteLater()
        self._editor = None

    def _run_clicked(self):
        if self._running:
            self.stopRequested.emit()
        else:
            self._ignored.clear()
            self.startRequested.emit(dict(self._settings))

    def set_running(self, running: bool):
        self._running = running
        self._enable_fields()
        self.action.setText("停止识别" if running else "开始识别")
        self.action.setAccessibleName(self.action.text())
        self.action.setToolTip(self.action.text())
        self.action.setObjectName("stop" if running else "action")
        self.action.setIcon(
            QIcon(_glyph("stop", "#ffa6b7") if running else _glyph("play", "#19152e"))
        )
        self.action.style().unpolish(self.action)
        self.action.style().polish(self.action)
        self._prompt.setText("正在听，等待说话声" if running else "点击「开始识别」查看实时字幕")
        self._dot.setStyleSheet("color: #65debf;" if running else "color: #8790a9;")
        self.status("正在识别" if running else "就绪")

    def status(self, message: str):
        self._status.setText(message)
        self._status.setToolTip(message)

    def _lines(self):
        return [item.data(_USER) for item in self._items.values()]

    def _recent_lines(self):
        rows = islice(reversed(self._items.values()), self.floating.MAX_ROWS)
        return [item.data(_USER) for item in rows][::-1]

    def _refresh_count(self):
        self._body.setCurrentIndex(1 if self._items else 0)
        self.clear_button.setEnabled(bool(self._items))
        self.export_button.setEnabled(any(item.data(_USER).done for item in self._items.values()))
        self.count.setText(f"  {len(self._items)} 条" if self._items else "")

    def update_line(self, key: str, speaker: str, original: str, translation: str, done: bool):
        if key in self._ignored:
            if done or not original:
                self._ignored.discard(key)
            return
        follow = self.transcript.at_bottom()
        item = self._items.get(key)
        if not original:
            if item is None:
                return
            del self._items[key]
            self.transcript.takeItem(self.transcript.row(item))
        else:
            speaker = speaker.strip(" 【】[]")
            if speaker and speaker not in self._speakers:
                if len(self._speakers) >= 64:
                    self._speakers.clear()
                    self.transcript.speaker_colors.clear()
                palette = self.transcript.colors["speakers"]
                i = self._speakers[speaker] = len(self._speakers) % len(palette)
                self.transcript.speaker_colors[speaker] = palette[i]
            stamp = (
                item.data(_USER).stamp if item is not None else datetime.now().strftime("%H:%M:%S")
            )
            tint = color_scheme(False)["speakers"][self._speakers.get(speaker, 0)]
            line = _Line(speaker, original, translation, done, tint, stamp)
            if item is None:
                item = QListWidgetItem()
                item.setData(_USER, line)
                self._items[key] = item
                self.transcript.addItem(item)
                if len(self._items) > MAX_LINES:
                    oldest = next(
                        (k for k, i in self._items.items() if i.data(_USER).done),
                        next(iter(self._items)),
                    )
                    removed = self._items.pop(oldest)
                    self.transcript.takeItem(self.transcript.row(removed))
            else:
                item.setData(_USER, line)
        self._refresh_count()
        if self.overlay.isChecked():
            self.floating.display(self._recent_lines())
        if follow:
            self.transcript._scroll.start(0)

    def clear_lines(self):
        self._ignored.update(key for key, item in self._items.items() if not item.data(_USER).done)
        self._items.clear()
        self.transcript.clear()
        self.floating.clear()
        self._refresh_count()

    def _export(self):
        text = "\n\n".join(line.plain() for line in self._lines() if line.done)
        if not text:
            return
        folder = home() / "translations"
        try:
            folder.mkdir(exist_ok=True, parents=True)
        except OSError:
            folder = Path.home()
        proposed = folder / f"听译-{datetime.now():%Y%m%d-%H%M%S}.txt"
        path, _ = QFileDialog.getSaveFileName(
            self, "导出已完成记录", str(proposed), "文本文件 (*.txt)"
        )
        if not path:
            return
        try:
            Path(path).write_text(text + "\n", encoding="utf-8-sig")
        except OSError as exc:
            QMessageBox.warning(self, "导出失败", str(exc))
        else:
            self.status(f"已导出 {Path(path).name}")
            self._status.setToolTip(str(path))

    def closeEvent(self, event):
        self.floating.clear()
        self.closing.emit()
        super().closeEvent(event)
