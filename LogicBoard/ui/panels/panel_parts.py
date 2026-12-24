"""
panel_parts.py — the buttons the tool panels are made of.

    ToolTile    an icon and a name, as one group in the middle of the button
    Swatch      a colour dot, with a tick or a plus drawn in its exact centre

Both leave the button itself to the stylesheet and place what goes ON it by
hand. Qt's own text-under-icon layout pins the icon to the top and centres the
name in what is left, so on a tall button the two drift apart and neither is
in the middle; and a tick that is a letter sits where that letter's font says,
which is never quite the middle of a circle.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QIcon, QPainter,
                           QPen)
from PySide6.QtWidgets import (QPushButton, QStyle, QStyleOptionButton,
                               QStyleOptionToolButton, QStylePainter,
                               QToolButton)

from ui.theme.theme_manager import theme_mgr
from ui.util.icon_loader import tool_icon
from ui.util.scaling import UiScale

__all__ = ["ToolTile", "Swatch"]


class ToolTile(QToolButton):
    """``icon_px`` and ``font_px`` are design px. ``beside`` puts the name to
    the right of the icon, for a tile that is wide and low; all of those line
    up on the left, so a grid of them reads as columns."""

    def __init__(self, label: str, icon: str, *, icon_px: int = 32,
                 font_px: float = 10.5, beside: bool = False) -> None:
        super().__init__()
        self._icon_px, self._font_px, self._beside = icon_px, font_px, beside
        self._ink = theme_mgr.qcolor(theme_mgr.tokens.text_primary)
        self.setText(label)
        self.setIcon(tool_icon(icon, UiScale.px(icon_px),
                               theme_mgr.tokens.text_primary))
        self.setCursor(Qt.PointingHandCursor)

    def set_ink(self, token: str) -> None:
        """The name's colour. (The stylesheet's never reaches it.)"""
        self._ink = theme_mgr.qcolor(token)
        self.update()

    def caption_font(self) -> QFont:
        """As asked for, or as much smaller as it takes to show the whole
        name."""
        sc = UiScale.px
        room = self.width() - 2 * sc(5)
        if self._beside:
            room -= sc(self._icon_px) + 2 * sc(5)
        f = QFont(self.font())
        f.setWeight(QFont.Bold)
        px = float(sc(self._font_px))
        f.setPixelSize(max(1, round(px)))
        wide = QFontMetricsF(f).horizontalAdvance(self.text())
        if wide > room > 0:
            f.setPixelSize(max(6, int(px * room / wide)))
        return f

    def paintEvent(self, _e) -> None:                   # noqa: N802
        sc = UiScale.px
        opt = QStyleOptionToolButton()
        self.initStyleOption(opt)
        opt.text, opt.icon = "", QIcon()
        p = QStylePainter(self)
        p.drawComplexControl(QStyle.CC_ToolButton, opt)
        f = self.caption_font()
        p.setFont(f)
        fm = QFontMetricsF(f)
        # By the letters' own height, not the line's: a line keeps room for
        # accents nobody here uses, and centring that sits the group low.
        cap, side = fm.capHeight(), sc(self._icon_px)
        w, h = float(self.width()), float(self.height())
        if self._beside:
            x = sc(8)
            icon = QRectF(x, (h - side) / 2.0, side, side)
            text = QPointF(x + side + sc(6), (h + cap) / 2.0)
        else:
            gap = sc(8)
            top = (h - (side + gap + cap)) / 2.0
            icon = QRectF((w - side) / 2.0, top, side, side)
            text = QPointF((w - fm.horizontalAdvance(self.text())) / 2.0,
                           top + side + gap + cap)
        self.icon().paint(p, icon.toRect())
        p.setPen(self._ink)
        p.drawText(text, self.text())
        p.end()


class Swatch(QPushButton):
    """The text is the mark: "✓", "+" or nothing. It is drawn, not written."""

    def __init__(self, mark: str = "") -> None:
        super().__init__(mark)
        self._mark_ink = QColor(Qt.white)

    def set_mark(self, mark: str, token: str) -> None:
        self.setText(mark)
        self._mark_ink = theme_mgr.qcolor(token)
        self.update()

    def paintEvent(self, _e) -> None:                   # noqa: N802
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        mark, opt.text = opt.text, ""
        p = QStylePainter(self)
        p.drawControl(QStyle.CE_PushButton, opt)
        if not mark:
            return
        p.setRenderHint(QPainter.Antialiasing, True)
        s = min(self.width(), self.height())
        c = QPointF(self.width() / 2.0, self.height() / 2.0)
        pen = QPen(self._mark_ink, max(1.8, s * 0.085), Qt.SolidLine,
                   Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        if mark == "+":
            r = s * 0.17
            p.drawLine(c - QPointF(r, 0), c + QPointF(r, 0))
            p.drawLine(c - QPointF(0, r), c + QPointF(0, r))
        else:
            # Its box is centred: 0.36 wide, 0.26 high.
            p.drawPolyline([c + QPointF(-0.18, 0.01) * s,
                            c + QPointF(-0.05, 0.13) * s,
                            c + QPointF(0.18, -0.13) * s])
        p.end()
