"""
list_tiles.py — the pages of the scrolling list, rasterised once.

WHY THIS EXISTS
===============
Scrolling the page list used to redraw it. Every step of a scroll threw the
whole window's picture away and rasterised it again: each stroke, each shape,
and each slide background resampled to size, for every sheet in view. The
cost had nothing to do with how many pages the board had and everything to
do with how many PIXELS the screen had, so a laptop managed 40 fps and a 4K
smart board about ten — a constant low frame rate however short the board.

Nothing on a page changes because it moved. So each sheet is rasterised into
horizontal BANDS at the size it is shown, and a scroll frame copies bands to
the screen: no strokes, no resampling, one opaque copy per pixel.

WHY BANDS AND NOT WHOLE PAGES
=============================
A page-sized picture costs a page-sized render the moment its first row
scrolls into view, which is a visible hitch at every page boundary. A band is
a few milliseconds. The ones just out of view are made ahead of time, one per
turn of the event loop, so they are normally ready before they are needed.

This file holds the pictures and decides which to keep. Drawing one is the
canvas's job (CanvasWidget._render_band): the same calls one-page mode uses.
"""
from __future__ import annotations

from collections import OrderedDict
from typing import Optional

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtGui import QImage, QPixmap

__all__ = ["BandCache", "ImageLoader", "BAND_PX"]

#: Height of a band in DEVICE pixels.
BAND_PX = 256

#: At 4K a sheet that fills the window is about 30 MB, and a window either
#: side of the visible one is kept ready.
_BUDGET = 224 * 1024 * 1024


class BandCache:
    """(page, band) -> QPixmap, least recently shown dropped first."""

    def __init__(self, budget: int = _BUDGET) -> None:
        self._bands: "OrderedDict[tuple, QPixmap]" = OrderedDict()
        self._bytes = 0
        self._budget = budget
        self._stamp: Optional[tuple] = None
        self.renders = 0            # bands drawn so far; the tests watch it

    def use(self, stamp: tuple) -> None:
        """Declare what the bands are valid FOR (scale, pixel ratio). A
        different answer from last time means none of them are."""
        if stamp != self._stamp:
            self.clear()
            self._stamp = stamp

    def clear(self) -> None:
        self._bands.clear()
        self._bytes = 0

    def get(self, page: int, band: int) -> Optional[QPixmap]:
        pm = self._bands.get((page, band))
        if pm is not None:
            self._bands.move_to_end((page, band))
        return pm

    def drop(self, page) -> None:
        """Forget one page's bands: it has to be drawn again."""
        for key in [k for k in self._bands if k[0] == page]:
            pm = self._bands.pop(key)
            self._bytes -= pm.width() * pm.height() * 4

    def __contains__(self, key: tuple) -> bool:
        return key in self._bands

    def put(self, page: int, band: int, pm: QPixmap) -> None:
        self.renders += 1
        old = self._bands.pop((page, band), None)
        if old is not None:
            self._bytes -= old.width() * old.height() * 4
        self._bands[(page, band)] = pm
        self._bytes += pm.width() * pm.height() * 4
        while self._bytes > self._budget and len(self._bands) > 1:
            _key, gone = self._bands.popitem(last=False)
            self._bytes -= gone.width() * gone.height() * 4


class _Decode(QRunnable):
    def __init__(self, loader: "ImageLoader", src: str, path: str) -> None:
        super().__init__()
        self._loader, self._src, self._path = loader, src, path

    def run(self) -> None:
        img = QImage(self._path)
        # In the format a QPixmap holds, so that turning it into one on the
        # UI thread is a hand-over and not another pass over every pixel.
        if not img.isNull():
            img = img.convertToFormat(
                QImage.Format_ARGB32_Premultiplied if img.hasAlphaChannel()
                else QImage.Format_RGB32)
        try:
            self._loader.loaded.emit(self._src, img)
        except RuntimeError:
            pass                    # the canvas went away first


class ImageLoader(QObject):
    """Decodes page backgrounds off the UI thread.

    A 4K slide takes about a tenth of a second to decode. Done when the page
    came into view that was six dropped frames at every slide boundary."""

    loaded = Signal(str, QImage)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._pool = QThreadPool(self)
        # One at a time, and it is the disk and one core, not the board's
        # whole processor, while somebody is scrolling.
        self._pool.setMaxThreadCount(1)
        self._busy: set = set()
        self.loaded.connect(lambda src, _img: self._busy.discard(src))

    def busy(self, src: str) -> bool:
        return src in self._busy

    def request(self, src: str, path: str) -> None:
        if src not in self._busy:
            self._busy.add(src)
            self._pool.start(_Decode(self, src, path))
