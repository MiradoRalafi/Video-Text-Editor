"""Remove the original text from a frame."""
from __future__ import annotations

from functools import lru_cache
from typing import Dict, Iterable

import cv2
import numpy as np

from . import analyse as an
from .model import ERASE_AUTO, ERASE_BLUR, Line, TextItem

MARGIN = 8
decode_mask = lru_cache(maxsize=2048)(an.decode_mask)


class Eraser:
    """Remembers the last repair of each line, so a still picture is repaired once and does not flicker."""

    def __init__(self):
        self.cache: Dict[tuple, tuple] = {}

    def apply(self, frame: np.ndarray, item: TextItem, t: float, shown: Iterable[TextItem] = (),
              gone: frozenset = frozenset()) -> None:
        if item.erase not in (ERASE_AUTO, ERASE_BLUR) or not item.lines:
            return
        cx, cy, scale = item.place(t)
        for i, ln in enumerate(item.lines):
            if ln.mask_box is None:
                continue
            mask = decode_mask(ln.mask)
            x, y, w, h = ln.mask_box
            if abs(scale - 1) > 0.01:
                w, h = max(4, round(w * scale)), max(4, round(h * scale))
                x, y = x * scale, y * scale
                mask = cv2.resize(mask, (int(w), int(h)), interpolation=cv2.INTER_LINEAR)
                mask = np.where(mask > 40, 255, 0).astype(np.uint8)
            if len(item.path) > 1:      # position between two readings is approximate
                mask = an.grow(mask, max(2, round(0.08 * ln.h * scale)))
            X, Y = int(round(cx + x)), int(round(cy + y))
            guard = _guard(X, Y, mask.shape, item, i, shown, t, gone)
            self._patch(frame, X, Y, mask, ln, scale, item.erase, (item.id, i), guard)

    def behind(self, frame: np.ndarray, item: TextItem, rect, angle: float) -> None:
        """Hide whatever is under an added text."""
        if item.erase not in (ERASE_AUTO, ERASE_BLUR):
            return
        cx, cy, w, h = rect
        ln = Line("", 0.0, 0.0, w, h / 1.3, angle, flat=True)
        x, y, rw, rh = an.region_for(cx, cy, w, h, angle, 2)
        self._patch(frame, x, y, an.polygon((rh, rw), cx - x, cy - y, w, h, angle), ln, 1.0, item.erase, (item.id, 0))

    def _patch(self, frame, X, Y, mask, ln, scale, mode, key, guard=None):
        H, W = frame.shape[:2]
        m = MARGIN      # some context around the mask helps the repair
        x0, y0 = max(0, X - m), max(0, Y - m)
        x1, y1 = min(W, X + mask.shape[1] + m), min(H, Y + mask.shape[0] + m)
        if x1 - x0 < 3 or y1 - y0 < 3:
            return
        local = np.zeros((y1 - y0, x1 - x0), np.uint8)
        sx, sy = max(0, -X), max(0, -Y)
        dx, dy = X + sx - x0, Y + sy - y0
        part = mask[sy:sy + local.shape[0] - dy, sx:sx + local.shape[1] - dx]
        if not part.size:
            return
        local[dy:dy + part.shape[0], dx:dx + part.shape[1]] = part
        crop = frame[y0:y1, x0:x1]
        # Protected pixels are neither erased nor used to fill the hole.
        kept = np.zeros(local.shape, bool)
        if guard is not None:
            gx, gy = X - MARGIN, Y - MARGIN
            kept = guard[y0 - gy:y1 - gy, x0 - gx:x1 - gx] > 0
            local[kept] = 0
        height = ln.h * scale

        if mode == ERASE_BLUR:
            k = max(3, int(height * 0.9)) | 1
            base = cv2.inpaint(crop, local, 3, cv2.INPAINT_TELEA) if not ln.flat else crop
            soft = cv2.GaussianBlur(cv2.GaussianBlur(base, (k, k), 0), (k, k), 0)
            whole = an.polygon(local.shape, X + mask.shape[1] / 2 - x0, Y + mask.shape[0] / 2 - y0,
                               ln.w * scale + 0.5 * height, height * 1.3, ln.angle)
            _blend(crop, soft, whole, max(2, height * 0.1))
            return

        known = (local == 0) & ~kept
        old = self.cache.get(key)
        if old is not None and old[0].shape == crop.shape and np.array_equal(old[1], local) \
                and np.array_equal(old[3], kept):
            d = cv2.absdiff(old[0], crop)[known]
            if d.size and d.mean() < 1.2 and np.percentile(d, 99) < 8:
                crop[:] = np.where((local == 0)[..., None], crop, old[2])
                return
        before = crop.copy()
        done = False
        if ln.flat:
            near = known & (an.grow(local, max(3, round(0.15 * height))) > 0)
            p = an.plane(crop, near)
            if p is not None and p[1] < an.FLAT_ERROR * 1.8:
                _blend(crop, p[0], local, 1.0)
                done = True
        if not done:
            hole = np.where(kept, 255, local).astype(np.uint8)
            crop[:] = cv2.inpaint(before, hole, 4, cv2.INPAINT_TELEA)
        if kept.any():
            crop[kept] = before[kept]
        self.cache[key] = (before, local, crop.copy(), kept)


def _guard(X, Y, shape, item, index, shown, t, gone):
    """What must survive around one line: other texts still in place, and marks beside them."""
    h, w = shape[0] + 2 * MARGIN, shape[1] + 2 * MARGIN
    x0, y0 = X - MARGIN, Y - MARGIN
    out = None
    for other in shown:
        if len(other.path) > 1 or other.added:
            continue
        cx, cy, _ = other.place(t)
        for n, ln in enumerate(other.lines):
            if ln.mask_box is None:
                continue
            x, y = int(round(cx + ln.mask_box[0])), int(round(cy + ln.mask_box[1]))
            ox, oy = x - x0, y - y0
            mw, mh = int(ln.mask_box[2]), int(ln.mask_box[3])
            if ox >= w or oy >= h or ox + mw <= 0 or oy + mh <= 0:
                continue
            own = other is item and n == index
            # A neighbour that was itself erased a moment ago has nothing left to protect.
            for code in ((ln.keep,) if own or other.id in gone else (ln.keep, ln.letters)):
                if not code:
                    continue
                if out is None:
                    out = np.zeros((h, w), np.uint8)
                m = decode_mask(code)
                a, b = max(0, oy), max(0, ox)
                part = m[max(0, -oy):max(0, -oy) + h - a, max(0, -ox):max(0, -ox) + w - b]
                view = out[a:a + part.shape[0], b:b + part.shape[1]]
                np.maximum(view, part, out=view)
    return out


def _blend(crop, fill, mask, feather):
    k = int(feather * 2) | 1
    a = cv2.GaussianBlur(an.grow(mask, int(feather)), (k, k), 0) if k >= 3 else mask
    a = (a.astype(np.float32) / 255.0)[..., None]
    crop[:] = np.clip(crop * (1 - a) + fill * a + 0.5, 0, 255).astype(np.uint8)
