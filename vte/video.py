"""Reading video files. Times are seconds from the first video frame."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Optional, Tuple

import av
import numpy as np
from av.video.reformatter import Colorspace


@dataclass
class VideoInfo:
    width: int      # as displayed, after rotation; always even
    height: int
    fps: float
    duration: float
    rotation: int
    has_audio: bool
    hdr: bool


def _matrix(frame) -> Colorspace:
    """The YUV matrix of a frame. Untagged video follows the usual HD/SD convention."""
    cs = int(frame.colorspace)
    if cs in (9, 10):
        return Colorspace.BT2020
    if cs == 1:
        return Colorspace.ITU709
    if cs in (4, 5, 6):
        return Colorspace.ITU601
    return Colorspace.ITU709 if min(frame.height, frame.width) >= 720 else Colorspace.ITU601


def to_bgr(frame, rotation: int) -> np.ndarray:
    img = frame.reformat(format="bgr24", src_colorspace=_matrix(frame)).to_ndarray()
    if rotation:
        img = np.rot90(img, rotation // 90)
    h, w = img.shape[0] & ~1, img.shape[1] & ~1
    return np.ascontiguousarray(img[:h, :w])


class Stamper:
    """Gives every frame a dependable timestamp, in stream units."""

    def __init__(self, container):
        # AVI does not store display times; only the decoding clock is regular.
        self.by_order = container.format.name == "avi"
        self.last = None

    def __call__(self, frame) -> int:
        t = frame.dts if self.by_order else frame.pts
        if t is None and not (self.by_order and self.last is not None):
            t = frame.best_effort_timestamp
        if self.last is not None and (t is None or t <= self.last):
            t = self.last + 1
        self.last = t if t is not None else 0
        return self.last


class Video:
    def __init__(self, path: str):
        self.path = path
        self._open()
        self.tb = float(self.stream.time_base)
        self._frames: Optional[Iterator] = None
        self._last: Optional[Tuple[float, object]] = None
        self._next: Optional[Tuple[float, object]] = None

        first = next(self.container.decode(self.stream), None)
        if first is None:
            raise ValueError("This video could not be read.")
        self.origin = Stamper(self.container)(first)
        rotation = int(round(getattr(first, "rotation", 0) / 90.0)) * 90 % 360
        w, h = first.width, first.height
        if rotation in (90, 270):
            w, h = h, w
        fps = float(self.stream.average_rate or self.stream.guessed_rate or 25)
        if self.stream.duration:
            duration = self.stream.duration * self.tb
        elif self.container.duration:
            duration = self.container.duration / av.time_base
        else:
            duration = 0.0
        trc = int(first.color_trc)
        self.info = VideoInfo(w & ~1, h & ~1, fps, duration, rotation,
                              bool(self.container.streams.audio), trc in (16, 18))
        self._rewind(0.0)

    def _open(self):
        self.container = av.open(self.path)
        if not self.container.streams.video:
            raise ValueError("This file contains no video.")
        self.stream = self.container.streams.video[0]
        self.stream.codec_context.thread_type = "AUTO"

    def close(self):
        self._frames = None
        self.container.close()

    def _rewind(self, t: float):
        """Go to a frame at or before t. Some formats seek badly, so check and fall back."""
        for start in (t, t - 5.0, t - 30.0):
            if start <= 0:
                break
            try:
                self.container.seek(int(self.origin + start / self.tb), stream=self.stream, backward=True)
            except av.error.FFmpegError:
                break
            self._begin()
            if self._next and self._next[0] <= t + 1e-4:
                return
        self.container.close()
        self._open()
        self._begin()

    def _begin(self):
        self._frames = self._decode()
        self._last = None
        self._next = next(self._frames, None)

    def _decode(self):
        stamp = Stamper(self.container)
        for f in self.container.decode(self.stream):
            yield (stamp(f) - self.origin) * self.tb, f

    def frame_at(self, t: float) -> Tuple[float, np.ndarray]:
        """The frame on screen at time t, with its own timestamp."""
        eps = 1e-4
        here = self._last[0] if self._last else (self._next[0] if self._next else None)
        if here is None or t < here - eps or t > here + 2.0:
            self._rewind(t)
        while self._next and (self._last is None or self._next[0] <= t + eps):
            self._last = self._next
            self._next = next(self._frames, None)
        if self._last is None:
            raise ValueError("This video could not be read.")
        return self._last[0], to_bgr(self._last[1], self.info.rotation)

    def frames(self) -> Iterator[Tuple[float, np.ndarray]]:
        """Every frame, from the start."""
        self._rewind(0.0)
        while self._next:
            self._last = self._next
            self._next = next(self._frames, None)
            yield self._last[0], to_bgr(self._last[1], self.info.rotation)
