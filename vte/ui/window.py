"""Main window."""
from __future__ import annotations

import copy
import hashlib
import os
import time

from PySide6.QtCore import QPointF, QSettings, QSize, QStandardPaths, Qt, QThread, QTimer, QUrl
from PySide6.QtGui import (QAction, QActionGroup, QColor, QDesktopServices, QIcon, QKeySequence, QPainter, QPixmap,
                           QPolygonF, QShortcut)
from PySide6.QtWidgets import (QFileDialog, QFrame, QHBoxLayout, QLabel, QMainWindow, QMenu,
                               QMessageBox, QProgressBar, QProgressDialog, QPushButton, QSizePolicy,
                               QSplitter, QStackedWidget, QToolBar, QToolButton, QVBoxLayout, QWidget)

from ..model import ERASE_NONE, Line, Project, Style, TextItem
from ..scan import merge_items
from ..video import Video
from .canvas import Canvas
from .lang import language, set_language, tr
from .rows import TextPanel
from .stylebar import StyleBar
from .timeline import Timeline, clock
from .workers import ExportTask, Preview, ScanTask

VIDEO_TYPES = "*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.wmv *.flv *.mpg *.mpeg *.ts *.mts *.m2ts *.3gp"

CSS = """
* { font-size: 13px; }
QToolBar { border: none; padding: 6px; spacing: 6px; background: #1b1d22; }
QToolBar QToolButton { padding: 7px 12px; border-radius: 6px; background: transparent; }
QToolBar QToolButton:hover { background: #333844; }
QToolBar QToolButton:disabled { color: #6b7079; }
QToolBar QToolButton#add { background: #3a3f4a; }
QToolBar QToolButton#export { background: #2f7de1; color: white; font-weight: bold; }
QToolBar QToolButton#export:hover { background: #4a92f0; }
QToolBar QToolButton#export:disabled { background: #33415a; color: #8b909a; }
QLabel#title { font-size: 15px; font-weight: bold; }
QLabel#time { color: #8fb8f0; font-weight: bold; }
QLabel#hint { color: #a9aeb8; }
QLabel#big { font-size: 26px; font-weight: bold; }
QFrame#row { background: #2c3038; border: 1px solid #2c3038; border-left: 4px solid #4a4f5a; border-radius: 6px; }
QFrame#row QLabel, QFrame#row QToolButton { background: transparent; }
QFrame#row[state="edited"] { border-left-color: #3f83d9; }
QFrame#row[state="removed"] { border-left-color: #c65454; }
QFrame#row[current="true"] { background: #343a46; border-color: #4c9dff; }
QFrame#drop { border: 2px dashed #555b68; border-radius: 14px; background: #282b32; }
QFrame#drop:hover { border-color: #4c9dff; }
QFrame#drop QLabel { background: transparent; }
QPlainTextEdit, QLineEdit#search {
  background: #1b1d22; border: 1px solid #454b57; border-radius: 4px; padding: 3px; selection-background-color: #2f7de1; }
QPlainTextEdit:focus, QLineEdit#search:focus { border-color: #4c9dff; }
QPushButton { background: #3a3f4a; border: none; border-radius: 5px; padding: 6px 12px; }
QPushButton:hover { background: #474d5a; }
QToolButton { border-radius: 4px; padding: 4px 7px; }
QToolButton:hover { background: #474d5a; }
QToolButton:checked { background: #2f7de1; }
QScrollArea { border: none; }
QProgressBar { border: none; border-radius: 4px; background: #1b1d22; height: 8px; }
QProgressBar::chunk { background: #2f7de1; border-radius: 4px; }
QMenu { background: #2c3038; border: 1px solid #454b57; }
QMenu::item { padding: 6px 22px; }
QMenu::item:selected { background: #2f7de1; }
QToolTip { background: #1b1d22; color: #e6e8ec; border: 1px solid #454b57; }
"""


class DropZone(QFrame):
    def __init__(self, choose):
        super().__init__()
        self.choose = choose
        self.setObjectName("drop")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(620, 320)
        box = QVBoxLayout(self)
        box.addStretch()
        for text, name in (("Drop a video here", "big"), ("or click to choose a file", "hint"), ("", "hint"),
                           ("Texts are found automatically. Your original file is never changed.", "hint")):
            lab = QLabel(tr(text), alignment=Qt.AlignmentFlag.AlignCenter)
            lab.setObjectName(name)
            box.addWidget(lab)
        box.addStretch()

    def mouseReleaseEvent(self, _):
        self.choose()


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = QSettings("VideoTextEditor", "VideoTextEditor")
        self.project = None
        self.project_path = None
        self.info = None
        self.preview = self.scan_task = self.export_task = None
        self.undo_stack, self.redo_stack = [], []
        self.last_key, self.last_time = None, 0.0
        self.current = None
        self.t = 0.0
        self.playing = False
        self.play_from = (0.0, 0.0)
        self.player = None
        self.setAcceptDrops(True)
        self.resize(1360, 820)
        self.setStyleSheet(CSS)
        self._build()
        self.play_timer = QTimer(self, timeout=self._tick)
        self.play_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.save_timer = QTimer(self, singleShot=True, interval=1500, timeout=self._autosave)

    # --- building

    def _build(self):
        bar = QToolBar(movable=False)
        bar.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.addToolBar(bar)

        def act(text, slot, key=None, name=None):
            a = QAction(tr(text), self)
            a.triggered.connect(lambda: slot())
            if key:
                a.setShortcuts(QKeySequence.keyBindings(key))
                a.setToolTip(f"{tr(text)} ({a.shortcut().toString()})")
            bar.addAction(a)
            if name:
                bar.widgetForAction(a).setObjectName(name)
            return a
        K = QKeySequence.StandardKey
        act("Open", self.choose, K.Open)
        self.a_save = act("Save", self.save, K.Save)
        bar.addSeparator()
        self.a_undo = act("Undo", self.undo, K.Undo)
        self.a_redo = act("Redo", self.redo, K.Redo)
        gap = QWidget()
        gap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        gap.setStyleSheet("background: transparent")
        bar.addWidget(gap)
        self.a_add = act("Add text", self.add_text, None, "add")
        self.a_export = act("Export video", self.export, None, "export")
        menu = QMenu(self)
        self.a_rescan = menu.addAction(tr("Search the video again"))
        self.a_rescan.triggered.connect(lambda: self.start_scan())
        langs = menu.addMenu(tr("Language"))
        group = QActionGroup(self)
        for code, name in (("en", "English"), ("fr", "Français")):
            a = langs.addAction(name)
            a.setCheckable(True)
            a.setChecked(language() == code)
            group.addAction(a)
            a.triggered.connect(lambda _=False, c=code: self.change_language(c))
        more = QToolButton(text="☰", popupMode=QToolButton.ToolButtonPopupMode.InstantPopup)
        more.setMenu(menu)
        more.setStyleSheet("QToolButton::menu-indicator { image: none; }")
        bar.addWidget(more)
        self.bar = bar

        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        home = QWidget()
        QVBoxLayout(home).addWidget(DropZone(self.choose), alignment=Qt.AlignmentFlag.AlignCenter)
        self.stack.addWidget(home)

        self.panel = TextPanel()
        self.panel.selected.connect(lambda i: self.select(i, seek=True))
        self.panel.typed.connect(self.on_typed)
        self.panel.action.connect(self.on_action)
        self.progress_box = QWidget()
        pb = QVBoxLayout(self.progress_box)
        pb.setContentsMargins(10, 8, 10, 0)
        row = QHBoxLayout()
        self.progress_label = QLabel(tr("Looking for texts…"))
        stop = QPushButton(tr("Stop"))
        stop.clicked.connect(lambda: self.stop_scan(True))
        row.addWidget(self.progress_label, 1)
        row.addWidget(stop)
        self.progress = QProgressBar(maximum=1000, textVisible=False)
        self.found = QLabel(wordWrap=True)
        self.found.setObjectName("hint")
        self.found.setTextFormat(Qt.TextFormat.PlainText)
        pb.addLayout(row)
        pb.addWidget(self.progress)
        pb.addWidget(self.found)
        self.progress_box.hide()
        side = QWidget()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.addWidget(self.progress_box)
        sl.addWidget(self.panel, 1)

        self.canvas = Canvas()
        self.canvas.selected.connect(lambda i: self.select(i))
        self.canvas.edit.connect(lambda i: self.select(i, focus=True))
        self.canvas.begin.connect(self.on_drag)
        self.canvas.moved.connect(self.on_moved)
        self.canvas.resized.connect(self.on_resized)
        self.stylebar = StyleBar()
        self.stylebar.style_changed.connect(self.on_style)
        self.stylebar.item_changed.connect(self.on_item)
        self.style_holder = QStackedWidget()
        self.hint = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.hint.setObjectName("hint")
        self.style_holder.addWidget(self.hint)
        self.style_holder.addWidget(self.stylebar)
        self.style_holder.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

        self.b_play = QToolButton(toolTip=tr("Play or pause (Space)"))
        self.b_play.setFixedWidth(44)
        self.b_play.setIconSize(QSize(22, 22))
        self._play_icon()
        self.b_play.clicked.connect(self.toggle_play)
        self.clock = QLabel()
        self.b_compare = QPushButton(tr("Show original"), toolTip=tr("Hold to compare with the original video"))
        self.b_compare.pressed.connect(self.show_frame)
        self.b_compare.released.connect(self.show_frame)
        for b in (self.b_play, self.b_compare):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        tl = QHBoxLayout()
        tl.setContentsMargins(8, 0, 8, 0)
        tl.addWidget(self.b_play)
        tl.addWidget(self.clock)
        tl.addStretch()
        tl.addWidget(self.b_compare)
        self.timeline = Timeline()
        self.timeline.seek.connect(self.seek)
        self.timeline.selected.connect(lambda i: self.select(i, seek=True))
        self.timeline.begin.connect(lambda i: self.commit("span"))
        self.timeline.span.connect(self.on_span)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(6)
        rl.addWidget(self.canvas, 1)
        rl.addWidget(self.style_holder)
        rl.addLayout(tl)
        rl.addWidget(self.timeline)

        split = QSplitter()
        split.addWidget(side)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([360, 1000])
        self.stack.addWidget(split)

        for key, slot in ((Qt.Key.Key_Space, self.toggle_play), (Qt.Key.Key_Delete, self.delete_key),
                          (Qt.Key.Key_Left, lambda: self.nudge(-1)), (Qt.Key.Key_Right, lambda: self.nudge(1))):
            QShortcut(QKeySequence(key), self.canvas, slot, context=Qt.ShortcutContext.WidgetShortcut)
        self.refresh_actions()

    def change_language(self, code):
        set_language(code)
        self.settings.setValue("language", code)
        self.pause()
        self.removeToolBar(self.bar)
        self.bar.deleteLater()
        old, scanning = self.takeCentralWidget(), bool(self.scan_task)
        self._build()
        old.deleteLater()
        if self.project:
            self.stack.setCurrentIndex(1)
            self.progress_box.setVisible(scanning)
            self.timeline.duration, self.timeline.fps = self.info.duration, self.info.fps
            self.refresh()
            self.select(self.current)

    def refresh_actions(self):
        on = self.project is not None
        for a in (self.a_save, self.a_add):
            a.setEnabled(on)
        self.a_export.setEnabled(on and self.scan_task is None)
        self.a_rescan.setEnabled(on and self.scan_task is None)
        self.a_undo.setEnabled(bool(self.undo_stack))
        self.a_redo.setEnabled(bool(self.redo_stack))

    # --- opening

    def dragEnterEvent(self, e):
        if any(u.isLocalFile() for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        path = next(u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile())
        QTimer.singleShot(0, lambda: self.open(path))

    def choose(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Open"), self.settings.value("folder", ""),
            f"{tr('Videos and projects')} ({VIDEO_TYPES} *.vtp);;{tr('All files')} (*)")
        if path:
            self.open(path)

    def error(self, title, detail=""):
        box = QMessageBox(QMessageBox.Icon.Warning, "Video Text Editor", tr(title), parent=self)
        box.setInformativeText(detail)
        box.exec()

    def open(self, path):
        path = os.path.abspath(path)
        restored = False
        try:
            if path.lower().endswith(".vtp"):
                project, project_path = Project.load(path), path
                if not os.path.exists(project.video):
                    self.error("The video of this project was not found. Please choose it.", project.video)
                    video, _ = QFileDialog.getOpenFileName(self, tr("Open"), os.path.dirname(path),
                                                           f"{tr('Videos and projects')} ({VIDEO_TYPES})")
                    if not video:
                        return
                    project.video = video
            else:
                project, project_path = Project(path), None
            v = Video(project.video)
            info = v.info
            v.close()
        except Exception as e:
            self.error("This file could not be opened.", str(e))
            return
        if project_path is None and os.path.exists(self.recovery_path(project.video)):
            try:
                project = Project.load(self.recovery_path(project.video))
                project.video = path
                restored = True
            except Exception:
                pass        # an unreadable backup is no reason to refuse the video
        self.close_project()
        self.project, self.project_path, self.info = project, project_path, info
        self.settings.setValue("folder", os.path.dirname(path))
        self.setWindowTitle(f"{os.path.basename(project.video)} – Video Text Editor")
        self.stack.setCurrentIndex(1)
        self.timeline.duration, self.timeline.fps = max(info.duration, 0.1), info.fps
        self.timeline.zoom, self.timeline.left = 1.0, 0.0
        self.preview = Preview(project.video)
        self.preview.ready.connect(self.on_frame)
        self.preview.failed.connect(lambda m: self.error("This file could not be opened.", m))
        self.preview.start()
        self._load_audio()
        self.refresh()
        self.select(None)
        self.seek(0.0)
        if not project.scanned:
            self.start_scan()
        else:
            self.say_found(restored)

    def _load_audio(self):
        if not self.info.has_audio:
            return
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
            self.player = QMediaPlayer(self)
            self.audio_out = QAudioOutput(self.player)
            self.player.setAudioOutput(self.audio_out)
            self.player.setSource(QUrl.fromLocalFile(self.project.video))
        except Exception:
            self.player = None      # no sound in the preview; the export is not affected

    def close_project(self):
        self.pause()
        self.stop_scan(False)
        if self.save_timer.isActive():
            self.save_timer.stop()
            self._autosave()
        if self.preview:
            self.preview.ready.disconnect()
            self.preview.stop()
            self.preview = None
        if self.player:
            self.player.deleteLater()
            self.player = None
        self.project = None
        self.undo_stack, self.redo_stack, self.last_key = [], [], None
        self.current = None

    # --- scanning

    def start_scan(self):
        self.stop_scan(False)
        self.scan_task = ScanTask(self.project.video)
        self.scan_task.progress.connect(self.on_scan_progress)
        self.scan_task.done.connect(self.on_scanned)
        self.scan_task.failed.connect(self.on_scan_failed)
        self.scan_started = time.monotonic()
        self.found.clear()
        self.progress.setValue(0)
        self.progress_label.setText(tr("Looking for texts…"))
        self.progress_box.show()
        self.hint.setText("")
        self.scan_task.start(QThread.Priority.LowPriority)
        self.refresh_actions()

    def stop_scan(self, by_user):
        if self.scan_task:
            task, self.scan_task = self.scan_task, None
            for s in (task.done, task.progress, task.failed):
                s.disconnect()
            task.cancel()
            task.wait()
        self.progress_box.hide()
        if by_user and self.project:
            self.refresh_actions()

    def on_scan_progress(self, p, found):
        self.progress.setValue(int(p * 1000))
        gone = time.monotonic() - self.scan_started
        left = f"  ({clock(gone / p - gone)})" if p > 0.02 and gone > 3 else ""
        self.progress_label.setText(f"{tr('Looking for texts…')} {p:.0%}{left}")
        if found:
            self.found.setText("\n".join(found[:4]))

    def on_scanned(self, items):
        self.scan_task.wait()
        self.scan_task = None
        self.progress_box.hide()
        self.commit(None)
        old = [i for i in self.project.items if not i.added and i.edited]
        for it in items:        # searching again must not lose translations
            for o in old:
                if o.original == it.original and abs(o.start - it.start) < 0.5:
                    it.new_text, it.style, it.offset, it.erase = o.new_text, o.style, o.offset, o.erase
        self.project.items = items + [i for i in self.project.items if i.added]
        self.project.scanned = True
        self.changed()
        self.refresh()
        self.say_found()

    def on_scan_failed(self, message):
        self.scan_task.wait()
        self.scan_task = None
        self.progress_box.hide()
        self.refresh_actions()
        self.error("The search for texts failed.", message)

    def say_found(self, restored=False):
        n = sum(not i.added for i in self.project.items)
        text = tr("{n} texts found. Click one to change it.").format(n=n) if n else \
            tr("No text was found in this video. You can still add your own.")
        self.hint.setText((tr("Your previous work on this video was restored.") + "\n" if restored else "") + text)

    # --- editing

    def item(self, id_):
        return next((i for i in self.project.items if i.id == id_), None) if self.project else None

    def commit(self, key):
        """Remember the state before a change. Quick repeats of the same change count as one."""
        now = time.monotonic()
        if key is None or key != self.last_key or now - self.last_time > 1.5:
            self.undo_stack.append(self.project.snapshot())
            del self.undo_stack[:-200]
        self.redo_stack.clear()
        self.last_key, self.last_time = key, now

    def changed(self, item=None):
        self.save_timer.start()
        self.refresh_actions()
        if item is not None:
            self.panel.refresh(item)
            self.timeline.set_items(self.project.items)
            self.canvas.update()
            self.show_frame()

    def refresh(self):
        self.project.items.sort(key=lambda i: (round(i.start, 1), i.place(i.start)[1]))
        self.panel.set_items(self.project.items)
        self.timeline.set_items(self.project.items)
        self.canvas.items = self.project.items
        self.refresh_actions()
        self.show_frame()

    def _swap(self, a, b):
        if a:
            b.append(self.project.snapshot())
            self.project.items = a.pop()
            self.last_key = None
            self.save_timer.start()
            self.refresh()
            self.select(self.current if self.item(self.current) else None)

    def undo(self):
        self._swap(self.undo_stack, self.redo_stack)

    def redo(self):
        self._swap(self.redo_stack, self.undo_stack)

    def select(self, id_, seek=False, focus=False):
        it = self.item(id_)
        self.current = id_ if it else None
        self.canvas.current = self.timeline.current = self.current
        self.panel.select(self.current, focus)
        self.style_holder.setCurrentIndex(1 if it else 0)
        if it:
            self.stylebar.load(it, self.info.duration)
            if seek and not it.active(self.t):
                # A little after the start, once a fade-in is over.
                self.seek(min(it.start + 0.4, (it.start + min(it.end, self.info.duration)) / 2))
        self.timeline.update()
        self.canvas.update()

    def on_typed(self, id_, text):
        it = self.item(id_)
        self.commit("type" + id_)
        # An emptied box means "no change"; removing is a separate, explicit button.
        it.new_text = text if text.strip() or it.added else None
        if self.current != id_:
            self.select(id_, seek=True)
        self.changed(it)

    def on_action(self, name, id_):
        it = self.item(id_)
        items = self.project.items
        if name == "merge":
            later = [i for i in items[items.index(it) + 1:] if not i.added]
            mate = next((i for i in later if len(i.path) == len(it.path) == 1 and i.angle == it.angle == 0
                         and min(i.end, it.end) > max(i.start, it.start)), None)
            if mate is None:
                return
            self.commit(None)
            a, b = sorted((it, mate), key=lambda i: i.path[0][2])
            new = merge_items([a, b])
            new.style = copy.deepcopy(a.style)
            if a.ink:
                dx = a.path[0][1] - new.path[0][1]
                new.ink = [a.ink[0] + dx, a.ink[1] + dx]
            new.baseline = a.baseline + a.path[0][2] - new.path[0][2]
            n = len(new.lines)
            new.style.spacing = round((new.lines[-1].dy - new.lines[0].dy) / (n - 1) / a.style.size, 3)
            new.style.align = new._align
            if it.edited or mate.edited:
                new.new_text = f"{a.text}\n{b.text}"
            items[:] = [i for i in items if i not in (it, mate)] + [new]
            self.refresh()
            self.select(new.id)
            self.changed(new)
            return
        self.commit(None)
        if name == "remove":
            if it.added:
                items.remove(it)
                self.refresh()
                self.select(None)
                self.changed()
                return
            it.new_text = ""
        elif name == "restore":
            it.new_text, it.offset = None, [0.0, 0.0]
        elif name == "split":
            texts = (it.new_text or "").split("\n")
            for n, ln in enumerate(it.lines):
                _, cx, cy, _ = it.path[0]
                style = copy.deepcopy(it.style)
                keep = texts[n] if it.new_text and n < len(texts) and texts[n].strip() else None
                items.append(TextItem(
                    it.start, it.end, [[it.path[0][0], cx + ln.dx, cy + ln.dy, 1.0]], ln.w, ln.h, ln.text, keep, style,
                    it.erase, it.angle, it.baseline + n * it.style.spacing * it.style.size - ln.dy, list(it.offset),
                    None, [Line(ln.text, 0.0, 0.0, ln.w, ln.h, ln.angle, ln.mask,
                          [ln.mask_box[0] - ln.dx, ln.mask_box[1] - ln.dy, *ln.mask_box[2:]], ln.flat)],
                    confidence=it.confidence))
            items.remove(it)
            self.refresh()
            self.select(None)
            self.changed()
            return
        elif name == "style_all":
            for o in items:
                if o.edited and o is not it:
                    size, spacing = o.style.size, o.style.spacing
                    o.style = copy.deepcopy(it.style)
                    if not it.added and not o.added and abs(size - it.style.size) > 0.15 * it.style.size:
                        o.style.size, o.style.spacing = size, spacing   # titles stay titles
        self.select(id_)
        self.changed(it)

    def touch(self, it):
        """Moving or restyling an untouched text means redrawing it as it is."""
        if it.new_text is None and not it.added:
            it.new_text = it.original

    def on_drag(self, id_):
        self.commit(None)
        self.touch(self.item(id_))

    def on_moved(self, id_, x, y):
        it = self.item(id_)
        it.offset = [x, y]
        self.changed(it)

    def on_resized(self, id_, size):
        it = self.item(id_)
        it.style.size = round(size, 1)
        self.stylebar.load(it, self.info.duration)
        self.changed(it)

    def on_style(self, key, value):
        it = self.item(self.current)
        if it is None or getattr(it.style, key) == value:
            return
        self.commit("style" + key + it.id)
        self.touch(it)
        setattr(it.style, key, value)
        self.changed(it)

    def on_item(self, key, value):
        it = self.item(self.current)
        if it is None:
            return
        frame = 1 / self.info.fps
        if key == "start":
            value = min(value, min(it.end, self.info.duration) - frame)
        elif key == "end":
            value = max(value, it.start + frame)
            if value >= self.info.duration - frame:
                value = self.info.duration + 1.0        # up to the very last frame
        if getattr(it, key) == value:
            return
        self.commit(key + it.id)
        if key == "erase":
            self.touch(it)
        setattr(it, key, value)
        self.stylebar.load(it, self.info.duration)
        self.changed(it)

    def on_span(self, id_, a, b):
        it = self.item(id_)
        it.start = a
        it.end = b + (1.0 if b >= self.info.duration - 0.5 / self.info.fps else 0.0)
        if self.current == id_:
            self.stylebar.load(it, self.info.duration)
        self.changed(it)

    def add_text(self):
        self.pause()
        self.commit(None)
        w, h = self.info.width, self.info.height
        last = next((i for i in reversed(self.project.items) if i.added), None)
        style = copy.deepcopy(last.style) if last else Style(
            size=round(h * 0.07), outline=round(h * 0.004, 1), align="center")
        start = min(self.t, max(0.0, self.info.duration - 0.5))
        end = start + 3.0
        if end >= self.info.duration:
            end = self.info.duration + 1.0
        it = TextItem(start, end, [[start, w / 2, h / 2, 1.0]], w * 0.3, style.size * 1.2, "", tr("New text"), style,
                      ERASE_NONE, baseline=style.size * 0.35, added=True)
        self.project.items.append(it)
        self.refresh()
        self.select(it.id, focus=True)
        self.panel.rows[it.id].editor.selectAll()
        self.changed(it)

    def delete_key(self):
        if self.current:
            self.on_action("remove", self.current)

    def nudge(self, d):
        self.pause()
        self.seek(self.t + d / self.info.fps)

    # --- playback

    def show_frame(self):
        if not self.preview:
            return
        original = self.b_compare.isDown()
        self.canvas.clean = original or self.playing
        self.preview.show(self.t, self.project.snapshot(), original)

    def seek(self, t):
        self.t = min(max(t, 0.0), max(0.0, self.info.duration - 0.5 / self.info.fps))
        # Aim inside a frame rather than at its edge, where rounding could pick its neighbour.
        self.t = (int(self.t * self.info.fps + 1e-3) + 0.5) / self.info.fps
        if self.playing:
            self._start_clock()
        self._time_changed()

    def _time_changed(self):
        self.canvas.t = self.t
        self.timeline.set_time(self.t)
        self.clock.setText(f"{clock(self.t, True)} / {clock(self.info.duration, True)}")
        self.show_frame()

    def on_frame(self, t, image):
        self.canvas.set_image(image)

    def _start_clock(self):
        if self.player:
            self.player.setPosition(int(self.t * 1000))
            self.player.play()      # can take a moment, so the clock starts afterwards
        self.last_tick = time.perf_counter()
        self.play_from = (self.last_tick, self.t)

    def _play_icon(self):
        px = QPixmap(44, 44)
        px.fill(Qt.GlobalColor.transparent)
        p = QPainter(px)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#e6e8ec"))
        if self.playing:
            p.drawRect(9, 6, 9, 32)
            p.drawRect(26, 6, 9, 32)
        else:
            p.drawPolygon(QPolygonF([QPointF(10, 4), QPointF(38, 22), QPointF(10, 40)]))
        p.end()
        self.b_play.setIcon(QIcon(px))

    def toggle_play(self):
        if not self.project:
            return
        if self.playing:
            self.pause()
            return
        if self.t >= self.info.duration - 1.5 / self.info.fps:
            self.t = 0.0
        self.playing = True
        self._play_icon()
        self._start_clock()
        self.play_timer.start(max(5, int(1000 / self.info.fps / 1.5)))

    def pause(self):
        if self.playing:
            self.playing = False
            self.play_timer.stop()
            self._play_icon()
            if self.player:
                self.player.pause()
            self.show_frame()

    def _tick(self):
        now = time.perf_counter()
        if now - self.last_tick > 0.3:      # the computer was busy: resume where we were, do not skip
            self.play_from = (now, self.t)
        self.last_tick = now
        t = now - self.play_from[0] + self.play_from[1]
        if self.player and self.player.isPlaying():
            heard = self.player.position() / 1000
            if 0.12 < abs(heard - t) < 2.0 and heard > self.play_from[1] + 0.05:
                self.play_from = (time.perf_counter(), heard)       # follow the sound
                t = heard
        if t >= self.info.duration:
            self.t = max(0.0, self.info.duration - 0.5 / self.info.fps)
            self.pause()
        else:
            self.t = t
        self._time_changed()

    # --- saving and exporting

    def recovery_path(self, video):
        folder = os.path.join(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation), "work")
        st = os.stat(video)
        key = f"{os.path.abspath(video)}|{st.st_size}|{int(st.st_mtime)}"
        return os.path.join(folder, hashlib.sha1(key.encode()).hexdigest() + ".vtp")

    def _autosave(self):
        if not self.project:
            return
        try:
            path = self.project_path or self.recovery_path(self.project.video)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            self.project.save(path)
        except OSError as e:
            self.hint.setText(f"{tr('The project could not be saved.')} {e}")

    def save(self):
        if not self.project_path:
            start = os.path.splitext(self.project.video)[0] + ".vtp"
            path, _ = QFileDialog.getSaveFileName(self, tr("Save"), start, f"{tr('Project')} (*.vtp)")
            if not path:
                return
            self.project_path = path if path.lower().endswith(".vtp") else path + ".vtp"
        try:
            self.project.save(self.project_path)
            self.statusBar().showMessage(tr("Saved."), 3000)
        except OSError as e:
            self.error("The project could not be saved.", str(e))

    def export(self):
        self.pause()
        if not any(i.edited for i in self.project.items):
            if QMessageBox.question(self, "Video Text Editor", tr("Nothing has been changed yet. Export anyway?")) \
                    != QMessageBox.StandardButton.Yes:
                return
        if self.info.hdr:
            QMessageBox.information(self, "Video Text Editor", tr(
                "This is an HDR video. The export will be in standard 8-bit colour and may look different."))
        base = os.path.splitext(self.project.video)[0]
        path, _ = QFileDialog.getSaveFileName(self, tr("Export video"), f"{base} ({tr('edited')}).mp4", "MP4 (*.mp4)")
        if not path:
            return
        if not path.lower().endswith(".mp4"):
            path += ".mp4"
        if os.path.exists(path) and os.path.samefile(path, self.project.video):
            self.error("Choose another name: the original video is never replaced.")
            return
        self.start_export(path)

    def start_export(self, path):
        dlg = QProgressDialog(tr("Exporting…"), tr("Cancel"), 0, 1000, self)
        dlg.setWindowTitle("Video Text Editor")
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        dlg.setMinimumWidth(380)
        task = self.export_task = ExportTask(self.project.video, path, self.project.snapshot())
        begun = time.monotonic()

        def progress(p, _):
            dlg.setValue(int(p * 1000))
            gone = time.monotonic() - begun
            left = f"  ({clock(gone / p - gone)})" if p > 0.02 and gone > 3 else ""
            dlg.setLabelText(f"{tr('Exporting…')} {p:.0%}{left}")

        def finish():
            task.wait()
            self.export_task = None
            dlg.canceled.disconnect()
            dlg.close()
            dlg.deleteLater()

        def done(result):
            finish()
            self.on_exported(result)

        def failed(message):
            finish()
            self.error("The export failed.", message)

        def cancel():
            task.cancel()
            finish()
        task.progress.connect(progress, Qt.ConnectionType.QueuedConnection)
        task.done.connect(done, Qt.ConnectionType.QueuedConnection)
        task.failed.connect(failed, Qt.ConnectionType.QueuedConnection)
        dlg.canceled.connect(cancel)
        dlg.show()
        task.start()

    def on_exported(self, path):
        box = QMessageBox(QMessageBox.Icon.Information, "Video Text Editor", tr("The new video is ready."), parent=self)
        box.setInformativeText(path)
        play = box.addButton(tr("Play the video"), QMessageBox.ButtonRole.AcceptRole)
        folder = box.addButton(tr("Open the folder"), QMessageBox.ButtonRole.ActionRole)
        box.addButton(tr("Close"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is play:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        elif box.clickedButton() is folder:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))

    def closeEvent(self, e):
        if self.export_task:
            if QMessageBox.question(self, "Video Text Editor", tr("An export is running. Stop it and quit?")) \
                    != QMessageBox.StandardButton.Yes:
                e.ignore()
                return
            if self.export_task:
                self.export_task.cancel()
                self.export_task.wait()
        self.close_project()
        e.accept()
