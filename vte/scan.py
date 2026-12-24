"""Find every text in a video, with the frame it appears on and the frame it leaves."""
from __future__ import annotations

import traceback
import unicodedata
from collections import defaultdict, deque
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from typing import Callable, List, Optional

import cv2
import numpy as np

from . import analyse as an
from .model import Line, Style, TextItem
from .ocr import Word

SAMPLE_EVERY = 0.4      # seconds between two readings
LOOK_BACK = 1.4         # seconds of frames kept to find exact start and end
GRAY_SIDE = 1280
MAX_CROPS = 7


class Cancelled(Exception):
    pass


def _key(s: str) -> str:
    """Text reduced to what a misreading would not change."""
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if c.isalnum())
    return s.translate(str.maketrans("0i|", "oll"))


def _same_text(a: str, b: str) -> bool:
    """True for two readings of one text. In a long text a stray letter is a misreading, a changed number is not."""
    ka, kb = _key(a), _key(b)
    if ka == kb:
        return True
    if min(len(ka), len(kb)) < 20 or [c for c in a if c.isdigit()] != [c for c in b if c.isdigit()]:
        return False
    return SequenceMatcher(None, ka, kb, autojunk=False).ratio() > 0.93


def _part_of(small: Word, big: Word) -> bool:
    """True when a reading is a piece of a longer one at the same place ("ligne" and "Hors ligne")."""
    ks, kb = _key(small.text), _key(big.text)
    if len(ks) < 4 or len(ks) >= len(kb) or ks not in kb or any(c.isdigit() for c in small.text + big.text):
        return False
    m = 0.6 * big.h
    return (abs(small.cy - big.cy) < 0.5 * big.h and small.cx - small.w / 2 > big.cx - big.w / 2 - m
            and small.cx + small.w / 2 < big.cx + big.w / 2 + m)


def _gradient(gray: np.ndarray):
    g = gray.astype(np.float32)
    return cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1)


def _likeness(ref, gray) -> float:
    """1 when the same shapes are visible, whatever their brightness; about 0 when not."""
    gx, gy = _gradient(gray)
    rx, ry = ref
    n = np.sqrt((rx * rx + ry * ry).sum() * (gx * gx + gy * gy).sum())
    # A nearly blank area holds only noise.
    if n < 1e-3 or np.sqrt((gx * gx + gy * gy).mean()) < 1.5:
        return 0.0
    return float((rx * gx + ry * gy).sum() / n)


def _overlap(a: Word, b: Word) -> bool:
    return abs(a.cx - b.cx) < (a.w + b.w) / 2 * 0.8 and abs(a.cy - b.cy) < (a.h + b.h) / 2 * 0.6


def _touches(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _widen(a, b, size, limit):
    """Extend a range to at least size, inside 0..limit."""
    a, b = max(0.0, a), min(float(limit), b)
    if b - a < size:
        a = min(max(0.0, (a + b - size) / 2), limit - size)
        b = a + size
    return a, b


@dataclass
class Track:
    word: Word                          # last sighting
    first: float
    last: float
    sightings: List[tuple] = field(default_factory=list)    # (t, Word)
    crops: List[tuple] = field(default_factory=list)        # (t, Word, pixels, region)
    ref: Optional[tuple] = None         # gradients at the last sighting
    ref_box: Optional[tuple] = None
    end: Optional[float] = None
    missed: int = 0
    whole: Optional[Word] = None        # longest clear reading so far

    def speed(self):
        if len(self.sightings) < 2:
            return 0.0, 0.0
        (t0, a), (t1, b) = self.sightings[-2:]
        d = max(t1 - t0, 1e-3)
        return (b.cx - a.cx) / d, (b.cy - a.cy) / d

    def expected(self, t):
        vx, vy = self.speed()
        t1 = self.sightings[-1][0]
        return self.word.cx + vx * (t - t1), self.word.cy + vy * (t - t1)


def _box(tr: Track):
    """Upright box around the text, including its longest reading."""
    boxes = []
    for w in (tr.word, tr.whole or tr.word):
        x, y, ww, hh = an.region_for(w.cx, w.cy, w.w, w.h, w.angle, 0)
        boxes.append((x, y, x + ww, y + hh))
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


class Scanner:
    def __init__(self, reader, width: int, height: int):
        self.reader = reader
        self.W, self.H = width, height
        self.k = min(1.0, GRAY_SIDE / max(width, height))
        self.active: List[Track] = []
        self.done: List[Track] = []
        self.buffer: deque = deque()    # (t, small gray frame)
        self.last_small = None
        self.last_sample = -1e9
        self.last_t = 0.0
        self.ocr_runs = 0
        self.tail = None                # last frame, for texts present until the end

    def feed(self, t: float, bgr: np.ndarray) -> bool:
        """Give the next frame. True when texts were read again."""
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        if self.k < 1:
            gray = cv2.resize(gray, None, fx=self.k, fy=self.k, interpolation=cv2.INTER_AREA)
        self.buffer.append((t, gray))
        while self.buffer and self.buffer[0][0] < t - LOOK_BACK:
            self.buffer.popleft()
        self.last_t = t
        if t - self.last_sample < SAMPLE_EVERY - 1e-3:
            self.tail = (t, bgr)
            return False
        self.tail = None
        return self._sample(t, bgr, gray)

    def _sample(self, t, bgr, gray) -> bool:
        previous, self.last_sample = self.last_sample, t
        small = cv2.resize(gray, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        if self.last_small is not None and self._same(small):
            for tr in self.active:
                tr.last = t
            return False
        area = self._changed_area(small, bgr.shape) if self.last_small is not None else None
        self.last_small = small
        self.ocr_runs += 1
        words = None
        if area is not None:
            words = self._read_part(bgr, area)
        if words is None:
            area, words = None, self.reader.read(bgr)
        words = [w for w in words if self._plausible(w)]
        aside = []
        if area is not None:        # texts away from the change are still there
            aside = [tr for tr in self.active if not _touches(_box(tr), area)]
            for tr in aside:
                tr.last = t
            self.active = [tr for tr in self.active if _touches(_box(tr), area)]
        self._match(t, previous, bgr, gray, words)
        self.active += aside
        return True

    def _changed_area(self, small, shape):
        """The part of the picture that needs reading again, or None for all of it."""
        d = self._blocks(small) >= 5
        ys, xs = np.nonzero(d)
        H, W = shape[:2]
        sy, sx = H / d.shape[0], W / d.shape[1]
        x0, y0, x1, y1 = xs.min() * sx, ys.min() * sy, (xs.max() + 1) * sx, (ys.max() + 1) * sy
        m = 0.03 * max(H, W)
        x0, y0, x1, y1 = x0 - m, y0 - m, x1 + m, y1 + m
        side = min(H, W, 740 * max(1.0, max(H, W) / self.reader.MAX_SIDE))
        for _ in range(6):
            grown = [x0, y0, x1, y1]
            for tr in self.active:      # never cut through a known text
                b = _box(tr)
                if _touches(b, (x0, y0, x1, y1)):
                    x0, y0 = min(x0, b[0] - 0.5 * tr.word.h), min(y0, b[1] - 0.5 * tr.word.h)
                    x1, y1 = max(x1, b[2] + 0.5 * tr.word.h), max(y1, b[3] + 0.5 * tr.word.h)
            # The reader enlarges small pictures, so a tiny part would gain nothing.
            x0, x1 = _widen(x0, x1, side, W)
            y0, y1 = _widen(y0, y1, side, H)
            if (x1 - x0) * (y1 - y0) > 0.55 * W * H:
                return None
            if [x0, y0, x1, y1] == grown:
                break
        else:
            return None
        return int(x0), int(y0), int(np.ceil(x1)), int(np.ceil(y1))

    def _read_part(self, bgr, area):
        x0, y0, x1, y1 = area
        H, W = bgr.shape[:2]
        words = self.reader.read(bgr[y0:y1, x0:x1].copy(), max(H, W))
        for w in words:
            w.cx, w.cy = w.cx + x0, w.cy + y0
            l, t, r, b = w.cx - w.w / 2, w.cy - w.h / 2, w.cx + w.w / 2, w.cy + w.h / 2
            if (l < x0 + 4 and x0 > 0) or (t < y0 + 4 and y0 > 0) or (r > x1 - 4 and x1 < W) or (b > y1 - 4 and y1 < H):
                return None     # a text is cut by the edge: read the whole picture
        return words

    def _blocks(self, small):
        d = cv2.absdiff(small, self.last_small)
        # Average over small blocks so that one new word counts but noise does not.
        return cv2.resize(d, (max(1, d.shape[1] // 8), max(1, d.shape[0] // 8)), interpolation=cv2.INTER_AREA)

    def _same(self, small) -> bool:
        return int(self._blocks(small).max()) < 5

    @staticmethod
    def _plausible(w: Word) -> bool:
        return w.conf >= 0.55 and w.h >= 7 and any(c.isalnum() for c in w.text)

    # --- following texts from one reading to the next

    def _match(self, t, previous, bgr, gray, words):
        pairs = []
        for i, tr in enumerate(self.active):
            ex, ey = tr.expected(t)
            for j, w in enumerate(words):
                s = self._score(tr, w, ex, ey)
                if s is not None:
                    pairs.append((s, i, j))
        used_t, used_w = set(), set()
        for s, i, j in sorted(pairs, reverse=True):
            if i in used_t or j in used_w:
                continue
            used_t.add(i)
            used_w.add(j)
            self._see(self.active[i], t, words[j], bgr, gray)
        fresh = [w for j, w in enumerate(words) if j not in used_w
                 and not any(tr.whole and _part_of(w, tr.whole) for i, tr in enumerate(self.active) if i in used_t)]

        keep, leaving = [], []
        for i, tr in enumerate(self.active):
            if i in used_t:
                keep.append(tr)
                continue
            covered = any(_overlap(w, tr.word) for w in words)
            if not covered and tr.missed < 8 and self._visible(tr, gray):
                tr.last = t     # the reader blinked, the text is still there
                tr.missed += 1
                keep.append(tr)
            else:
                leaving.append(tr)
        self.active = keep
        replaced = {}
        for w in fresh:
            tr = Track(w, t, t)
            self._see(tr, t, w, bgr, gray)
            rival = next((o for o in leaving if _overlap(w, o.word)), None)
            tr.first = self._find_start(tr, previous, t, rival)
            if rival is not None:
                replaced[id(rival)] = tr.first
            self.active.append(tr)
        for tr in leaving:
            self._finish(tr, replaced.get(id(tr)))

    def _score(self, tr: Track, w: Word, ex, ey):
        a = tr.word
        if tr.whole and (_part_of(w, tr.whole) or _part_of(tr.whole, w)):
            return 0.8
        h = max(a.h, w.h)
        if max(a.h, w.h) > 1.6 * min(a.h, w.h) or abs(a.angle - w.angle) > 12:
            return None
        ka, kw = _key(a.text), _key(w.text)
        same = SequenceMatcher(None, ka, kw, autojunk=False).ratio() if ka and kw else float(a.text == w.text)
        dx, dy = w.cx - ex, w.cy - ey
        dist = np.hypot(dx, dy)
        left = abs((w.cx - w.w / 2) - (a.cx - a.w / 2))
        typed = (len(ka) >= 2 and len(kw) >= 2 and (ka.startswith(kw) or kw.startswith(ka))
                 and abs(w.cy - a.cy) < 0.4 * h)
        if ka != kw:
            growing = kw.startswith(ka) and len(kw) > len(ka) and typed and left < 0.7 * h \
                and not kw[len(ka):].isdigit()
            if growing:         # typewriter effect
                return 0.5
            if same < 0.6 or (a.conf > 0.92 and w.conf > 0.92 and not _same_text(a.text, w.text)):
                return None     # two clear readings that differ are two texts
        limit = h * (6.0 if ka == kw and len(ka) >= 4 else 1.5)
        if dist > limit and np.hypot(w.cx - a.cx, w.cy - a.cy) > limit:
            return None
        return same * 2 - min(dist / h, 6) / 6

    def _see(self, tr: Track, t, w: Word, bgr, gray):
        tr.word, tr.last, tr.missed = w, t, 0
        tr.sightings.append((t, w))
        if tr.whole is None or (w.conf > 0.85 and len(_key(w.text)) >= len(_key(tr.whole.text))):
            tr.whole = w
        box = self._small_box(w)
        tr.ref, tr.ref_box = _gradient(an.cut(gray, *box)), box
        region = an.region_for(w.cx, w.cy, w.w, w.h, w.angle, 0.3 * w.h)
        tr.crops.append((t, w, an.cut(bgr, *region), region))
        if len(tr.crops) > MAX_CROPS:   # keep them spread over time
            gaps = [tr.crops[i + 1][0] - tr.crops[i - 1][0] for i in range(1, len(tr.crops) - 1)]
            del tr.crops[1 + int(np.argmin(gaps))]

    def _small_box(self, w: Word):
        return an.region_for(w.cx * self.k, w.cy * self.k, w.w * self.k, w.h * self.k, w.angle, 2)

    def _visible(self, tr: Track, gray, shift=(0.0, 0.0)) -> bool:
        x, y, w, h = tr.ref_box
        moved = x + int(round(shift[0] * self.k)), y + int(round(shift[1] * self.k)), w, h
        return _likeness(tr.ref, an.cut(gray, *moved)) > 0.5

    def _find_start(self, tr: Track, previous, t, rival=None) -> float:
        start = t
        for ft, g in reversed(self.buffer):
            if ft >= t:
                continue
            if ft <= previous - LOOK_BACK or not self._visible(tr, g):
                break
            if rival is not None:
                # "Step 1" and "Step 2" look alike: ask which of the two this frame shows.
                if ft <= rival.last:
                    break
                old = _likeness(rival.ref, an.cut(g, *rival.ref_box))
                if old >= _likeness(tr.ref, an.cut(g, *tr.ref_box)):
                    break
            start = ft
        return start

    def _finish(self, tr: Track, replaced_at=None):
        """The text is gone: find the first frame without it."""
        vx, vy = tr.speed()
        seen = tr.sightings[-1][0]
        tr.end = None
        for ft, g in self.buffer:
            if ft <= tr.last:
                continue
            if not self._visible(tr, g, (vx * (ft - seen), vy * (ft - seen))):
                tr.end = ft
                break
        if tr.end is None:
            tr.end = self.buffer[-1][0]
        if replaced_at is not None:
            tr.end = min(tr.end, replaced_at)
        tr.ref = None
        self.done.append(tr)

    # --- turning tracks into editable items

    def finish(self, duration: float) -> List[TextItem]:
        if self.tail is not None:       # the video may end between two readings
            t, bgr = self.tail
            self._sample(t, bgr, self.buffer[-1][1])
        end = max(duration, self.last_t + 0.02)
        for tr in self.active:
            tr.end = end + 1.0          # until the very last frame
            self.done.append(tr)
        self.active = []
        tracks = [t for t in _heal(self.done) if _credible(t)]
        singles = [build_item(t) for t in tracks]
        return group_lines(sorted(singles, key=lambda i: (i.start, i.path[0][2])))


def _credible(tr: Track) -> bool:
    best = max(w.conf for _, w in tr.sightings)
    text = _best_text(tr)
    if tr.end - tr.first < 0.07:        # nobody can read it: a glitch between two pictures
        return False
    solid = tr.last - tr.first >= SAMPLE_EVERY or len(tr.sightings) > 1
    if len(_key(text)) < 2:
        # A lone sign is usually an icon misread as a letter.
        wide = np.median([w.w / max(w.h, 1) for _, w in tr.sightings]) > 1.6
        if wide or best < 0.9 or not (text.isdigit() or ord(max(text)) > 0x2E80):
            return False
    return best >= (0.7 if solid else 0.85)


def _best_text(tr: Track) -> str:
    votes = defaultdict(float)
    for _, w in tr.sightings:
        votes[w.text] += w.conf ** 4
    longest = max(len(_key(w.text)) for _, w in tr.sightings)
    # During a typewriter effect only the complete text matters.
    full = {s: v for s, v in votes.items() if len(_key(s)) >= 0.9 * longest}
    return max(full or votes, key=(full or votes).get)


def _heal(tracks: List[Track]) -> List[Track]:
    """Rejoin a text that was cut in two by a moment of misreading."""
    tracks = sorted(tracks, key=lambda t: t.first)
    out: List[Track] = []
    for tr in tracks:
        for o in reversed(out):
            a, b = o.sightings[-1][1], tr.sightings[0][1]
            if ((_same_text(a.text, b.text) or _part_of(a, b) or _part_of(b, a)) and 0 <= tr.first - o.end < 0.9
                    and (abs(a.cx - b.cx) < 0.4 * a.h or not _same_text(a.text, b.text)) and abs(a.cy - b.cy) < 0.4 * a.h):
                between = [m for m in out if m is not o and m.first >= o.end - 0.05 and m.end <= tr.first + 0.05
                           and abs(m.word.cy - a.cy) < 0.5 * a.h and abs(m.word.cx - a.cx) < a.w / 2]
                if tr.first - o.end > 0.12 and not between:
                    continue        # it really blinked
                if any(SequenceMatcher(None, _key(m.word.text), _key(a.text)).ratio() < 0.6 or
                       len(m.sightings) > 1 for m in between):
                    continue        # something else was shown in the meantime
                for m in between:
                    out.remove(m)
                o.sightings += tr.sightings
                o.crops = (o.crops + tr.crops)[-MAX_CROPS:]
                o.end, o.last, o.word = tr.end, tr.last, tr.word
                break
        else:
            out.append(tr)
    return out


def build_item(tr: Track) -> TextItem:
    text = _best_text(tr)
    full = [(t, w) for t, w in tr.sightings if len(_key(w.text)) >= 0.9 * len(_key(text))] or tr.sightings
    xs, ys, ws, hs = (np.array([getattr(w, a) for _, w in full]) for a in ("cx", "cy", "w", "h"))
    W, H = float(np.median(ws)), float(np.median(hs))
    angle = float(np.median([w.angle for _, w in full]))
    ts = np.array([t for t, _ in full])

    spread = max(np.abs(xs - np.median(xs)).max(), np.abs(ys - np.median(ys)).max())
    drift = 0.0
    if len(ts) >= 3:
        span = ts[-1] - ts[0]
        drift = max(abs(np.polyfit(ts - ts[0], v, 1)[0]) * span for v in (xs, ys, ws))
    moving = len(ts) > 1 and (spread > 0.35 * H or drift > max(3.0, 0.15 * H))
    if moving and len(ts) > 2:
        # The reader's box can jump a little, for instance around a nearby dot, while the text stays put.
        off = np.hypot(xs - np.median(xs), ys - np.median(ys))
        if np.mean(off < 0.25 * H) >= 0.6 and off.max() < 1.2 * H:
            moving = False
    if moving:
        scale = ws / W if len(ts) >= 3 and abs(np.polyfit(ts - ts[0], ws, 1)[0]) * (ts[-1] - ts[0]) > 0.06 * W \
            else np.ones(len(ts))
        path = [[float(a), float(b), float(c), float(d)] for a, b, c, d in zip(ts, xs, ys, scale)]
    else:
        path = [[float(tr.first), float(np.median(xs)), float(np.median(ys)), 1.0]]

    crops = [c for c in tr.crops if len(_key(c[1].text)) >= 0.9 * len(_key(text))] or tr.crops
    if moving:
        # Reframe every crop on its own sighting.
        rx, ry, rw, rh = an.region_for(0, 0, W, H, angle, 0.3 * H)
        pics = []
        for _, w, px, (x, y, pw, ph) in crops:
            pics.append(an.cut(px, int(round(w.cx + rx - x)), int(round(w.cy + ry - y)), rw, rh))
    else:
        cx, cy = path[0][1], path[0][2]
        X, Y, rw, rh = an.region_for(cx, cy, W, H, angle, 0.3 * H)
        rx, ry = X - cx, Y - cy
        pics = [an.cut(px, X - x, Y - y, rw, rh) for _, w, px, (x, y, pw, ph) in crops]
    # The detector's box can be a little tight, so cover slightly more.
    poly = an.polygon((rh, rw), -rx, -ry, W + 0.2 * H, H * 1.12, angle)
    try:
        info = an.analyse(pics, poly, H, still=not moving)
    except Exception:       # one odd text must not cost the user all the others
        print(f"Could not study the text {text!r}")
        traceback.print_exc()
        info = an.fallback(poly)

    l, tp, r, b = info["extent"]
    line = Line(text, 0.0, 0.0, W, H, angle, an.encode_mask(info["mask"]),
                [float(rx), float(ry), float(rw), float(rh)], flat=info["flat"])
    if "letters" in info:
        line.letters = an.encode_mask(info["letters"])
        line.keep = an.encode_mask(info["keep"]) if info["keep"].any() else ""
    style = Style(color=info["color"], outline=round(info["outline"], 1), outline_color=info["outline_color"])
    item = TextItem(float(tr.first), float(tr.end), path, W, H, text, None, style, angle=angle,
                    lines=[line], confidence=float(max(w.conf for _, w in tr.sightings)))
    # Glyph extent, used to choose the font size. Rotated text falls back on the box.
    if angle == 0:
        item._extent = (l + rx, tp + ry, r + rx, b + ry)
        item._profile = (info["profile"], ry)
        if "reach" in info:
            item._reach = tuple(v + rx for v in info["reach"])
    else:
        item._extent = (-W / 2, -H * 0.38, W / 2, H * 0.38)
    return item


def group_lines(items: List[TextItem]) -> List[TextItem]:
    """Lines of one paragraph or subtitle are edited together."""
    blocks: List[List[TextItem]] = []
    for it in items:
        home = None
        if len(it.path) == 1 and it.angle == 0:
            for b in blocks:
                if _continues(b, it):
                    home = b
                    break
        if home is None:
            blocks.append([it])
        else:
            home.append(it)
    return [merge_items(b) for b in blocks]


def _color_gap(a: str, b: str) -> int:
    return max(abs(int(a[i:i + 2], 16) - int(b[i:i + 2], 16)) for i in (1, 3, 5))


def _continues(block: List[TextItem], it: TextItem) -> bool:
    last = max(block, key=lambda b: b.path[0][2])
    if len(last.path) != 1 or last.angle:
        return False
    h = min(last.h, it.h)
    if max(last.h, it.h) > 1.4 * h or abs(last.start - it.start) > 0.13 or abs(last.end - it.end) > 0.13:
        return False
    if _color_gap(last.style.color, it.style.color) > 60:
        return False
    x0, y0 = last.path[0][1:3]
    x1, y1 = it.path[0][1:3]
    gap = (y1 - it.h / 2) - (y0 + last.h / 2)
    if not -0.35 * h < gap < 0.65 * h or y1 <= y0:
        return False
    return (abs(x1 - x0) < 0.5 * h or abs((x1 - it.w / 2) - (x0 - last.w / 2)) < 0.5 * h
            or abs((x1 + it.w / 2) - (x0 + last.w / 2)) < 0.5 * h)


def merge_items(block: List[TextItem]) -> TextItem:
    """Combine still lines into one item. A single item is returned unchanged."""
    if len(block) == 1:
        return block[0]
    block = sorted(block, key=lambda b: b.path[0][2])
    boxes = [(b.path[0][1] - b.w / 2, b.path[0][2] - b.h / 2, b.path[0][1] + b.w / 2, b.path[0][2] + b.h / 2)
             for b in block]
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    lines = []
    for b in block:
        ox, oy = b.path[0][1] - cx, b.path[0][2] - cy
        for ln in b.lines:
            mb = ln.mask_box
            lines.append(replace(ln, dx=ln.dx + ox, dy=ln.dy + oy,
                                 mask_box=[mb[0] + ox, mb[1] + oy, mb[2], mb[3]] if mb else None))
    first = block[0]
    out = TextItem(min(b.start for b in block), max(b.end for b in block),
                   [[first.path[0][0], cx, cy, 1.0]], x1 - x0, y1 - y0,
                   "\n".join(b.original for b in block), None, first.style, erase=first.erase,
                   lines=lines, confidence=min(b.confidence for b in block))
    spread = {
        "left": np.ptp([b[0] for b in boxes]),
        "center": np.ptp([(b[0] + b[2]) / 2 for b in boxes]),
        "right": np.ptp([b[2] for b in boxes]),
    }
    out._align = min(spread, key=spread.get)
    ox, oy = first.path[0][1] - cx, first.path[0][2] - cy
    if hasattr(first, "_extent"):
        l, t, r, b = first._extent
        out._extent = (l + ox, t + oy, r + ox, b + oy)
        profile, py = first._profile
        out._profile = (profile, py + oy)
        if hasattr(first, "_reach"):
            out._reach = tuple(v + ox for v in first._reach)
        out._pitch = (block[-1].path[0][2] - first.path[0][2]) / (len(block) - 1)
    return out


def scan(video, reader, progress: Callable[[float, List[str]], None] = lambda p, f: None,
         cancelled: Callable[[], bool] = lambda: False) -> List[TextItem]:
    from .draw import fit_style
    info = video.info
    s = Scanner(reader, info.width, info.height)
    last = 0.0
    for t, bgr in video.frames():
        if cancelled():
            raise Cancelled()
        s.feed(t, bgr)
        last = t
        if info.duration:
            progress(min(t / info.duration, 1.0), [tr.word.text for tr in s.active])
    items = s.finish(max(info.duration, last))
    for it in items:
        fit_style(it, info.width)
    items.sort(key=lambda i: (round(i.start, 1), i.path[0][2]))
    return items
