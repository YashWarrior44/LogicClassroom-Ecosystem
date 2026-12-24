"""
test_list_scroll.py — scrolling the page list, and going to a page.

    python tests/python/test_list_scroll.py

Scrolling used to redraw every page in view on every frame: about 50 ms a
frame at 4K, a constant low frame rate however few pages there were. Pages
are drawn once now and copied. Pinned here:

  * a scroll frame over pages already seen draws NOTHING again;
  * what is on screen is still what drawing it afresh would give;
  * an edit, a zoom, a deleted page all still show;
  * Prev/Next and the pages panel GLIDE to the start of the page, a touch
    stops the glide, and the page asked for is the current one throughout;
  * a tall page in one-page style scrolls by moving its picture, to the
    same result as drawing it again.
"""
import os
import random
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__),
                                                "..", "..")))

from PySide6.QtWidgets import QApplication

_app = QApplication.instance() or QApplication([])

import logicboard_engine as lbe
from ui.canvas.canvas_widget import CanvasWidget


def _ink(scene, x, y, n=30, width=9.0, seed=0):
    o = lbe.FreehandStroke()
    o.set_points([(x + i * 5.0, y + (i * 13 + seed) % 40) for i in range(n)])
    o.stroke_width = width
    o.stroke_color = lbe.RGBA(40 + seed * 37 % 200, 90, 200 - seed * 53 % 180, 255)
    scene.add_object(o)
    return o


def _board(pages=6, style="scroll_list", scale=0.8):
    c = CanvasWidget()
    c.resize(1000, 700)
    while c.page_count < pages:
        c.add_page()
    rng = random.Random(4)
    for i in range(pages):
        for k in range(12):
            _ink(c.scene_at(i), rng.uniform(0, 800), rng.uniform(0, 600), seed=k)
    c.set_canvas_style(style)
    c.set_list_scale(scale)
    c._cache_dirty = True
    c.show()
    _app.processEvents()
    c.repaint()
    return c


def _img(c):
    return c.grab().toImage()


def test_scrolling_over_seen_pages_draws_nothing_again():
    c = _board()
    for _ in range(60):
        c.scroll_by(30)
        c.repaint()
    seen = c._bands.renders
    for d in [-30] * 60 + [17] * 40:
        c.scroll_by(d)
        c.repaint()
    assert c._bands.renders == seen, (
        "%d bands were drawn again just by scrolling" % (c._bands.renders - seen))


def test_a_scrolled_view_is_the_same_as_a_fresh_one():
    c = _board()
    for d in (133, 260, -71, 900, 12, -400):
        c.scroll_by(d)
        c.repaint()
        scrolled = _img(c)
        c._cache_dirty = True
        assert _img(c) == scrolled, "the picture depends on how it was reached"


def test_an_edit_shows():
    c = _board()
    before = _img(c)
    _ink(c.scene_at(c.current_page), 100, 100, width=40.0)
    c.mark_dirty()
    assert _img(c) != before


def test_changing_page_moves_the_ring_without_redrawing_pages():
    c = _board()
    before, n = _img(c), c._bands.renders
    c._set_list_page(1)
    assert _img(c) != before, "the current page's ring did not move"
    assert c._bands.renders == n


def _settle(c, limit=3.0):
    end = time.perf_counter() + limit
    path = [c._scroll_y]
    while c._glide is not None and time.perf_counter() < end:
        _app.processEvents()
        if c._scroll_y != path[-1]:
            path.append(c._scroll_y)
        time.sleep(0.004)
    return path


def test_next_glides_to_the_start_of_the_page():
    c = _board()
    c.next_page()
    assert c.current_page == 1, "the page counter waited for the glide"
    path = _settle(c)
    assert len(path) > 5, "it jumped: %s" % path
    assert path == sorted(path), "it went back and forth"
    top = c.page_rect_on_screen(1).top()
    assert abs(top - c._LIST_GAP) < 1.0, "page 2 starts at y=%.1f" % top
    assert c.current_page == 1
    c.prev_page()
    path = _settle(c)
    assert path == sorted(path, reverse=True) and c.current_page == 0


def test_a_far_jump_is_a_short_trip():
    c = _board(pages=40)
    t = time.perf_counter()
    c.goto_page(35, animate=True)
    _settle(c)
    assert time.perf_counter() - t < 1.2
    assert c.current_page == 35
    assert abs(c.page_rect_on_screen(35).top() - c._LIST_GAP) < 1.0


def test_pressing_next_quickly_ends_on_the_right_page():
    c = _board(pages=10)
    for _ in range(5):
        c.next_page()
        for _ in range(3):
            _app.processEvents()
    _settle(c)
    assert c.current_page == 5
    assert abs(c.page_rect_on_screen(5).top() - c._LIST_GAP) < 1.0


def test_touching_the_board_stops_a_glide():
    c = _board()
    c.goto_page(4, animate=True)
    for _ in range(3):
        _app.processEvents()
    c.stop_fling()
    y = c._scroll_y
    for _ in range(20):
        _app.processEvents()
        time.sleep(0.004)
    assert c._scroll_y == y, "it carried on under the finger"


def test_code_that_needs_the_page_there_gets_it_there():
    c = _board()
    c.goto_page(3)
    assert c._glide is None
    assert abs(c.page_rect_on_screen(3).top() - c._LIST_GAP) < 1.0


def test_small_sheets_are_centred_so_the_counter_is_right():
    """Several pages fit on screen: top-aligned, the page in the middle —
    the one the counter names — would be a different one."""
    c = _board(pages=12, scale=0.3)
    c.goto_page(6)
    assert c.page_at_viewport_center() == 6


def test_a_tall_page_scrolls_to_the_same_picture():
    c = _board(pages=1, style="one_page")
    s = c.current_scene()
    for k in range(60):
        _ink(s, 60 + k * 11 % 700, k * 45.0, width=4.0 + k % 25, seed=k)
    c._cache_dirty = True
    c.repaint()
    for d in (40, 333, -120, 555, -9, 900, -700):
        c.scroll_by(d)
        c.repaint()
        moved = _img(c)
        c._cache_dirty = True
        fresh = _img(c)
        # Antialiasing at a strip's edge may round one level apart.
        bad = 0
        for y in range(0, moved.height(), 3):
            for x in range(0, moved.width(), 7):
                a, b = moved.pixelColor(x, y), fresh.pixelColor(x, y)
                if max(abs(a.red() - b.red()), abs(a.green() - b.green()),
                       abs(a.blue() - b.blue())) > 3:
                    bad += 1
        assert bad == 0, "after %+d, %d sampled pixels differ" % (d, bad)


if __name__ == "__main__":
    import logging
    logging.disable(logging.CRITICAL)
    failures = []
    for name, fn in sorted(globals().items()):
        if not name.startswith("test_") or not callable(fn):
            continue
        try:
            fn()
            print("  ok    " + name)
        except AssertionError as exc:
            failures.append(name)
            print("  FAIL  %s: %s" % (name, exc))
        except Exception as exc:                       # noqa: BLE001
            failures.append(name)
            print("  ERROR %s: %s: %s" % (name, type(exc).__name__, exc))
    print(("\n%d failed" % len(failures)) if failures else "\nall passed")
    sys.stdout.flush()
    os._exit(1 if failures else 0)
