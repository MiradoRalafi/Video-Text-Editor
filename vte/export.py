"""Write the edited video."""
from __future__ import annotations

import os
from fractions import Fraction
from typing import Callable, List

import av
from av.video.reformatter import Colorspace

from .draw import Compositor
from .model import TextItem
from .scan import Cancelled
from .video import Stamper, Video, _matrix, to_bgr

# Audio that can be stored in an MP4 as it is. Anything else is converted to AAC.
MP4_AUDIO = {"aac", "mp3", "ac3", "eac3", "alac"}


def export(src: str, dst: str, items: List[TextItem],
           progress: Callable[[float], None] = lambda p: None,
           cancelled: Callable[[], bool] = lambda: False, crf: int = 18) -> None:
    if os.path.exists(dst) and os.path.samefile(src, dst):
        raise ValueError("The new video cannot replace the original.")
    part = os.path.splitext(dst)[0] + ".part.mp4"
    try:
        _export(src, part, items, progress, cancelled, crf)
        os.replace(part, dst)
    except BaseException:
        if os.path.exists(part):
            os.remove(part)
        raise


class AacTrack:
    """Converts one audio stream, keeping it aligned with the picture."""

    def __init__(self, out, source):
        rate = min(source.codec_context.sample_rate, 48000)
        layout = "mono" if source.codec_context.channels == 1 else "stereo"
        self.out, self.rate = out, rate
        self.stream = out.add_stream("aac", rate=rate)
        self.stream.codec_context.layout = layout
        self.stream.codec_context.bit_rate = 192000
        self.resampler = av.AudioResampler("fltp", layout, rate)
        self.next = None

    def feed(self, frame):
        if self.next is None:
            self.next = max(0, round((frame.time or 0.0) * self.rate))
        frame.pts = None
        self._encode(self.resampler.resample(frame))

    def _encode(self, frames):
        for f in frames:
            f.pts, f.time_base = self.next, Fraction(1, self.rate)
            self.next += f.samples
            self.out.mux(self.stream.encode(f))

    def close(self):
        if self.next is not None:
            self._encode(self.resampler.resample(None))
            self.out.mux(self.stream.encode(None))


def _export(src, dst, items, progress, cancelled, crf):
    probe = Video(src)
    info, origin, tb = probe.info, probe.origin, probe.tb
    probe.close()
    comp = Compositor()
    with av.open(src) as inp, av.open(dst, "w", options={"movflags": "+faststart"}) as out:
        vin = inp.streams.video[0]
        vin.codec_context.thread_type = "AUTO"
        vout = out.add_stream("libx264", rate=vin.average_rate or 25)
        cc = vout.codec_context
        cc.width, cc.height, cc.pix_fmt = info.width, info.height, "yuv420p"
        cc.options = {"crf": str(crf), "preset": "medium"}
        cc.time_base = vin.time_base
        vout.time_base = vin.time_base
        if vin.sample_aspect_ratio:
            sar = vin.sample_aspect_ratio
            cc.sample_aspect_ratio = 1 / sar if info.rotation in (90, 270) else sar

        audio = {}
        for a in inp.streams.audio:
            if a.codec_context is None:
                continue
            if a.codec_context.codec.canonical_name in MP4_AUDIO:
                audio[a.index] = out.add_stream_from_template(a)
            else:
                audio[a.index] = AacTrack(out, a)

        streams = [vin] + [a for a in inp.streams.audio if a.index in audio]
        tagged = False
        stamp = Stamper(inp)
        shift = origin if stamp.by_order else 0
        for packet in inp.demux(streams):
            if cancelled():
                raise Cancelled()
            if packet.stream.index != vin.index:
                target = audio[packet.stream.index]
                if isinstance(target, AacTrack):
                    for f in packet.decode():
                        target.feed(f)
                elif packet.dts is not None:
                    packet.stream = target
                    out.mux(packet)
                continue
            for frame in packet.decode():
                pts = stamp(frame)
                matrix = _matrix(frame)
                if not tagged:
                    cc.colorspace = {Colorspace.ITU709: 1, Colorspace.BT2020: 9}.get(matrix, 6)
                    cc.color_range = 1
                    cc.color_primaries, cc.color_trc = int(frame.color_primaries), int(frame.color_trc)
                    tagged = True
                t = (pts - origin) * tb
                even = frame.width == info.width and frame.height == info.height
                busy = any(i.edited and i.active(t) for i in items)
                if busy or info.rotation or not even:
                    img = to_bgr(frame, info.rotation)
                    comp.apply(img, t, items)
                    new = av.VideoFrame.from_ndarray(img, format="bgr24")
                    new = new.reformat(format="yuv420p", dst_colorspace=matrix)
                else:       # nothing to edit: skip the trip through RGB
                    new = frame.reformat(format="yuv420p", src_colorspace=matrix, dst_colorspace=matrix)
                new.pts, new.time_base = pts - shift, vin.time_base
                new.pict_type = 0
                out.mux(vout.encode(new))
                if info.duration:
                    progress(min(t / info.duration, 1.0))
        out.mux(vout.encode(None))
        for target in audio.values():
            if isinstance(target, AacTrack):
                target.close()
    progress(1.0)
