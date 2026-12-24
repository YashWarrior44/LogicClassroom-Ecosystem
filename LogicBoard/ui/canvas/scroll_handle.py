"""
scroll_handle.py — the tab on the right wall that scrolls the board.

    ▲      A half-round tab of one fixed size, as in the PDF apps on every
    ▼      phone. Drag it to go anywhere on the board; tap its upper or lower
           half to go up or down a screen.

It is there whenever there is anything to scroll. It replaced an ordinary
scroll bar, whose thin grey handle got shorter with every page until, on a
long board, there was nothing to hold — and which nobody took for something
to hold in the first place.

It takes fingers and pens ITSELF. The canvas it sits on takes touch for
writing, and Qt hands a touch that a child does not want to its parent: with
only mouse handling here, a finger on the tab would draw on the page under it.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QBrush, QLinearGradient, QPainter,
                           QPainterPath, QPen)
from PySide6.QtWidgets import QAbstractSlider

from ui.theme.theme_manager import theme_mgr
from ui.util.scaling import UiScale

__all__ = ["ScrollHandle"]

# Design px. A fingertip on a board is about 50 px across.
_W, _H = 48, 78
_TOP = 12               # the gap left above it at the top of its travel
_SLOP = 6               # moved less than this, a press was a tap


class ScrollHandle(QAbstractSlider):
    """``value`` is the scroll offset in pixels, as on a scroll bar."""

    #: Tapped: -1 on the upper half, +1 on the lower.
    tapped = Signal(int)

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setOrientation(Qt.Vertical)
        self.setAttribute(Qt.WA_AcceptTouchEvents, True)
        self.setCursor(Qt.PointingHandCursor)
        # The canvas needs the keyboard for its tools.
        self.setFocusPolicy(Qt.NoFocus)
        self._bottom = 0            # covered by the toolbar
        self._finger = None         # the touch point holding it
        self._from = None           # where in the parent it was pressed
        self._grab = 0.0            # how far below the tab's top edge
        self._moved = False
        self.setFixedSize(UiScale.px(_W), UiScale.px(_H))

    # ── where it is ───────────────────────────────────────────────────────
    def place(self, bottom_inset: float) -> None:
        """Against the right wall, as far down as the view is."""
        self._bottom = int(bottom_inset)
        span = max(1, self.maximum() - self.minimum())
        at = (self.value() - self.minimum()) / span
        self.move(self.parentWidget().width() - self.width(),
                  int(round(self._top() + at * self._room())))

    def _top(self) -> int:
        return UiScale.px(_TOP)

    def _room(self) -> int:
        """How far it travels: down to the toolbar, never underneath it."""
        return max(1, self.parentWidget().height() - self._bottom
                   - self._top() - self.height())

    # ── being held: one path for finger, pen and mouse ────────────────────
    def _press(self, at: QPointF) -> None:
        self._from, self._moved = at, False
        self._grab = at.y() - self.y()
        self.setSliderDown(True)
        self.update()

    def _drag(self, at: QPointF) -> None:
        if self._from is None:
            return
        if not self._moved:
            if abs(at.y() - self._from.y()) < UiScale.px(_SLOP):
                return
            self._moved = True
        part = (at.y() - self._grab - self._top()) / self._room()
        part = max(0.0, min(1.0, part))
        self.setValue(int(round(
            self.minimum() + part * (self.maximum() - self.minimum()))))

    def _release(self, tap: bool = True) -> None:
        if self._from is None:
            return
        up = self._from.y() - self.y() < self.height() / 2.0
        tap = tap and not self._moved
        self._from = None
        self.setSliderDown(False)
        self.update()
        if tap:
            self.tapped.emit(-1 if up else 1)

    def event(self, e) -> bool:
        kind = e.type()
        if kind in (QEvent.TouchBegin, QEvent.TouchUpdate, QEvent.TouchEnd):
            points = e.points()
            if kind == QEvent.TouchBegin and points:
                self._finger = points[0].id()
                self._press(self._up(points[0].position()))
            else:
                # Its own finger only: a hand resting on the board as well
                # must not pull it about.
                for p in points:
                    if p.id() == self._finger:
                        self._drag(self._up(p.position()))
                        if p.state().name == "Released":
                            self._finger = None
                            self._release()
                if kind == QEvent.TouchEnd:
                    self._finger = None
                    self._release()
            e.accept()
            return True
        if kind == QEvent.TouchCancel:
            self._finger = None
            self._release(tap=False)
            e.accept()
            return True
        return super().event(e)

    def _up(self, pos) -> QPointF:
        """In the parent: the tab moves under the finger that drags it."""
        return QPointF(self.mapToParent(pos))

    def tabletEvent(self, e) -> None:                   # noqa: N802
        if e.type() == QEvent.TabletPress:
            self._press(self._up(e.position()))
        elif e.type() == QEvent.TabletMove:
            self._drag(self._up(e.position()))
        elif e.type() == QEvent.TabletRelease:
            self._release()
        e.accept()

    def mousePressEvent(self, e) -> None:               # noqa: N802
        if e.button() == Qt.LeftButton:
            self._press(self._up(e.position()))
        e.accept()

    def mouseMoveEvent(self, e) -> None:                # noqa: N802
        self._drag(self._up(e.position()))
        e.accept()

    def mouseReleaseEvent(self, e) -> None:             # noqa: N802
        self._release()
        e.accept()

    def wheelEvent(self, e) -> None:                    # noqa: N802
        e.ignore()                  # the canvas's, wherever the pointer is

    # ── what it looks like ────────────────────────────────────────────────
    def paintEvent(self, _e) -> None:                   # noqa: N802
        """A toolbar button: the toolbar's surface with a button's sheen on
        it, and the arrows of Prev and Next. The accent, with white arrows,
        while held.

        The edge is stronger than the toolbar's own. Beside a page this lies
        on the grey desk, nearly its own colour, and it has to be noticed."""
        t, q = theme_mgr.tokens, theme_mgr.qcolor
        held = self.isSliderDown()
        w, h = float(self.width()), float(self.height())

        def fade(top, bottom, y0=0.0, y1=h):
            g = QLinearGradient(0.0, y0, 0.0, y1)
            g.setColorAt(0.0, q(top))
            g.setColorAt(1.0, q(bottom))
            return QBrush(g)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        # Round on the left, and running off the wall on the right.
        body = QPainterPath()
        r = min(w - 2.0, h / 2.0 - 1.0)
        body.addRoundedRect(QRectF(1.0, 1.0, w + r, h - 2.0), r, r)
        p.setPen(QPen(fade(t.handle_edge_top, t.handle_edge_bottom), 1.5))
        p.setBrush(q(t.accent) if held
                   else fade(t.surface_top, t.surface_bottom))
        p.drawPath(body)
        if not held:
            p.fillPath(body, fade(t.handle_sheen_top, t.handle_sheen_bottom))
        pen = QPen(QBrush(Qt.white) if held
                   else fade(t.handle_arrow_top, t.handle_arrow_bottom,
                             h * 0.27, h * 0.73),
                   max(2.0, w * 0.085))
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        cx, dx, dy = w * 0.55, w * 0.19, h * 0.105
        for mid, way in ((h * 0.33, -1.0), (h * 0.67, 1.0)):
            arrow = QPainterPath(QPointF(cx - dx, mid - way * dy / 2))
            arrow.lineTo(cx, mid + way * dy / 2)
            arrow.lineTo(cx + dx, mid - way * dy / 2)
            p.drawPath(arrow)
        p.end()
