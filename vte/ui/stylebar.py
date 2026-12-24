"""Look and timing of the selected text."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPixmap
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFontComboBox, QHBoxLayout, QLabel,
                               QPushButton, QToolButton, QVBoxLayout, QWidget)

from ..model import ERASE_AUTO, ERASE_BLUR, ERASE_BOX, ERASE_NONE
from .lang import tr


class ColorButton(QPushButton):
    picked = Signal(str)

    def __init__(self, tip):
        super().__init__(toolTip=tr(tip))
        self.tip, self.value = tip, ""
        self.setFixedWidth(38)
        self.clicked.connect(self._pick)

    def show_color(self, c):
        self.value = c
        px = QPixmap(20, 16)
        px.fill(QColor(c))
        self.setIcon(QIcon(px))

    def _pick(self):
        c = QColorDialog.getColor(QColor(self.value), self, tr(self.tip))
        if c.isValid():
            self.picked.emit(c.name())


class StyleBar(QWidget):
    style_changed = Signal(str, object)     # attribute, value
    item_changed = Signal(str, object)

    def __init__(self):
        super().__init__()
        self.loading = False
        self.font = QFontComboBox(editable=True)
        self.font.setMinimumWidth(150)
        self.size = self._spin(4, 1000, 1, 1)
        self.bold = QToolButton(text="B", checkable=True, toolTip=tr("Bold"))
        self.italic = QToolButton(text="I", checkable=True, toolTip=tr("Italic"))
        f = QFont(self.font.font())
        f.setBold(True)
        self.bold.setFont(f)
        f = QFont(self.font.font())
        f.setItalic(True)
        self.italic.setFont(f)
        self.color = ColorButton("Text colour")
        self.align = QComboBox()
        for v, s in (("left", "Left"), ("center", "Centre"), ("right", "Right")):
            self.align.addItem(tr(s), v)
        self.autofit = QCheckBox(tr("Shrink to fit"))
        self.outline = self._spin(0, 60, 0.5, 1)
        self.outline_color = ColorButton("Outline colour")
        self.erase = QComboBox()
        self.box_color = ColorButton("Box colour")
        self.start = self._spin(0, 1e6, 0.04, 2, " s")
        self.end = self._spin(0, 1e6, 0.04, 2, " s")

        a, b = QHBoxLayout(), QHBoxLayout()
        for w in (self.font, QLabel(tr("Size")), self.size, self.bold, self.italic, self.color, self.align,
                  self.autofit):
            a.addWidget(w)
        a.addStretch()
        for w in (QLabel(tr("Outline")), self.outline, self.outline_color, QLabel(tr("Behind the text")), self.erase,
                  self.box_color, QLabel(tr("Start")), self.start, QLabel(tr("End")), self.end):
            b.addWidget(w)
        b.addStretch()
        box = QVBoxLayout(self)
        box.setContentsMargins(8, 4, 8, 4)
        box.setSpacing(6)
        box.addLayout(a)
        box.addLayout(b)

        s = self._style
        self.font.currentFontChanged.connect(lambda f: s("family", f.family()))
        self.size.valueChanged.connect(lambda v: s("size", v))
        self.bold.toggled.connect(lambda v: s("bold", v))
        self.italic.toggled.connect(lambda v: s("italic", v))
        self.autofit.toggled.connect(lambda v: s("autofit", v))
        self.outline.valueChanged.connect(lambda v: s("outline", v))
        self.align.currentIndexChanged.connect(lambda _: s("align", self.align.currentData()))
        self.color.picked.connect(lambda c: s("color", c))
        self.outline_color.picked.connect(lambda c: s("outline_color", c))
        self.box_color.picked.connect(lambda c: s("box_color", c))
        self.erase.currentIndexChanged.connect(lambda _: self._item("erase", self.erase.currentData()))
        self.start.valueChanged.connect(lambda v: self._item("start", v))
        self.end.valueChanged.connect(lambda v: self._item("end", v))

    @staticmethod
    def _spin(lo, hi, step, digits, suffix=""):
        s = QDoubleSpinBox(minimum=lo, maximum=hi, singleStep=step, decimals=digits, suffix=suffix)
        s.setKeyboardTracking(False)
        s.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        return s

    def _style(self, k, v):
        if not self.loading:
            self.style_changed.emit(k, v)

    def _item(self, k, v):
        if not self.loading and v is not None:
            self.item_changed.emit(k, v)

    def load(self, it, duration):
        self.loading = True
        s = it.style
        self.font.setCurrentFont(QFont(s.family))
        self.size.setValue(s.size)
        self.bold.setChecked(s.bold)
        self.italic.setChecked(s.italic)
        self.color.show_color(s.color)
        self.align.setCurrentIndex(self.align.findData(s.align))
        self.autofit.setChecked(s.autofit)
        self.outline.setValue(s.outline)
        self.outline_color.show_color(s.outline_color)
        modes = [(ERASE_AUTO, "Erase" if it.added else "Erase the original"), (ERASE_BLUR, "Blur"),
                 (ERASE_BOX, "Coloured box"), (ERASE_NONE, "Leave as it is")]
        self.erase.clear()
        for v, name in modes:
            self.erase.addItem(tr(name), v)
        self.erase.setCurrentIndex(self.erase.findData(it.erase))
        self.box_color.show_color(s.box_color)
        self.box_color.setVisible(it.erase == ERASE_BOX)
        self.start.setValue(it.start)
        self.end.setValue(min(it.end, duration))
        self.loading = False
