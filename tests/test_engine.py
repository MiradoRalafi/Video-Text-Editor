import av
import numpy as np
import pytest

import make_video as mv
from vte.draw import Compositor
from vte.export import export
from vte.model import Project
from vte.scan import scan
from vte.video import Video

F = mv.FPS


def find(items, s):
    hits = [i for i in items if s in i.original]
    assert len(hits) == 1, (s, [(i.original, i.start, i.end) for i in items])
    return hits[0]


@pytest.fixture(scope="module")
def slides(tmp_path_factory, app, reader):
    path = tmp_path_factory.mktemp("v") / "slides.mp4"

    def frames(with_text=True):
        for n in range(150):
            img = mv.slide()
            if with_text:
                if 13 <= n < 90:
                    mv.text(img, "Welcome to our café", 330, 150, 64, bold=True)
                if 40 <= n < 111:
                    mv.text(img, "The first line of this text", 100, 400, 40, "#ffe000")
                    mv.text(img, "and here is the second one", 100, 450, 40, "#ffe000")
                if n < 60:
                    mv.text(img, "Step 1", 900, 650, 44)
                else:
                    mv.text(img, "Step 2", 900, 650, 44)
            yield img
    mv.write(path, frames())
    v = Video(str(path))
    items = scan(v, reader)
    v.close()
    return path, items, frames


def test_finds_texts_and_exact_times(slides):
    _, items, _ = slides
    for s, a, b in (("Welcome to our café", 13, 90), ("The first line", 40, 111), ("Step 1", 0, 60)):
        it = find(items, s)
        assert abs(it.start * F - a) <= 1 and abs(it.end * F - b) <= 1, (s, it.start * F, it.end * F)
    assert abs(find(items, "Step 2").start * F - 60) <= 1
    assert find(items, "Step 2").end >= 150 / F
    assert len(items) == 4


def test_lines_are_grouped_and_style_matched(slides):
    _, items, _ = slides
    it = find(items, "The first line")
    assert it.original == "The first line of this text\nand here is the second one"
    assert it.style.align == "left"
    r, g, b = (int(it.style.color[i:i + 2], 16) for i in (1, 3, 5))
    assert r > 235 and 200 < g < 245 and b < 40
    assert abs(it.style.size - 40) < 5 and not it.style.bold
    from vte.draw import ink, layout
    k = 40 / 100
    start = 100 + ink("The first line of this text", "Arial", False, False).left() * k
    assert abs(layout(it, 2.0, 1280).rect.left() - start) < 4
    w = find(items, "Welcome")
    assert abs(w.style.size - 64) < 7 and w.style.bold and w.style.outline == 0


def test_erase_is_invisible_on_gradient(slides):
    path, items, frames = slides
    for i in items:
        i.new_text = ""
    v = Video(str(path))
    clean = mv.slide().astype(int)
    comp = Compositor()
    for n in (13, 50, 80, 110, 149):
        _, img = v.frame_at(n / F + 0.001)
        comp.apply(img, n / F, items)
        assert np.abs(img.astype(int) - clean).max() < 16, n
    v.close()
    for i in items:
        i.new_text = None


def test_export_keeps_audio_and_timing(slides, tmp_path, reader):
    path, items, _ = slides
    find(items, "Welcome").new_text = "Bienvenue dans notre café"
    out = tmp_path / "out.mp4"
    export(str(path), str(out), items)
    find(items, "Welcome").new_text = None

    def packets(p):
        with av.open(str(p)) as c:
            return [bytes(x) for x in c.demux(audio=0) if x.size]

    def times(p):
        with av.open(str(p)) as c:
            return [round(float(f.pts * f.time_base), 3) for f in c.decode(video=0)]
    assert packets(path) == packets(out)
    assert times(path) == times(out)
    v = Video(str(out))
    words = [w.text for w in reader.read(v.frame_at(2.0)[1])]
    assert "Bienvenue dans notre café" in words
    assert not any("Welcome" in w for w in words)
    # Nothing is drawn outside the time span, and unedited texts are intact.
    assert not any("Bienvenue" in w.text for w in reader.read(v.frame_at(0.3)[1]))
    assert any("Step 1" in w for w in words)
    v.close()


def test_project_round_trip(slides, tmp_path):
    path, items, _ = slides
    p = Project(str(path), items, True)
    p.save(str(tmp_path / "a.vtp"))
    q = Project.load(str(tmp_path / "a.vtp"))
    assert q.items == items and q.scanned


def test_outlined_subtitles_on_moving_scene(tmp_path, app, reader):
    big = mv.scenery(1700, 720)

    def frames():
        for n in range(100):
            img = big[:, n * 3:n * 3 + 1280].copy()
            if 10 <= n < 48:
                mv.text(img, "I never said that", 440, 640, 48, outline="#000000")
            if 48 <= n < 90:
                mv.text(img, "But you thought it", 430, 640, 48, outline="#000000")
            yield img
    path = tmp_path / "scene.mp4"
    mv.write(path, frames())
    v = Video(str(path))
    items = scan(v, reader)
    a, b = find(items, "I never said that"), find(items, "But you thought it")
    assert len(items) == 2
    for it, s, e in ((a, 10, 48), (b, 48, 90)):
        assert abs(it.start * F - s) <= 2 and abs(it.end * F - e) <= 2, (it.start * F, it.end * F)
        assert it.style.color == "#ffffff" and it.style.outline > 0 and it.style.align == "center"
        assert max(int(it.style.outline_color[i:i + 2], 16) for i in (1, 3, 5)) < 60
    a.new_text = b.new_text = ""
    comp = Compositor()
    for n in (15, 40, 60, 85):
        _, img = v.frame_at(n / F + 0.001)
        comp.apply(img, n / F, items)
        assert reader.read(img) == []
        d = np.abs(img.astype(int) - big[:, n * 3:n * 3 + 1280]).mean(axis=2)
        assert np.percentile(d[590:660, 430:860], 99) < 45, n
    v.close()


def test_scrolling_text_is_followed(tmp_path, app, reader):
    def frames():
        for n in range(75):
            img = mv.slide()
            mv.text(img, "Directed by Someone", 380, 700 - n * 6, 44)
            yield img
    path = tmp_path / "credits.mp4"
    mv.write(path, frames(), audio=False)
    v = Video(str(path))
    items = scan(v, reader)
    it = find(items, "Directed by Someone")
    assert len(it.path) > 2
    it.new_text = ""
    comp = Compositor()
    clean = mv.slide().astype(int)
    for n in (5, 23, 41, 66):
        _, img = v.frame_at(n / F + 0.001)
        comp.apply(img, n / F, items)
        assert np.percentile(np.abs(img.astype(int) - clean), 99.99) < 30, n
    v.close()


def test_other_audio_is_converted(tmp_path, app):
    path = tmp_path / "a.mkv"
    mv.write(path, (mv.slide(640, 360) for _ in range(30)), acodec="flac")
    out = tmp_path / "b.mp4"
    export(str(path), str(out), [])
    with av.open(str(out)) as c:
        assert c.streams.audio[0].codec_context.name == "aac"
        assert abs(sum(f.samples for f in c.decode(audio=0)) / 48000 - 1.2) < 0.06


def test_export_refuses_to_overwrite_source(tmp_path, app):
    path = tmp_path / "a.mp4"
    mv.write(path, (mv.slide(320, 240) for _ in range(5)))
    with pytest.raises(ValueError):
        export(str(path), str(path), [])
    assert path.stat().st_size > 0


@pytest.mark.parametrize("name,codec", [("a.avi", "libmp3lame"), ("a.ts", "aac"), ("a.mkv", "libopus")])
def test_common_formats(tmp_path, app, name, codec):
    path, out = tmp_path / name, tmp_path / "out.mp4"
    mv.write(path, (mv.slide(640, 360) for _ in range(40)), acodec=codec)
    v = Video(str(path))
    assert v.frame_at(0.0)[0] == 0
    assert v.frame_at(1.21)[0] == pytest.approx(1.2, abs=0.005)
    assert v.frame_at(0.41)[0] == pytest.approx(0.4, abs=0.005)
    v.close()
    export(str(path), str(out), [])
    with av.open(str(out)) as c:
        assert sum(1 for _ in c.decode(video=0)) == 40
    with av.open(str(out)) as c:
        assert sum(f.samples for f in c.decode(audio=0)) / 48000 == pytest.approx(1.6, abs=0.08)


def test_one_bad_text_does_not_stop_the_search(slides, reader, monkeypatch):
    from vte import analyse
    real, calls = analyse.analyse, []

    def fragile(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise ValueError("cannot convert float NaN to integer")
        return real(*a, **k)
    monkeypatch.setattr(analyse, "analyse", fragile)
    v = Video(str(slides[0]))
    items = scan(v, reader)
    v.close()
    assert {"Welcome to our café", "Step 1", "Step 2"} <= {i.original for i in items}


def test_long_texts_tolerate_a_misread_letter():
    from vte.scan import _same_text
    a = "ArgumentOutOfRangeException: Index was out of range."
    assert _same_text(a, a.replace("OfRange", "OrRange"))
    assert not _same_text("Step 1", "Step 2") and not _same_text("cat", "car")
    assert not _same_text("The total price of the trip is 1250 euros", "The total price of the trip is 1350 euros")


def test_unsteady_box_is_not_movement():
    from vte.ocr import Word
    from vte.scan import Track, build_item
    from vte import analyse as an
    img = mv.slide(640, 360)
    mv.text(img, "Offline", 200, 200, 30)

    def item(xs):
        tr = Track(Word("Offline", 0.99, xs[0], 190, 100, 36, 0.0), 0.0, 4.0, end=4.0)
        for n, x in enumerate(xs):
            w = Word("Offline", 0.99, x, 190, 100, 36, 0.0)
            region = an.region_for(x, 190, 100, 36, 0.0, 11)
            tr.sightings.append((n * 0.4, w))
            tr.crops.append((n * 0.4, w, an.cut(img, *region), region))
        return build_item(tr)
    assert len(item([250, 250, 236, 250, 251, 236, 250, 250]).path) == 1
    assert len(item([200, 215, 230, 245, 260, 275, 290, 305]).path) == 8


def test_pieces_of_a_text_are_not_new_texts():
    from vte.ocr import Word
    from vte.scan import _part_of
    whole = Word("Hors ligne", 1, 100, 50, 80, 20, 0)
    assert _part_of(Word("ligne", 1, 118, 50, 42, 20, 0), whole)
    assert not _part_of(Word("ligne", 1, 118, 90, 42, 20, 0), whole)       # another line
    assert not _part_of(Word("Step", 1, 90, 50, 40, 20, 0), Word("Step 2", 1, 100, 50, 60, 20, 0))


def test_only_the_changed_part_is_read(tmp_path, app, reader):
    """A mouse moving in a corner must not cost a full reading, nor lose any text."""
    import cv2

    def frames():
        for n in range(100):
            img = mv.slide(1920, 1080)
            mv.text(img, "Always here", 1200, 150, 50)
            mv.text(img, "First sentence" if n < 60 else "Another one now", 100, 900, 50)
            cv2.circle(img, (300 + n * 4, 700), 12, (255, 255, 255), -1)
            yield img
    path = tmp_path / "mouse.mp4"
    mv.write(path, frames(), audio=False)
    sizes = []

    class Spy:
        MAX_SIDE = reader.MAX_SIDE

        def read(self, img, full_side=0):
            sizes.append(img.shape[0] * img.shape[1])
            return reader.read(img, full_side)
    v = Video(str(path))
    items = scan(v, Spy())
    v.close()
    assert len(items) == 3
    assert abs(find(items, "First").end * F - 60) <= 1 and abs(find(items, "Another").start * F - 60) <= 1
    assert find(items, "Always").start == 0 and find(items, "Always").end >= 4
    assert sum(x < 1920 * 1080 * 0.6 for x in sizes) >= len(sizes) - 2


def test_erasing_leaves_the_neighbours_alone(tmp_path, app, reader):
    """A red dot just before a text, and another text just below it."""
    import cv2
    scene = mv.scenery(1280, 720) // 2 + 40

    def picture(top=True):
        img = scene.copy()
        cv2.circle(img, (188, 393), 5, (0, 0, 255), -1)
        if top:
            mv.text(img, "Hors ligne", 196, 400, 20)
        mv.text(img, "DISCUTER AVEC", 180, 421, 22, "#fce95b", bold=True)
        return img
    path = tmp_path / "dot.mp4"
    mv.write(path, (picture() for _ in range(30)), audio=False)
    v = Video(str(path))
    items = scan(v, reader)
    find(items, "ligne").new_text = ""
    img = v.frame_at(0.5)[1]
    v.close()
    before = img.copy()
    Compositor().apply(img, 0.5, items)
    # Compared with the video's own frame: compression alone blurs small coloured details.
    change = np.abs(img.astype(int) - before).max(axis=2)
    assert change[386:400, 181:195].mean() < 1      # the dot
    assert change[404:424, 180:380].mean() < 2      # the text below
    d = np.abs(img.astype(int) - picture(top=False)).max(axis=2)
    assert d[380:402, 196:300].mean() < 20          # no smear where the text was
