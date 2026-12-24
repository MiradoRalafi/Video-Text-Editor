"""Draw the application icon."""
import sys

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter

app = QGuiApplication(sys.argv)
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
sys.exit(0 if img.save(sys.argv[1]) else 1)
