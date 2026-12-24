"""If this fails, the test clips are blank and other failures say nothing about the app."""
import numpy as np

import make_video as mv


def test_text_is_really_drawn(app):
    img = np.zeros((100, 400, 3), np.uint8)
    mv.text(img, "Hello", 20, 70, 50)
    assert (img > 200).sum() > 1000
