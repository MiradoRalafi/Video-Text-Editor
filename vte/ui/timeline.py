"""When each text is shown. Drag the ends of a bar to change it."""
from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

RULER, ROW, LANES = 20, 18, 5


def clock(t: float, precise=False) -> str:
    t = max(t, 0.0)
    if precise:
        c = int(round(t * 100))
        return f"{c // 6000}:{c // 100 % 60:02d}.{c % 100:02d}"
    m, s = divmod(int(t), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class Timeline(QWidget):
    seek = Signal(float)
    selected = Signal(object)
    begin = Signal(str)
    span = Signal(str, float, float)

    def __init__(self):
        super().__init__()
        self.items, self.duration, self.fps = [], 1.0, 25.0
        self.t, self.current, self.drag = 0.0, None, None
        self.zoom, self.left = 1.0, 0.0     # visible part starts at `left` seconds
        self.lanes = {}
        self.setMouseTracking(True)
        self.setFixedHeight(RULER + ROW * LANES + 6)

    def sizeHint(self):
        return QSize(600, self.height())

    def set_items(self, items):
        self.items = items
        self.lanes, ends = {}, []
        for it in sorted(items, key=lambda i: i.start):
            for n, e in enumerate(ends):
                if e <= it.start + 1e-6:
                    ends[n] = it.end
                    break
            else:
                n = len(ends)
                ends.append(it.end)
            self.lanes[it.id] = n % LANES
        self.update()

    def set_time(self, t):
        self.t = t
        shown = self.duration / self.zoom
        if not self.drag and not self.left <= t <= self.left + shown:
            self.left = min(max(0.0, t - shown * 0.1), max(0.0, self.duration - shown))
        self.update()

    def x(self, t):
        return (t - self.left) / (self.duration / self.zoom) * (self.width() - 12) + 6

    def time(self, x):
        t = (x - 6) / (self.width() - 12) * (self.duration / self.zoom) + self.left
        return min(max(t, 0.0), self.duration)

    def bar(self, it):
        a, b = self.x(it.start), self.x(min(it.end, self.duration))
        return QRectF(a, RULER + self.lanes.get(it.id, 0) * ROW + 2, max(b - a - 1, 3), ROW - 4)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#1b1d22"))
        shown = self.duration / self.zoom
        step = next((s for s in (0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800)
                     if s / shown * self.width() > 70), 3600)
        p.setPen(QColor("#8b909a"))
        n = int(self.left / step)
        while n * step <= self.left + shown:
            x = self.x(n * step)
            p.drawLine(int(x), RULER - 5, int(x), RULER - 1)
            p.drawText(int(x) + 3, RULER - 6, clock(n * step) if step >= 1 else f"{n * step:.1f}")
            n += 1
        for it in sorted(self.items, key=lambda i: i.id == self.current):
            r = self.bar(it)
            if r.right() < 0 or r.left() > self.width():
                continue
            on = it.id == self.current
            c = QColor("#e08a3c" if it.added else "#3f83d9" if it.edited else "#4a4f5a")
            p.setBrush(c.lighter(125) if on else c)
            p.setPen(QPen(QColor("#ffffff"), 1.4) if on else Qt.PenStyle.NoPen)
            p.drawRoundedRect(r, 3, 3)
            if r.width() > 24:
                p.setPen(QColor("#ffffff"))
                label = (it.text.strip() or it.original).replace("\n", " ")
                p.drawText(r.adjusted(5, 0, -3, 0), Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextSingleLine,
                           p.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, int(r.width()) - 8))
        x = self.x(self.t)
        p.setPen(QPen(QColor("#ff5a5a"), 1.6))
        p.drawLine(int(x), 0, int(x), self.height())

    def hit(self, pos):
        found = []
        for it in self.items:
            r = self.bar(it)
            if r.adjusted(-4, 0, 4, 0).contains(pos):
                side = ""
                if r.width() > 14 or it.id == self.current:
                    if abs(pos.x() - r.left()) < 6:
                        side = "start"
                    elif abs(pos.x() - r.right()) < 6:
                        side = "end"
                found.append((it.id != self.current, r.width(), side, it))
        if not found:
            return None, ""
        best = min(found, key=lambda f: f[:2])
        return best[3], best[2]

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        it, side = self.hit(e.position()) if e.position().y() > RULER else (None, "")
        if it is None:
            self.drag = ("seek",)
            self.seek.emit(self.time(e.position().x()))
            return
        self.selected.emit(it.id)
        if side or it.added:
            self.drag = (side or "all", it.id, it.start, min(it.end, self.duration), e.position().x(), [False])

    def mouseMoveEvent(self, e):
        x = e.position().x()
        if not self.drag:
            it, side = self.hit(e.position())
            self.setCursor(Qt.CursorShape.SizeHorCursor if side else
                           Qt.CursorShape.PointingHandCursor if it else Qt.CursorShape.ArrowCursor)
            return
        if self.drag[0] == "seek":
            self.seek.emit(self.time(x))
            return
        side, id_, a, b, x0, live = self.drag
        if not live[0]:
            if abs(x - x0) < 4:
                return
            live[0] = True
            self.begin.emit(id_)
        frame = 1 / self.fps
        d = (x - x0) / (self.width() - 12) * self.duration / self.zoom
        d = round(d / frame) * frame
        if side == "start":
            a = min(max(0.0, a + d), b - frame)
        elif side == "end":
            b = max(min(self.duration, b + d), a + frame)
        else:
            d = min(max(d, -a), self.duration - b)
            a, b = a + d, b + d
        self.span.emit(id_, a, b)

    def mouseReleaseEvent(self, _):
        self.drag = None

    def wheelEvent(self, e):
        d = e.angleDelta().y() or e.angleDelta().x()
        shown = self.duration / self.zoom
        if e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.left -= d / 1200 * shown
        else:
            at = self.time(e.position().x())
            k = (at - self.left) / shown
            self.zoom = min(max(self.zoom * (1.25 if d > 0 else 0.8), 1.0), max(1.0, self.duration / 2))
            shown = self.duration / self.zoom
            self.left = at - k * shown
        self.left = min(max(0.0, self.left), max(0.0, self.duration - shown))
        self.update()
