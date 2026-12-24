"""Odd shapes met in real videos must never stop the search."""
import cv2
import numpy as np
import pytest

from vte import analyse as an


def study(crops, w, h):
    H, W = crops[0].shape[:2]
    return an.analyse(crops, an.polygon((H, W), W / 2, H / 2, w, h, 0), h)


def check(a):
    assert len(a["color"]) == 7 and len(a["outline_color"]) == 7
    assert all(np.isfinite(v) for v in (*a["extent"], a["outline"], a["profile"].sum()))


def test_one_pixel_strokes():
    """Small menu text: strokes with no inside. Used to fail with 'cannot convert float NaN to integer'."""
    img = np.full((24, 90, 3), 40, np.uint8)
    for x in range(12, 78, 6):
        img[7:17, x] = 220
    a = study([img] * 4, 74, 14)
    check(a)
    assert int(a["color"][1:3], 16) > 200


@pytest.mark.parametrize("seed", range(4))
def test_random_pictures(seed):
    r = np.random.default_rng(seed)
    for _ in range(40):
        h, w = int(r.integers(7, 40)), int(r.integers(8, 160))
        size = (h + 2 * int(h * 0.3) + 1, w + 2 * int(h * 0.3) + 1)
        kind = r.integers(4)
        base = np.full((*size, 3), int(r.integers(256)), np.uint8)
        crops = []
        for _ in range(int(r.integers(1, 6))):
            c = base.copy()
            if kind == 1:
                c = r.integers(0, 256, c.shape, np.uint8)
            elif kind == 2:     # scattered thin marks
                c[r.integers(0, size[0], 30), r.integers(0, size[1], 30)] = 255
            elif kind == 3:
                cv2.line(c, (0, size[0] // 2), (size[1], size[0] // 2), (255, 255, 255), 1)
            crops.append(c)
        check(study(crops, w, h))
