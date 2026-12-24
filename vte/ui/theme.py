from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPalette, QPixmap


def icon_image() -> QImage:
    img = QImage(256, 256, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#2f7de1"))
    p.drawRoundedRect(QRectF(8, 40, 240, 176), 28, 28)
    f = QFont("Arial")
    f.setPixelSize(150)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("white"))
    p.drawText(QRectF(8, 34, 220, 176), Qt.AlignmentFlag.AlignCenter, "T")
    p.fillRect(QRectF(186, 76, 9, 104), QColor("white"))
    p.end()
    return img


def apply(app):
    app.setStyle("Fusion")
    app.setWindowIcon(QIcon(QPixmap.fromImage(icon_image())))
    R, G = QPalette.ColorRole, QPalette.ColorGroup
    p = QPalette()
    for role, c in ((R.Window, "#23262c"), (R.WindowText, "#e6e8ec"), (R.Base, "#1b1d22"), (R.AlternateBase, "#2c3038"),
                    (R.Text, "#e6e8ec"), (R.Button, "#3a3f4a"), (R.ButtonText, "#e6e8ec"), (R.BrightText, "#ffffff"),
                    (R.Highlight, "#2f7de1"), (R.HighlightedText, "#ffffff"), (R.Link, "#4c9dff"),
                    (R.ToolTipBase, "#1b1d22"), (R.ToolTipText, "#e6e8ec"), (R.PlaceholderText, "#8b909a")):
        p.setColor(role, QColor(c))
    for role in (R.WindowText, R.Text, R.ButtonText):
        p.setColor(G.Disabled, role, QColor("#6b7079"))
    app.setPalette(p)
