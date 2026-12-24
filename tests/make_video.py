"""Build small test videos for which the right answer is known."""
import av
import cv2
import numpy as np
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen

FPS = 25


def write(path, frames, audio=True, acodec="aac", fps=FPS):
    with av.open(str(path), "w") as out:
        v = None
        a = out.add_stream(acodec, rate=48000) if audio else None
        n = 0
        for img in frames:
            if v is None:
                v = out.add_stream("libx264", rate=fps)
                v.codec_context.height, v.codec_context.width = img.shape[:2]
                v.codec_context.pix_fmt = "yuv420p"
                v.codec_context.options = {"crf": "20", "preset": "veryfast"}
            out.mux(v.encode(av.VideoFrame.from_ndarray(img, format="bgr24")))
            n += 1
        out.mux(v.encode(None))
        if a:
            t = np.arange(int(48000 * n / fps)) / 48000
            pcm = (np.sin(2 * np.pi * 440 * t) * 8000).astype(np.int16)
            for i in range(0, len(pcm), 1024):
                f = av.AudioFrame.from_ndarray(np.repeat(pcm[None, i:i + 1024], 2, 0).copy(order="C")
                                               .T.reshape(1, -1), format="s16", layout="stereo")
                f.sample_rate, f.pts = 48000, i
                out.mux(a.encode(f))
            out.mux(a.encode(None))


def text(img, s, x, y, size, color="#ffffff", outline=None, bold=False, family="Arial", opacity=1.0):
    h, w = img.shape[:2]
    q = QImage(img.data, w, h, img.strides[0], QImage.Format.Format_BGR888)
    p = QPainter(q)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setOpacity(opacity)
    f = QFont(family)
    f.setPixelSize(size)
    f.setBold(bold)
    path = QPainterPath()
    path.addText(x, y, f, s)
    if outline:
        p.strokePath(path, QPen(QColor(outline), 6))
    p.fillPath(path, QColor(color))
    p.end()


def slide(w=1280, h=720, top=(120, 60, 20), bottom=(60, 30, 90)):
    k = np.linspace(0, 1, h)[:, None, None]
    return np.broadcast_to(np.array(top) * (1 - k) + np.array(bottom) * k, (h, w, 3)).astype(np.uint8).copy()


def scenery(w=1280, h=720, seed=3):
    """Something with the softness of a filmed scene."""
    r = np.random.default_rng(seed)
    out = np.zeros((h, w, 3), np.float32)
    for n, amp in ((4, 110), (12, 60), (40, 25)):
        out += cv2.resize(r.random((n, n * 2, 3), np.float32), (w, h), interpolation=cv2.INTER_CUBIC) * amp
    return np.clip(out, 0, 255).astype(np.uint8)
