"""Draw the new texts. The preview and the export share this code, so they always match."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Iterable, Tuple

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPainterPathStroker,
                           QTransform)

from .erase import Eraser
from .model import ERASE_AUTO, ERASE_BOX, TextItem

EM = 100.0


@lru_cache(maxsize=1024)
def _line_path(text: str, family: str, bold: bool, italic: bool) -> Tuple[QPainterPath, float]:
    """One line at a size of 100, baseline at y=0, with its advance width."""
    f = QFont(family)
    f.setPixelSize(int(EM))
    f.setBold(bold)
    f.setItalic(italic)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    p = QPainterPath()
    p.setFillRule(Qt.FillRule.WindingFill)
    p.addText(0, 0, f, text)
    return p, QFontMetricsF(f).horizontalAdvance(text)


def ink(text: str, family: str, bold: bool, italic: bool) -> QRectF:
    return _line_path(text, family, bold, italic)[0].boundingRect()


@dataclass
class Layout:
    path: QPainterPath      # in video pixels, before rotation
    rect: QRectF
    center: QPointF         # rotation centre
    size: float
    angle: float

    def transform(self) -> QTransform:
        t = QTransform()
        t.translate(self.center.x(), self.center.y())
        t.rotate(self.angle)
        t.translate(-self.center.x(), -self.center.y())
        return t


def layout(item: TextItem, t: float, width: int) -> Layout:
    s = item.style
    cx, cy, scale = item.place(t)
    cx, cy = cx + item.offset[0], cy + item.offset[1]
    lines = item.text.split("\n")
    parts = [_line_path(x, s.family, s.bold, s.italic) for x in lines]
    widest = max((p.boundingRect().width() for p, _ in parts), default=0.0)
    size = s.size * scale
    ends = item.ink or (-item.w / 2, item.w / 2)
    left, right = cx + ends[0] * scale, cx + ends[1] * scale
    if s.autofit and widest > 0:
        if s.align == "left":
            room = width * 0.98 - left
        elif s.align == "right":
            room = right - width * 0.02
        else:
            room = 2 * min(cx, width - cx) - width * 0.04
        if item.lines:      # stay close to the space the original used
            room = min(room, max(item.w * scale * 1.35, size * 3))
        size *= min(1.0, max(0.55, room / (widest * size / EM))) if room > 0 else 0.55
    k = size / EM
    pitch = s.spacing * size
    old = max(1, len(item.lines)) if item.lines else len(lines)
    y = cy + item.baseline * scale + (old - 1) * s.spacing * s.size * scale / 2 - (len(lines) - 1) * pitch / 2
    out = QPainterPath()
    out.setFillRule(Qt.FillRule.WindingFill)
    for p, _ in parts:
        b = p.boundingRect()
        if s.align == "left":
            x = left - b.left() * k
        elif s.align == "right":
            x = right - b.right() * k
        else:
            x = cx - b.center().x() * k
        out.addPath(QTransform(k, 0, 0, k, x, y).map(p))
        y += pitch
    rect = out.boundingRect()
    if rect.isEmpty():
        rect = QRectF(left, cy - item.h * scale / 2, item.w * scale, item.h * scale)
    return Layout(out, rect, QPointF(cx, cy), size, item.angle)


def original_rect(item: TextItem, t: float) -> QRectF:
    cx, cy, s = item.place(t)
    return QRectF(cx - item.w * s / 2, cy - item.h * s / 2, item.w * s, item.h * s)


@lru_cache(maxsize=256)
def _rows(text: str, family: str, bold: bool) -> Tuple[np.ndarray, int]:
    """Ink on each pixel row at a size of 100, and the row of the baseline."""
    p, _ = _line_path(text, family, bold, False)
    b = p.boundingRect()
    base = int(EM * 1.5)
    img = QImage(max(1, int(b.width()) + 4), int(EM * 2.2), QImage.Format.Format_Grayscale8)
    img.fill(0)
    q = QPainter(img)
    q.setRenderHint(QPainter.RenderHint.Antialiasing)
    q.translate(2 - b.left(), base)
    q.fillPath(p, QColor("white"))
    q.end()
    a = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())[:, :img.width()]
    return a.sum(axis=1).astype(np.float32) / 255, base


def _match_rows(seen: np.ndarray, text: str, family: str, bold: bool, k: float):
    """Slide and stretch the font over the observed rows. Returns (score, height ratio, baseline row)."""
    rows, base = _rows(text, family, bold)
    best = (-1.0, 1.0, 0.0)
    norm = float(np.sqrt((seen ** 2).sum())) or 1.0
    for v in np.arange(0.76, 1.36, 0.04):
        size = max(4, int(round(len(rows) * k * v)))
        r = np.interp((np.arange(size) + 0.5) / (k * v) - 0.5, np.arange(len(rows)), rows) * k
        full = np.correlate(np.pad(seen, size), r, "valid")
        i = int(np.argmax(full))
        score = full[i] / (norm * (float(np.sqrt((r ** 2).sum())) or 1.0)) - 0.25 * abs(np.log(v))
        if score > best[0]:
            best = (float(score), float(v), i - size + (base + 0.5) * k * v)
    return best


def fit_style(item: TextItem, width: int) -> None:
    """Choose the size, weight and position that reproduce the original text."""
    s = item.style
    l, t, r, b = getattr(item, "_extent", (-item.w / 2, -item.h * 0.38, item.w / 2, item.h * 0.38))
    first = item.original.split("\n")[0]
    normal, bold = (ink(first, s.family, x, False) for x in (False, True))
    if normal.isEmpty():
        s.size = item.h * 0.8
        item.baseline = item.h * 0.3
        return
    line = item.lines[0]
    if r - l < line.w - 0.7 * line.h:       # a first or last letter was not recognised as such
        # Only pixels of the same colour count: a coloured dot beside the text is not a letter.
        half = (line.w - 0.2 * line.h) / 2
        a, b2 = getattr(item, "_reach", (line.dx - half, line.dx + half))
        l, r = min(l, max(a, line.dx - half)), max(r, min(b2, line.dx + half))
    item.ink = [round(float(l), 1), round(float(r), 1)]
    if hasattr(item, "_profile"):
        seen, top = item._profile
        fits = []
        for heavy, box in ((False, normal), (True, bold)):
            k = (r - l) / box.width()
            _, v, base = _match_rows(seen, first, s.family, heavy, k)
            amount = float(_rows(first, s.family, heavy)[0].sum()) * k * k * v
            fits.append((abs(np.log(max(float(seen.sum()), 1.0) / max(amount, 1.0))), heavy, k * np.sqrt(v), base))
        _, s.bold, k, base = min(fits)
        item.baseline = round(float(base + top), 2)
    else:
        k = min((b - t) / normal.height(), (r - l) / normal.width() * 1.1)
        item.baseline = round(float((t + b) / 2 - (normal.top() + normal.bottom()) / 2 * k), 2)
    size = float(EM * k)
    if not np.isfinite(size) or not 0.4 * line.h <= size <= 1.5 * line.h:
        size = 0.8 * line.h     # not believable: rely on the height of the box
        item.baseline = round(line.dy + 0.28 * line.h, 2)
    s.size = round(size, 1)
    if len(item.lines) > 1:
        s.spacing = round(min(max(item._pitch / s.size, 0.8), 2.5), 3)
        s.align = item._align
    else:
        cx = item.path[0][1]
        s.align = "center" if abs(cx - width / 2) < 0.04 * width else "left"


class Compositor:
    def __init__(self):
        self.eraser = Eraser()

    def apply(self, frame: np.ndarray, t: float, items: Iterable[TextItem]) -> bool:
        """Edit a BGR frame in place. False when nothing had to change."""
        shown = [i for i in items if i.active(t)]
        todo = [i for i in shown if i.edited]
        if not todo:
            return False
        gone = set()
        for it in todo:
            self.eraser.apply(frame, it, t, shown, frozenset(gone))
            if it.erase == ERASE_AUTO:
                gone.add(it.id)
            if it.added and it.text.strip():
                lay = layout(it, t, frame.shape[1])
                c, pad = lay.transform().map(lay.rect.center()), lay.size * 0.2
                self.eraser.behind(frame, it, (c.x(), c.y(), lay.rect.width() + 2 * pad, lay.rect.height() + 2 * pad),
                                   lay.angle)
        h, w = frame.shape[:2]
        img = QImage(frame.data, w, h, frame.strides[0], QImage.Format.Format_BGR888)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for it in todo:
            self._draw(p, it, t, w)
        p.end()
        return True

    @staticmethod
    def _draw(p: QPainter, it: TextItem, t: float, width: int):
        lay = layout(it, t, width)
        s = it.style
        p.save()
        if lay.angle:
            p.setTransform(lay.transform())
        p.setPen(Qt.PenStyle.NoPen)
        if it.erase == ERASE_BOX:
            pad = lay.size * 0.25
            r = lay.rect if it.text.strip() else QRectF()
            if it.lines:
                r = r.united(original_rect(it, t))
            p.setBrush(QColor(s.box_color))
            p.drawRoundedRect(r.adjusted(-pad, -pad * 0.6, pad, pad * 0.6), pad * 0.4, pad * 0.4)
        if it.text.strip():
            if s.outline > 0:
                st = QPainterPathStroker()
                st.setWidth(2 * s.outline * lay.size / max(s.size, 1e-3))
                st.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                p.fillPath(st.createStroke(lay.path), QColor(s.outline_color))
            p.fillPath(lay.path, QColor(s.color))
        p.restore()
