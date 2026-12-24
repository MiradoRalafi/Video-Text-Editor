from PySide6.QtGui import QColor, QPalette


def apply(app):
    app.setStyle("Fusion")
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
