"""本地背景图。图片选择、裁剪与预览只在内存中进行，应用外观后才保存副本。"""

from pathlib import Path

from PyQt6.QtCore import (
    QBuffer,
    QEvent,
    QIODevice,
    QObject,
    QPointF,
    QRectF,
    QSaveFile,
    QSize,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import QColor, QImage, QImageReader, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from settings import home

MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 16_000_000
MAX_SIDE = 12_000
SAVED_SIDE = 1920
TITLES = {"main": "界面背景", "caption": "字幕背景"}


def main_strength(light):
    """浅色主题需要给深色小字留出更多对比度。"""
    return 0.16 if light else 0.22


def image_path(key):
    """配置文件只记录开关。拒绝任意路径、符号链接和 Windows 目录联接。"""
    if key not in TITLES:
        raise ValueError("未知的背景类型")
    path = home() / "backgrounds" / f"{key}.jpg"
    for part in (path.parent.parent, path.parent, path):
        if part.is_symlink() or part.is_junction():
            raise OSError("请使用普通的本地背景目录。")
    return path


def _read_bytes(path):
    if not path.is_file():
        raise ValueError("无法打开这张图片。")
    with path.open("rb") as file:
        raw = file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("这张图超过 5 MB，请先缩小文件或换一张。")
    return raw


def read_image(path):
    """先读图头检查像素数，防止小文件解码后占用过多内存。"""
    data = QBuffer()
    data.setData(_read_bytes(Path(path)))
    data.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(data)
    if bytes(reader.format()) not in (b"png", b"jpeg", b"webp") or reader.supportsAnimation():
        raise ValueError("请选择 JPG、PNG 或 WebP 静态图片。")
    size = reader.size()
    if size.isEmpty():
        raise ValueError("无法读取图片尺寸，请换一张图。")
    if max(size.width(), size.height()) > MAX_SIDE or size.width() * size.height() > MAX_PIXELS:
        raise ValueError("图片尺寸过大。请缩小到 1600 万像素以内，长边不超过 12000 像素。")
    reader.setAutoTransform(True)
    image = reader.read()
    if image.isNull():
        raise ValueError("打开图片失败，文件可能不完整。")
    return image


def saved_image(key, style):
    if style.get(key + "_image") is True:
        try:
            return read_image(image_path(key))
        except (OSError, ValueError):
            pass  # 文件被清理或损坏时仍可启动，沿用原来的纯色背景。
    return QImage()


def encode_crop(source, crop, color):
    """限制常驻内存，重新绘制后编码，不带原图的 EXIF 或定位信息。"""
    size = crop.size().toSize().expandedTo(QSize(1, 1))
    if max(size.width(), size.height()) > SAVED_SIDE:
        size.scale(SAVED_SIDE, SAVED_SIDE, Qt.AspectRatioMode.KeepAspectRatio)
    image = QImage(size.expandedTo(QSize(1, 1)), QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.drawImage(QRectF(image.rect()), source, crop)
    painter.end()
    for quality in (92, 84, 72):
        output = QBuffer()
        output.open(QIODevice.OpenModeFlag.WriteOnly)
        if image.save(output, "JPEG", quality) and 0 < output.size() <= MAX_BYTES:
            return bytes(output.data())
    raise ValueError("保存后仍超过 5 MB 或编码失败，请缩小选区。")


def _write(path, data):
    if data is None:
        path.unlink(missing_ok=True)
        return
    if not 0 < len(data) <= MAX_BYTES:
        raise ValueError("背景图片大小须在 5 MB 以内。")
    path.parent.mkdir(parents=True, exist_ok=True)
    file = QSaveFile(str(path))
    if (
        not file.open(QIODevice.OpenModeFlag.WriteOnly)
        or file.write(data) != len(data)
        or not file.commit()
    ):
        raise OSError(file.errorString())


def save_changes(changes):
    """逐张原子替换。第二张保存失败时，恢复已修改的第一张。"""
    originals = {}
    try:
        for key, data in changes.items():
            path = image_path(key)
            previous = _read_bytes(path) if path.exists() else None
            _write(path, data)
            originals[path] = previous
    except (OSError, ValueError):
        for path, old in originals.items():
            _write(path, old)
        raise


def centered_crop(rect, target):
    """按目标窗口的宽高比居中截取，不拉伸图片。"""
    size = rect.size().scaled(
        target.width(), target.height(), Qt.AspectRatioMode.KeepAspectRatioByExpanding
    )
    ratio = rect.width() / size.width()
    region = QRectF(0, 0, target.width() * ratio, target.height() * ratio)
    region.moveCenter(rect.center())
    return region


def draw_picture(painter, dest, image, opacity=1, crop=None):
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.setOpacity(opacity)
    painter.drawImage(dest, image, centered_crop(crop or QRectF(image.rect()), dest))
    painter.restore()


class Backdrop(QObject):
    """主窗口与设置弹窗共享一张图片，直接在控件之前绘制，无需写入样式表路径。"""

    def __init__(self, window):
        super().__init__(window)
        self.image = QImage()
        self.light = False
        window.installEventFilter(self)

    def eventFilter(self, window, event):
        if event.type() == QEvent.Type.Paint and not self.image.isNull():
            painter = QPainter(window)
            draw_picture(painter, QRectF(window.rect()), self.image, main_strength(self.light))
            painter.end()
        return False


class CropCanvas(QWidget):
    """始终以原图坐标记录选区，改变窗口大小不会改变最终裁剪范围。"""

    changed = pyqtSignal()

    def __init__(self, image, target):
        super().__init__()
        self.image = image
        self.target = target
        self.bounds = QRectF(image.rect())
        self.crop = centered_crop(self.bounds, target)
        self._drag = None
        self.setMinimumSize(200, 128)
        self.setMouseTracking(True)

    def _scale(self):
        return min(
            (self.width() - 16) / self.bounds.width(), (self.height() - 16) / self.bounds.height()
        )

    def _view(self, region):
        k = self._scale()
        result = QRectF(0, 0, region.width() * k, region.height() * k)
        result.moveCenter(
            QRectF(self.rect()).center() + (region.center() - self.bounds.center()) * k
        )
        return result

    def select(self, region):
        x = min(max(0, region.x()), self.bounds.width() - region.width())
        y = min(max(0, region.y()), self.bounds.height() - region.height())
        self.crop = QRectF(x, y, region.width(), region.height()).intersected(self.bounds)
        self.update()
        self.changed.emit()

    def zoom(self, amount):
        # 缩放选框而非重采样图片，放大和缩小来回切换仍保留原始细节。
        size = self.crop.size() * amount
        if amount < 1 and min(size.width(), size.height()) < max(1, 12 / self._scale()):
            return
        if size.width() > self.bounds.width() or size.height() > self.bounds.height():
            size.scale(self.bounds.size(), Qt.AspectRatioMode.KeepAspectRatio)
        region = QRectF(QPointF(), size)
        region.moveCenter(self.crop.center())
        self.select(region)

    def wheelEvent(self, event):
        self.zoom(0.88 if event.angleDelta().y() > 0 else 1 / 0.88)
        event.accept()

    def _hit(self, pos):
        rect = self._view(self.crop)
        if not rect.adjusted(-7, -7, 7, 7).contains(pos):
            return ""
        side = ""
        if abs(rect.left() - pos.x()) <= 6:
            side = "l"
        elif abs(rect.right() - pos.x()) <= 6:
            side = "r"
        if abs(rect.top() - pos.y()) <= 6:
            side += "t"
        elif abs(rect.bottom() - pos.y()) <= 6:
            side += "b"
        return side or "move"

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            self._drag = self._hit(pos), pos, self.crop

    def mouseReleaseEvent(self, event):
        self._drag = None

    def mouseMoveEvent(self, event):
        pos = event.position()
        if not self._drag:
            mode = self._hit(pos)
            cursors = Qt.CursorShape
            self.setCursor(
                cursors.SizeAllCursor
                if mode == "move"
                else cursors.SizeFDiagCursor
                if mode in ("lt", "rb")
                else cursors.SizeBDiagCursor
                if mode in ("rt", "lb")
                else cursors.SizeHorCursor
                if mode in ("l", "r")
                else cursors.SizeVerCursor
                if mode in ("t", "b")
                else cursors.CrossCursor
            )
            return
        mode, start, original = self._drag
        delta = (pos - start) / self._scale()
        if mode == "move":
            self.select(original.translated(delta))
            return
        minimum = max(1, 12 / self._scale())
        if not mode:
            point = (start - self._view(self.bounds).topLeft()) / self._scale()
            rect = QRectF(point, point + delta).normalized().intersected(self.bounds)
            if min(rect.width(), rect.height()) >= minimum:
                self.select(rect)
            return
        rect = QRectF(original)
        if "l" in mode:
            rect.setLeft(max(0, min(rect.right() - minimum, rect.left() + delta.x())))
        if "r" in mode:
            rect.setRight(
                min(self.bounds.width(), max(rect.left() + minimum, rect.right() + delta.x()))
            )
        if "t" in mode:
            rect.setTop(max(0, min(rect.bottom() - minimum, rect.top() + delta.y())))
        if "b" in mode:
            rect.setBottom(
                min(self.bounds.height(), max(rect.top() + minimum, rect.bottom() + delta.y()))
            )
        self.select(rect)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#0d1016"))
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(self._view(self.bounds), self.image)
        rect = self._view(self.crop)
        outside = QPainterPath()
        outside.addRect(QRectF(self.rect()))
        outside.addRect(rect)
        painter.fillPath(outside, QColor(0, 0, 0, 145))
        painter.setPen(QPen(QColor(255, 255, 255, 95), 1))
        for ratio in (1 / 3, 2 / 3):
            x = rect.left() + rect.width() * ratio
            y = rect.top() + rect.height() * ratio
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
        painter.setPen(QPen(QColor("#e5e0ff"), 2))
        painter.drawRect(rect)
        for pt in (rect.topLeft(), rect.topRight(), rect.bottomLeft(), rect.bottomRight()):
            painter.fillRect(QRectF(pt.x() - 4, pt.y() - 4, 8, 8), QColor("#ffffff"))
        painter.end()


class Preview(QWidget):
    def __init__(self, canvas, color, caption):
        super().__init__()
        self.canvas = canvas
        self.color = QColor(color)
        self.caption = caption
        self.setMinimumSize(152, 80)
        canvas.changed.connect(self.update)

    def paintEvent(self, event):
        target = self.canvas.target.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        frame = QRectF(0, 0, target.width(), target.height())
        frame.moveCenter(QRectF(self.rect()).center())
        painter = QPainter(self)
        painter.fillRect(frame, self.color)
        alpha = 0.42 if self.caption else main_strength(self.color.lightness() >= 128)
        draw_picture(painter, frame, self.canvas.image, alpha, self.canvas.crop)
        painter.setPen(QColor("white" if self.color.lightness() < 128 else "#151725"))
        painter.drawText(
            frame, Qt.AlignmentFlag.AlignCenter, "字幕预览" if self.caption else "界面预览"
        )
        painter.end()


class CropDialog(QDialog):
    def __init__(self, parent, image, key, target, color):
        super().__init__(parent)
        self.setWindowTitle("裁剪" + TITLES[key])
        self.color = color
        self.canvas = canvas = CropCanvas(image, target)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)
        layout.addWidget(QLabel("拖动选框移动位置，拖边角调整大小，滚轮缩放。"))
        middle = QHBoxLayout()
        middle.addWidget(canvas, 3)
        side = QVBoxLayout()
        side.addWidget(Preview(canvas, color, key == "caption"), 1)
        note = QLabel("图片会居中铺满窗口，边缘可能被裁掉。")
        note.setObjectName("small")
        note.setWordWrap(True)
        side.addWidget(note)
        middle.addLayout(side, 1)
        layout.addLayout(middle, 1)
        actions = QHBoxLayout()
        for title, callback in (
            ("放大", lambda: canvas.zoom(0.8)),
            ("缩小", lambda: canvas.zoom(1.25)),
            ("全图", lambda: canvas.select(canvas.bounds)),
            ("匹配窗口", lambda: canvas.select(centered_crop(canvas.bounds, target))),
        ):
            button = QPushButton(title)
            button.setAutoDefault(False)
            button.clicked.connect(callback)
            actions.addWidget(button)
        actions.addStretch()
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        use = QPushButton("使用裁剪")
        use.setDefault(True)
        use.setObjectName("action")
        use.clicked.connect(self.accept)
        actions.addWidget(use)
        layout.addLayout(actions)
        area = self.screen().availableGeometry()
        self.resize(min(790, area.width() - 30), min(500, area.height() - 60))

    def result_bytes(self):
        return encode_crop(self.canvas.image, self.canvas.crop, self.color)


def choose_image(parent, key, target, color):
    filename, _ = QFileDialog.getOpenFileName(
        parent, "选择" + TITLES[key], "", "静态图片 (*.jpg *.jpeg *.png *.webp)"
    )
    if not filename:
        return None
    try:
        image = read_image(filename)
        editor = CropDialog(parent, image, key, target, color)
        try:
            if editor.exec() == QDialog.DialogCode.Accepted:
                return editor.result_bytes()
        finally:
            editor.deleteLater()
    except (OSError, ValueError) as exc:
        QMessageBox.warning(parent, "图片无法使用", str(exc))
    return None
