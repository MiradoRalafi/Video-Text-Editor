"""Write the application icon to a file."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from PySide6.QtGui import QGuiApplication

from vte.ui.theme import icon_image

app = QGuiApplication(sys.argv)
sys.exit(0 if icon_image().save(sys.argv[1]) else 1)
