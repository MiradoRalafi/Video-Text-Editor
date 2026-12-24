# Run from the repository root: pyinstaller packaging/app.spec
import os
from PyInstaller.utils.hooks import collect_data_files

root = os.path.abspath(os.path.join(SPECPATH, ".."))
a = Analysis(
    [os.path.join(root, "vte", "__main__.py")],
    pathex=[root],
    datas=collect_data_files("rapidocr"),
    hiddenimports=["vte.selftest"],
    excludes=["tkinter", "matplotlib", "PySide6.QtWebEngineCore", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtPdf",
              "pytest", "torch", "paddle"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="VideoTextEditor", console=False,
          icon=os.path.join(root, "build", "icon.ico"))
coll = COLLECT(exe, a.binaries, a.datas, name="VideoTextEditor")
