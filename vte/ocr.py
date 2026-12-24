"""Text recognition. A small offline model that reads text; it generates nothing."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import List

import cv2
import numpy as np


@dataclass
class Word:
    text: str
    conf: float
    cx: float
    cy: float
    w: float
    h: float
    angle: float


class Reader:
    MAX_SIDE = 1600

    def __init__(self):
        from rapidocr import RapidOCR
        logging.getLogger("RapidOCR").setLevel(logging.ERROR)
        # Leave a core free so the window stays responsive.
        threads = max(1, (os.cpu_count() or 2) - 1)
        self.engine = RapidOCR(params={
            "Global.log_level": "error",
            # This step turns lines it believes to be upside down. It is sometimes wrong, which
            # ruins a perfectly clear line, and upside-down text is very rare in videos.
            "Global.use_cls": False,
            "EngineConfig.onnxruntime.intra_op_num_threads": threads,
        })

    def read(self, bgr: np.ndarray, full_side: int = 0) -> List[Word]:
        """full_side: longest side of the whole picture, when only a part of it is given."""
        h, w = bgr.shape[:2]
        k = min(1.0, self.MAX_SIDE / max(h, w, full_side))
        img = cv2.resize(bgr, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else bgr
        r = self.engine(img)
        if r.boxes is None or r.txts is None:
            return []
        words = [_word(t, float(c), np.asarray(b, np.float32) / k)
                 for b, t, c in zip(r.boxes, r.txts, r.scores) if t.strip()]
        return _join_rows(words)


def _word(text, conf, quad) -> Word:
    cx, cy = quad.mean(axis=0)
    top, side = quad[1] - quad[0], quad[3] - quad[0]
    w = (np.linalg.norm(top) + np.linalg.norm(quad[2] - quad[3])) / 2
    h = (np.linalg.norm(side) + np.linalg.norm(quad[2] - quad[1])) / 2
    angle = float(np.degrees(np.arctan2(top[1], top[0])))
    if abs(angle) < 1 or abs(top[1]) < 0.25 * h:     # short words often look slightly tilted
        angle = 0.0
    return Word(text.strip(), conf, float(cx), float(cy), float(w), float(h), angle)


def _join_rows(words: List[Word]) -> List[Word]:
    """The detector sometimes splits a line at a wide space. Put it back together."""
    words = sorted(words, key=lambda b: b.cx)
    out: List[Word] = []
    for b in words:
        for a in out:
            gap = (b.cx - b.w / 2) - (a.cx + a.w / 2)
            h = min(a.h, b.h)
            if (a.angle == b.angle == 0 and abs(a.cy - b.cy) < 0.3 * h
                    and max(a.h, b.h) < 1.35 * h and -0.4 * h < gap < 0.6 * h):
                x0, x1 = a.cx - a.w / 2, b.cx + b.w / 2
                y0 = min(a.cy - a.h / 2, b.cy - b.h / 2)
                y1 = max(a.cy + a.h / 2, b.cy + b.h / 2)
                a.conf = min(a.conf, b.conf)
                a.text += " " + b.text
                a.cx, a.w, a.cy, a.h = (x0 + x1) / 2, x1 - x0, (y0 + y1) / 2, y1 - y0
                break
        else:
            out.append(b)
    return sorted(out, key=lambda b: (b.cy, b.cx))
