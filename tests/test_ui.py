"""Drive the real window: open, wait for the scan, click, type, undo, export."""
import time

import pytest
from PySide6.QtCore import QPoint, QStandardPaths, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import make_video as mv
from vte.ui.lang import FR, set_language
from vte.ui.window import Window
from vte.video import Video


def wait(cond, seconds=40):
    end = time.monotonic() + seconds
    while not cond():
        assert time.monotonic() < end, "timed out"
        QApplication.processEvents()
        time.sleep(0.01)


@pytest.fixture(scope="module")
def clip(tmp_path_factory, app):
    path = tmp_path_factory.mktemp("ui") / "clip.mp4"

    def frames():
        for n in range(75):
            img = mv.slide()
            mv.text(img, "Our services", 150, 200, 60)
            if n >= 25:
                mv.text(img, "Call us today", 150, 520, 50, "#ffe000")
            yield img
    mv.write(path, frames())
    return path


@pytest.fixture
def window(app, clip):
    QStandardPaths.setTestModeEnabled(True)
    set_language("en")
    w = Window()
    w.show()
    rec = w.recovery_path(str(clip))
    import os
    if os.path.exists(rec):
        os.remove(rec)
    w.open(str(clip))
    wait(lambda: w.project.scanned and not w.canvas.image.isNull())
    yield w
    w.close()


def click(w, x, y, double=False):
    k, o = w.canvas.view()
    p = QPoint(int(o.x() + x * k), int(o.y() + y * k))
    (QTest.mouseDClick if double else QTest.mouseClick)(w.canvas, Qt.MouseButton.LeftButton, pos=p)
    return p


def test_click_type_undo_export(window, tmp_path, reader):
    w = window
    assert w.clock.text() == "0:00.02 / 0:03.00"
    assert [i.original for i in w.project.items] == ["Our services", "Call us today"]
    # Click on the picture, then type.
    click(w, 300, 180)
    assert w.item(w.current).original == "Our services"
    click(w, 300, 180, double=True)
    ed = w.panel.rows[w.current].editor
    QTest.keyClicks(ed, "Nos services")
    assert w.item(w.current).new_text == "Nos services"
    # Enter goes to the next text and shows the moment it appears.
    QTest.keyClick(ed, Qt.Key.Key_Return)
    second = w.item(w.current)
    assert second.original == "Call us today" and second.active(w.t)
    QTest.keyClicks(w.panel.rows[second.id].editor, "Appelez")
    w.undo()
    assert w.item(second.id).new_text is None
    assert w.panel.rows[second.id].editor.toPlainText() == ""
    w.redo()
    assert w.item(second.id).new_text == "Appelez"

    out = tmp_path / "out.mp4"
    got = []
    w.on_exported = got.append
    w.start_export(str(out))
    wait(lambda: got)
    v = Video(str(out))
    assert {x.text for x in reader.read(v.frame_at(2.0)[1])} == {"Nos services", "Appelez"}
    v.close()


def test_move_resize_remove_restore(window):
    w = window
    p = click(w, 300, 180)
    it = w.item(w.current)
    QTest.mousePress(w.canvas, Qt.MouseButton.LeftButton, pos=p)
    QTest.mouseMove(w.canvas, p + QPoint(30, 40))
    QTest.mouseRelease(w.canvas, Qt.MouseButton.LeftButton, pos=p + QPoint(30, 40))
    k, _ = w.canvas.view()
    assert it.offset == pytest.approx([30 / k, 40 / k], abs=1)
    assert it.new_text == "Our services"
    w.on_style("size", 80.0)
    assert it.style.size == 80
    w.on_action("remove", it.id)
    assert it.new_text == ""
    w.on_action("restore", it.id)
    assert it.new_text is None and it.offset == [0, 0]


def test_add_text_and_its_timing(window):
    w = window
    w.seek(1.0)
    w.add_text()
    it = w.item(w.current)
    assert it.added and it.active(w.t)
    ed = w.panel.rows[it.id].editor
    QTest.keyClicks(ed, "Bonjour")
    assert it.new_text == "Bonjour"
    w.on_item("start", 0.5)
    w.on_item("end", 2.0)
    assert (it.start, it.end) == (0.5, 2.0)
    w.delete_key()
    assert w.item(it.id) is None
    w.undo()
    assert w.item(it.id).new_text == "Bonjour"


def test_merge_split_keep_appearance(window):
    from vte.draw import layout
    w = window
    w.seek(2.0)
    a, b = w.project.items
    before = [layout(i, 2.0, 1280).rect for i in (a, b)]
    w.on_action("merge", a.id)
    m, = w.project.items
    assert m.original == "Our services\nCall us today"
    w.on_action("split", m.id)
    after = [layout(i, 2.0, 1280).rect for i in w.project.items]
    assert after[0].top() == pytest.approx(before[0].top(), abs=2)
    assert after[1].center().y() == pytest.approx(before[1].center().y(), abs=8)


def test_work_is_restored(window, clip):
    w = window
    w.on_typed(w.project.items[0].id, "Gardé")
    w.close()
    w2 = Window()
    w2.open(str(clip))
    assert w2.project.scanned and w2.project.items[0].new_text == "Gardé"
    w2.close()


def test_playback_advances(window):
    w = window
    w.seek(0)
    w.toggle_play()
    wait(lambda: w.t > 0.4, 10)
    w.toggle_play()
    assert not w.playing


def test_slow_audio_does_not_skip_the_video(window):
    class SlowPlayer:
        def setPosition(self, _): pass
        def play(self): time.sleep(1.0)
        def pause(self): pass
        def isPlaying(self): return False
        def deleteLater(self): pass
    w = window
    w.player = SlowPlayer()
    w.seek(0)
    w.toggle_play()
    wait(lambda: w.t > 0.1, 10)
    assert w.t < 0.6
    time.sleep(1.0)     # the window itself is held up
    before = w.t
    wait(lambda: w.t > before, 10)
    assert w.t < before + 0.5
    w.pause()


def test_language_switch(window):
    w = window
    w.change_language("fr")
    assert w.a_export.text() == "Exporter la vidéo" and len(w.panel.rows) == 2
    w.change_language("en")


def test_bad_file_is_reported(window, tmp_path):
    w = window
    seen = []
    w.error = lambda *a: seen.append(a)
    bad = tmp_path / "x.mp4"
    bad.write_text("not a video")
    w.open(str(bad))
    assert seen and w.project is not None


def test_every_label_is_translated():
    import pathlib
    import re
    src = "".join(p.read_text(encoding="utf-8") for p in pathlib.Path("vte/ui").glob("*.py") if p.name != "lang.py")
    for s in re.findall(r'\btr\(\s*"([^"]+)"', src):
        assert s in FR, s
