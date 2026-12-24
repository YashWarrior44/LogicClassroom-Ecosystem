"""PDFs for the tests, made with Qt so that nothing else has to be installed."""
from PySide6.QtCore import QMarginsF, QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QFont, QPageSize, QPainter, QPdfWriter

COLOURS = ("#d03030", "#30a040", "#3050d0", "#c0a020", "#8030b0")


def make_pdf(path, sizes):
    """One page per (width, height) in points: its number, large, and a block
    of its own colour (COLOURS, in turn) filling the top left quarter."""
    out = QPdfWriter(str(path))
    out.setResolution(72)
    out.setPageMargins(QMarginsF(0, 0, 0, 0))
    p = None
    for i, (w, h) in enumerate(sizes):
        out.setPageSize(QPageSize(QSizeF(w, h), QPageSize.Point, "",
                                  QPageSize.ExactMatch))
        if p is None:
            p = QPainter(out)
        else:
            out.newPage()
        p.fillRect(QRectF(0, 0, w / 2, h / 2), QColor(COLOURS[i % 5]))
        f = QFont("Arial")
        f.setPixelSize(int(min(w, h) / 5))
        p.setFont(f)
        p.drawText(QRectF(w / 2, h / 2, w / 2, h / 2), Qt.AlignCenter, str(i + 1))
    p.end()
    return path
