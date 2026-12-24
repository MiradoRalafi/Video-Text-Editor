"""The video picture, on which texts are clicked, moved and resized."""
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..draw import layout, original_rect

HANDLE = 6


class Canvas(QWidget):
    selected = Signal(object)       # item id or None
    edit = Signal(str)
    begin = Signal(str)             # a drag starts on this item
    moved = Signal(str, float, float)
    resized = Signal(str, float)

    def __init__(self):
        super().__init__()
        self.image = QImage()
        self.items = []
        self.t = 0.0
        self.current = None
        self.clean = False          # hide the frames while playing or comparing
        self.drag = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def sizeHint(self):
        return QSize(800, 450)

    def minimumSizeHint(self):
        return QSize(320, 180)

    def set_image(self, img):
        self.image = img
        self.update()

    # --- geometry

    def view(self):
        """Scale and origin of the video inside the widget."""
        if self.image.isNull():
            return 1.0, QPointF()
        w, h = self.image.width(), self.image.height()
        k = min(self.width() / w, self.height() / h)
        return k, QPointF((self.width() - w * k) / 2, (self.height() - h * k) / 2)

    def to_video(self, p):
        k, o = self.view()
        return QPointF((p.x() - o.x()) / k, (p.y() - o.y()) / k)

    def shape_of(self, item):
        """Frame of an item in video pixels, with its rotation."""
        lay = layout(item, self.t, self.image.width())
        gone = item.new_text is not None and not item.new_text.strip()
        rect = original_rect(item, self.t) if (not item.edited or gone) else lay.rect
        m = lay.size * 0.12
        return rect.adjusted(-m, -m, m, m), lay.transform()

    def visible_items(self):
        return [] if self.image.isNull() else [i for i in self.items if i.active(self.t)]

    def hit(self, pos):
        k, _ = self.view()
        p = self.to_video(pos)
        hits = []
        for it in self.visible_items():
            r, tf = self.shape_of(it)
            q = tf.inverted()[0].map(p)
            near = HANDLE * 1.6 / k
            if it.id == self.current:
                for c in (r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight()):
                    if abs(q.x() - c.x()) < near and abs(q.y() - c.y()) < near:
                        return it, True
            if r.adjusted(-near / 2, -near / 2, near / 2, near / 2).contains(q):
                hits.append((it.id != self.current, r.width() * r.height(), it))
        return (min(hits, key=lambda h: h[:2])[2], False) if hits else (None, False)

    # --- painting

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#101114"))
        if self.image.isNull():
            return
        p.setRenderHints(QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.Antialiasing)
        k, o = self.view()
        p.drawImage(QRectF(o.x(), o.y(), self.image.width() * k, self.image.height() * k), self.image)
        if self.clean:
            return
        for it in self.visible_items():
            r, tf = self.shape_of(it)
            p.save()
            p.translate(o)
            p.scale(k, k)
            p.setTransform(tf, True)
            on = it.id == self.current
            for color, width in (("#000000", 3.0), ("#4c9dff" if on else "#ffffff", 1.6 if on else 1.0)):
                c = QColor(color)
                c.setAlpha(110 if color == "#000000" else 255 if on else 170)
                pen = QPen(c, width)
                pen.setCosmetic(True)
                if not on and color != "#000000":
                    pen.setStyle(Qt.PenStyle.DashLine)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(r)
            if on:
                s = HANDLE / k
                p.setBrush(QColor("#ffffff"))
                for c in (r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight()):
                    p.drawRect(QRectF(c.x() - s / 2, c.y() - s / 2, s, s))
            p.restore()

    # --- mouse

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        it, corner = self.hit(e.position())
        self.selected.emit(it.id if it else None)
        if it:
            r, tf = self.shape_of(it)
            self.drag = dict(id=it.id, corner=corner, start=self.to_video(e.position()), offset=tuple(it.offset),
                             size=it.style.size, center=tf.map(r.center()), live=False)

    def mouseMoveEvent(self, e):
        p = self.to_video(e.position())
        if not self.drag:
            it, corner = self.hit(e.position())
            self.setCursor(Qt.CursorShape.SizeFDiagCursor if corner else
                           Qt.CursorShape.PointingHandCursor if it else Qt.CursorShape.ArrowCursor)
            return
        d = self.drag
        k, _ = self.view()
        delta = p - d["start"]
        if not d["live"]:
            if (abs(delta.x()) + abs(delta.y())) * k < 5:
                return      # a click, not a drag
            d["live"] = True
            self.begin.emit(d["id"])
        if d["corner"]:
            a, b = d["start"] - d["center"], p - d["center"]
            ratio = (b.x() ** 2 + b.y() ** 2) ** 0.5 / max((a.x() ** 2 + a.y() ** 2) ** 0.5, 1)
            self.resized.emit(d["id"], max(6.0, d["size"] * ratio))
        else:
            self.moved.emit(d["id"], d["offset"][0] + delta.x(), d["offset"][1] + delta.y())

    def mouseReleaseEvent(self, _):
        self.drag = None

    def mouseDoubleClickEvent(self, e):
        it, _ = self.hit(e.position())
        if it:
            self.edit.emit(it.id)
