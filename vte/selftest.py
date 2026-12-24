"""Checks an installed copy from end to end: make a clip, find its text, replace it, export, read it back."""
import json
import os
import platform
import time
import traceback

import av
import numpy as np
from PySide6.QtGui import QColor, QFont, QImage, QPainter


def _clip(path):
    with av.open(path, "w") as out:
        v = out.add_stream("libx264", rate=25)
        v.codec_context.width, v.codec_context.height, v.codec_context.pix_fmt = 960, 540, "yuv420p"
        for n in range(75):
            img = np.full((540, 960, 3), (110, 60, 30), np.uint8)
            if n >= 25:
                q = QImage(img.data, 960, 540, 2880, QImage.Format.Format_BGR888)
                p = QPainter(q)
                f = QFont("Arial")
                f.setPixelSize(56)
                p.setFont(f)
                p.setPen(QColor("white"))
                p.drawText(120, 200, "Good morning")
                p.end()
            out.mux(v.encode(av.VideoFrame.from_ndarray(img, format="bgr24")))
        out.mux(v.encode(None))


def run(app, folder) -> int:
    os.makedirs(folder, exist_ok=True)
    report = {"system": platform.platform(), "ok": False}
    try:
        from .ocr import Reader
        from .ui.lang import set_language
        from .ui.window import Window
        from .video import Video
        set_language("en")
        src, dst = os.path.join(folder, "clip.mp4"), os.path.join(folder, "result.mp4")
        _clip(src)

        def wait(cond, seconds):
            end = time.monotonic() + seconds
            while not cond():
                if time.monotonic() > end:
                    raise TimeoutError
                app.processEvents()
                time.sleep(0.01)
        problems, exported = [], []
        w = Window()
        w.error = lambda *a: problems.append(a)
        w.on_exported = exported.append
        w.show()
        w.open(src)
        begun = time.monotonic()
        wait(lambda: problems or w.project.scanned, 120)
        report["scan_seconds"] = round(time.monotonic() - begun, 1)
        report["found"] = [[i.original, round(i.start, 2)] for i in w.project.items]
        it = w.project.items[0]
        w.select(it.id, seek=True)
        w.on_typed(it.id, "Bonjour à tous")
        begun = time.monotonic()
        wait(lambda: time.monotonic() - begun > 1.5, 5)
        w.grab().save(os.path.join(folder, "window.png"))
        w.start_export(dst)
        wait(lambda: problems or exported, 120)
        v = Video(dst)
        report["read_back"] = [x.text for x in Reader().read(v.frame_at(2.0)[1])]
        v.close()
        w.close()
        report["problems"] = [str(p) for p in problems]
        report["ok"] = (not problems and report["found"] == [["Good morning", 1.0]]
                        and report["read_back"] == ["Bonjour à tous"])
    except Exception:
        report["error"] = traceback.format_exc()
    with open(os.path.join(folder, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    return 0 if report["ok"] else 1
