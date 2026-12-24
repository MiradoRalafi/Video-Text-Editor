import os
import sys


def _log():
    """A windowed app has no console: keep messages in a small file, useful if something goes wrong."""
    if sys.stdout is None or sys.stderr is None:
        folder = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "VideoTextEditor")
        try:
            os.makedirs(folder, exist_ok=True)
            f = open(os.path.join(folder, "log.txt"), "w", encoding="utf-8", buffering=1)
        except OSError:
            f = open(os.devnull, "w")
        sys.stdout = sys.stdout or f
        sys.stderr = sys.stderr or f


def main():
    _log()
    from PySide6.QtCore import QLocale, QSettings, QStandardPaths
    from PySide6.QtWidgets import QApplication

    from vte.ui import theme
    from vte.ui.lang import set_language

    testing = "--selftest" in sys.argv
    app = QApplication(sys.argv[:1] if testing else sys.argv)
    app.setApplicationName("VideoTextEditor")
    theme.apply(app)
    if testing:
        from vte.selftest import run
        QStandardPaths.setTestModeEnabled(True)
        sys.exit(run(app, sys.argv[sys.argv.index("--selftest") + 1]))

    saved = QSettings("VideoTextEditor", "VideoTextEditor").value("language")
    set_language(saved or QLocale.system().name())
    from vte.ui.window import Window
    w = Window()
    w.setWindowTitle("Video Text Editor")
    w.show()
    if len(app.arguments()) > 1:
        w.open(app.arguments()[1])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
