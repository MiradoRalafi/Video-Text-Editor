"""The list of texts. Each one is edited in place."""
from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPlainTextEdit, QScrollArea, QToolButton,
                               QVBoxLayout, QWidget)

from .lang import tr
from .timeline import clock


class Editor(QPlainTextEdit):
    focused = Signal()
    leave = Signal(int)

    def __init__(self):
        super().__init__()
        self.setUndoRedoEnabled(False)      # the window handles undo for everything
        self.setTabChangesFocus(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.textChanged.connect(self.fit)
        self.fit()

    def fit(self):
        lines = min(max(1, self.document().size().toSize().height()), 6)
        self.setFixedHeight(int(lines * self.fontMetrics().lineSpacing() + 14))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit()

    def event(self, e):
        if e.type() == QEvent.Type.ShortcutOverride and (e.matches(QKeySequence.StandardKey.Undo)
                                                         or e.matches(QKeySequence.StandardKey.Redo)):
            e.ignore()
            return False
        return super().event(e)

    def wheelEvent(self, e):
        e.ignore()      # scroll the list instead

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.leave.emit(1)
        elif e.key() == Qt.Key.Key_Escape:
            self.clearFocus()
        else:
            super().keyPressEvent(e)

    def insertFromMimeData(self, m):
        self.insertPlainText(m.text().strip("\r\n"))

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self.focused.emit()


class Row(QFrame):
    def __init__(self, item, panel):
        super().__init__()
        self.id, self.panel, self.quiet = item.id, panel, False
        self.setObjectName("row")
        self.time = QLabel()
        self.time.setObjectName("time")
        self.source = QLabel()
        self.source.setWordWrap(True)
        self.source.setTextFormat(Qt.TextFormat.PlainText)
        self.remove = QToolButton()
        self.remove.setAutoRaise(True)
        self.remove.clicked.connect(self._remove)
        self.more = QToolButton(text="⋯", toolTip=tr("More"))
        self.more.setAutoRaise(True)
        self.more.clicked.connect(self._menu)
        self.editor = Editor()
        self.editor.setPlaceholderText(tr("Type the new text here"))
        self.editor.textChanged.connect(self._typed)
        self.editor.focused.connect(lambda: panel.selected.emit(self.id))
        self.editor.leave.connect(lambda d: panel.step(self.id, d))
        top = QHBoxLayout()
        top.addWidget(self.time)
        top.addStretch()
        top.addWidget(self.remove)
        top.addWidget(self.more)
        box = QVBoxLayout(self)
        box.setContentsMargins(10, 6, 8, 8)
        box.setSpacing(4)
        box.addLayout(top)
        box.addWidget(self.source)
        box.addWidget(self.editor)
        self.refresh(item)

    def refresh(self, item):
        self.item = item
        self.time.setText(clock(item.start))
        self.source.setText(tr("Added text") if item.added else item.original)
        gone = item.new_text == "" and not item.added
        self.remove.setText("↺" if gone else "✕")
        self.remove.setToolTip(tr("Restore the original") if gone else
                               tr("Delete this text") if item.added else tr("Remove from the video"))
        self.editor.setPlaceholderText(tr("Will be removed from the video") if gone else tr("Type the new text here"))
        value = item.new_text or ""
        if self.editor.toPlainText() != value:
            self.quiet = True
            self.editor.setPlainText(value)
            self.quiet = False
        state = "removed" if gone else "edited" if item.edited else "plain"
        if self.property("state") != state:
            self.setProperty("state", state)
            self.style().polish(self)

    def mark(self, on):
        if self.property("current") != on:
            self.setProperty("current", on)
            self.style().polish(self)

    def _typed(self):
        if not self.quiet:
            self.panel.typed.emit(self.id, self.editor.toPlainText())

    def _remove(self):
        self.panel.action.emit("restore" if self.item.new_text == "" and not self.item.added else "remove", self.id)

    def _menu(self):
        m = QMenu(self)
        entries = []
        if self.item.edited and not self.item.added:
            entries.append(("restore", "Restore the original"))
        if len(self.item.lines) > 1:
            entries.append(("split", "Split into separate lines"))
        if not self.item.added:
            entries.append(("merge", "Merge with the next text"))
        entries.append(("style_all", "Use this style for all edited texts"))
        for key, label in entries:
            m.addAction(tr(label)).triggered.connect(lambda _=False, k=key: self.panel.action.emit(k, self.id))
        m.exec(self.more.mapToGlobal(self.more.rect().bottomLeft()))

    def mousePressEvent(self, e):
        self.editor.setFocus()


class TextPanel(QWidget):
    selected = Signal(object)
    typed = Signal(str, str)
    action = Signal(str, str)

    def __init__(self):
        super().__init__()
        self.rows, self.order = {}, []
        self.title = QLabel(tr("Texts"))
        self.title.setObjectName("title")
        self.search = QLineEdit(placeholderText=tr("Search"), clearButtonEnabled=True)
        self.search.setObjectName("search")
        self.search.textChanged.connect(self._filter)
        head = QHBoxLayout()
        head.addWidget(self.title)
        head.addWidget(self.search, 1)
        self.body = QWidget()
        self.box = QVBoxLayout(self.body)
        self.box.setContentsMargins(0, 0, 6, 0)
        self.box.setSpacing(6)
        self.box.addStretch()
        self.area = QScrollArea(widgetResizable=True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.setWidget(self.body)
        out = QVBoxLayout(self)
        out.setContentsMargins(10, 8, 4, 8)
        out.addLayout(head)
        out.addWidget(self.area, 1)
        self.setMinimumWidth(270)

    def set_items(self, items):
        order = [i.id for i in items]
        for id_ in set(self.rows) - set(order):
            r = self.rows.pop(id_)
            self.box.removeWidget(r)
            r.hide()
            r.deleteLater()
        for n, it in enumerate(items):
            if it.id in self.rows:
                self.rows[it.id].refresh(it)
            else:
                self.rows[it.id] = Row(it, self)
            if self.box.indexOf(self.rows[it.id]) != n:
                self.box.removeWidget(self.rows[it.id])
                self.box.insertWidget(n, self.rows[it.id])
        self.order = order
        self.title.setText(f"{tr('Texts')} ({len(items)})")
        self._filter()

    def refresh(self, item):
        if item.id in self.rows:
            self.rows[item.id].refresh(item)

    def select(self, id_, focus=False):
        for k, r in self.rows.items():
            r.mark(k == id_)
        r = self.rows.get(id_)
        if r:
            if focus:
                r.editor.setFocus()
            QTimer.singleShot(0, lambda: id_ in self.rows and self.area.ensureWidgetVisible(self.rows[id_], 0, 30))

    def step(self, id_, d):
        shown = [i for i in self.order if not self.rows[i].isHidden()]
        n = shown.index(id_) + d if id_ in shown else 0
        if 0 <= n < len(shown):
            self.rows[shown[n]].editor.setFocus()

    def _filter(self):
        q = self.search.text().strip().lower()
        for r in self.rows.values():
            r.setVisible(not q or q in (r.item.original + "\n" + (r.item.new_text or "")).lower())
