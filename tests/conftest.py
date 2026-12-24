import os

import sys

if sys.platform != "win32":     # on Windows the hidden mode has no fonts; use the real desktop
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


@pytest.fixture(scope="session")
def app():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


@pytest.fixture(scope="session")
def reader(app):
    from vte.ocr import Reader
    return Reader()
