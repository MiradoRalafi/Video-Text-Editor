"""Project data: the texts found in (or added to) a video."""
from __future__ import annotations

import copy
import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from typing import List, Optional

FORMAT_VERSION = 1

ERASE_AUTO, ERASE_BLUR, ERASE_BOX, ERASE_NONE = "auto", "blur", "box", "none"


@dataclass
class Line:
    """One detected line. dx/dy are relative to the item's centre."""
    text: str
    dx: float
    dy: float
    w: float
    h: float
    angle: float = 0.0
    mask: str = ""      # PNG (base64) of the glyph pixels, covering mask_box
    mask_box: Optional[List[float]] = None  # x, y, w, h relative to the centre
    letters: str = ""   # PNG, same framing: the glyphs alone, protected while a neighbour is erased
    keep: str = ""      # PNG, same framing: a mark beside the text (a coloured dot) that must stay
    flat: bool = False  # plain background: can be repainted instead of inpainted


@dataclass
class Style:
    family: str = "Arial"
    size: float = 40.0          # em size, in video pixels
    bold: bool = False
    italic: bool = False
    color: str = "#ffffff"
    outline: float = 0.0        # width in video pixels
    outline_color: str = "#000000"
    align: str = "left"
    spacing: float = 1.2        # line pitch / size
    autofit: bool = True
    box_color: str = "#000000"  # used by the "box" erase mode


@dataclass
class TextItem:
    start: float
    end: float
    # Path of the centre: [time, x, y, scale]. One entry when the text is still.
    path: List[List[float]]
    w: float
    h: float
    original: str = ""
    new_text: Optional[str] = None  # None: untouched. "": removed.
    style: Style = field(default_factory=Style)
    erase: str = ERASE_AUTO
    angle: float = 0.0
    baseline: float = 0.0           # first baseline, relative to the centre
    offset: List[float] = field(default_factory=lambda: [0.0, 0.0])
    # Left and right ends of the original letters, relative to the centre.
    ink: Optional[List[float]] = None
    lines: List[Line] = field(default_factory=list)
    added: bool = False
    confidence: float = 1.0
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    @property
    def edited(self) -> bool:
        return self.added or self.new_text is not None

    @property
    def text(self) -> str:
        return self.original if self.new_text is None else self.new_text

    def active(self, t: float) -> bool:
        return self.start - 1e-4 <= t < self.end - 1e-4

    def place(self, t: float):
        """Centre and scale of the original text at time t."""
        p = self.path
        if t <= p[0][0] or len(p) == 1:
            if len(p) > 1:  # keep moving at the same speed just before the first sighting
                return _lerp(p[0], p[1], t)
            return tuple(p[0][1:])
        for a, b in zip(p, p[1:]):
            if t <= b[0]:
                return _lerp(a, b, t)
        return _lerp(p[-2], p[-1], t)


def _lerp(a, b, t):
    k = (t - a[0]) / max(b[0] - a[0], 1e-6)
    k = min(max(k, -1.0), 2.0)
    return tuple(a[i] + (b[i] - a[i]) * k for i in (1, 2, 3))


def item_from_dict(d: dict) -> TextItem:
    d = dict(d)
    d["style"] = Style(**d["style"])
    d["lines"] = [Line(**x) for x in d["lines"]]
    return TextItem(**d)


@dataclass
class Project:
    video: str
    items: List[TextItem] = field(default_factory=list)
    scanned: bool = False

    def snapshot(self) -> List[TextItem]:
        return copy.deepcopy(self.items)

    def save(self, path: str) -> None:
        data = {"format": FORMAT_VERSION, "video": os.path.abspath(self.video),
                "scanned": self.scanned, "items": [asdict(i) for i in self.items]}
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)

    @classmethod
    def load(cls, path: str) -> "Project":
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("format", 0) > FORMAT_VERSION:
            raise ValueError("This project was made with a newer version of the app.")
        video = d["video"]
        beside = os.path.join(os.path.dirname(os.path.abspath(path)),
                              os.path.basename(video.replace("\\", "/")))
        if not os.path.exists(video) and os.path.exists(beside):
            video = beside  # the folder was moved
        return cls(video, [item_from_dict(i) for i in d["items"]], d["scanned"])
