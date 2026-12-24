"""Background threads, so the window never freezes."""
from __future__ import annotations

import threading
import traceback

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

from ..draw import Compositor
from ..export import export
from ..scan import Cancelled, scan
from ..video import Video


class Preview(QThread):
    """Shows the requested moment. When requests come too fast, only the latest counts."""
    ready = Signal(float, QImage)
    failed = Signal(str)

    def __init__(self, path):
        super().__init__()
        self.path = path
        self.cond = threading.Condition()
        self.job = None
        self.stopping = False

    def show(self, t, items, original=False):
        with self.cond:
            self.job = (t, items, original)
            self.cond.notify()

    def stop(self):
        with self.cond:
            self.stopping = True
            self.cond.notify()
        self.wait()

    def run(self):
        video = None
        try:
            video = Video(self.path)
            comp = Compositor()
            cached_t, cached = None, None
            while True:
                with self.cond:
                    while self.job is None and not self.stopping:
                        self.cond.wait()
                    if self.stopping:
                        return
                    t, items, original = self.job
                    self.job = None
                if cached_t != t:
                    _, cached = video.frame_at(t)
                    cached_t = t
                img = cached.copy()
                if not original:
                    comp.apply(img, t, items)
                h, w = img.shape[:2]
                self.ready.emit(t, QImage(img.data, w, h, img.strides[0], QImage.Format.Format_BGR888).copy())
        except Exception as e:
            traceback.print_exc()
            self.failed.emit(str(e))
        finally:
            if video:
                video.close()


class Task(QThread):
    progress = Signal(float, list)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self):
        super().__init__()
        self.cancelled = False

    def cancel(self):
        self.cancelled = True

    def work(self):
        raise NotImplementedError

    def run(self):
        try:
            self.done.emit(self.work())
        except Cancelled:
            pass
        except Exception as e:
            traceback.print_exc()
            self.failed.emit(str(e))


class ScanTask(Task):
    def __init__(self, path):
        super().__init__()
        self.path = path

    def work(self):
        from ..ocr import Reader
        v = Video(self.path)
        try:
            return scan(v, Reader(), self._report, lambda: self.cancelled)
        finally:
            v.close()

    _sent = (-1.0, None)

    def _report(self, p, found):
        if p - self._sent[0] >= 0.005 or found != self._sent[1]:
            self._sent = (p, found)
            self.progress.emit(p, found)


class ExportTask(Task):
    def __init__(self, src, dst, items):
        super().__init__()
        self.args = src, dst, items

    _sent = -1.0

    def work(self):
        export(*self.args, progress=self._report, cancelled=lambda: self.cancelled)
        return self.args[1]

    def _report(self, p):
        if p - self._sent >= 0.004:
            self._sent = p
            self.progress.emit(p, [])
