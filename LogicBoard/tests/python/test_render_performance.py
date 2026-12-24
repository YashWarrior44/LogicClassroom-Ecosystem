"""
test_render_performance.py — decoded pictures stay inside a memory budget,
and importing a very large deck says so first.

    python tests/python/test_render_performance.py
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__),
                                                "..", "..")))

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QPixmap, QColor

_app = QApplication.instance() or QApplication([])

from ui.util.pixmap_cache import PixmapCache, default_budget_bytes

MB = 1024 * 1024


# ── the pixmap cache is bounded ─────────────────────────────────────────────

def _pixmap(mb):
    """A pixmap of roughly ``mb`` megabytes."""
    px = int((mb * MB / 4) ** 0.5)
    pm = QPixmap(px, px)
    pm.fill(QColor("white"))
    return pm


def test_the_cache_stays_inside_its_budget():
    """THE regression. It used to be a plain dict that nothing removed
    anything from: 8.3 MB per A4 page at 150 dpi, and the process's working
    set tracked it exactly — 75 MB with a board open, 275 MB after
    twenty-four pages."""
    cache = PixmapCache(budget_bytes=40 * MB)
    for i in range(30):
        cache["page_%d" % i] = _pixmap(8)
    assert cache.total_bytes <= 40 * MB, \
        "cache holds %.0f MB against a 40 MB budget" % (cache.total_bytes / MB)
    assert cache.evictions > 0, "nothing was ever evicted"


def test_it_keeps_what_was_used_most_recently():
    """A teacher moving through a document needs the pages around them, not
    the ones they started on."""
    cache = PixmapCache(budget_bytes=25 * MB)
    for i in range(5):
        cache["p%d" % i] = _pixmap(8)
    # Touch the oldest survivor so it is no longer the oldest.
    live = [k for k in list(cache.keys())]
    cache[live[0]]
    cache["new"] = _pixmap(8)
    assert live[0] in cache, "the most recently used entry was evicted"


def test_an_image_larger_than_the_whole_budget_is_still_returned():
    """A page that cannot be cached must still be drawable."""
    cache = PixmapCache(budget_bytes=4 * MB)
    big = _pixmap(20)
    cache["huge"] = big
    assert "huge" in cache, "an oversized page was dropped before it was drawn"
    got = cache["huge"]
    assert got.width() == big.width()


def test_the_oversized_image_does_not_stay_forever():
    cache = PixmapCache(budget_bytes=4 * MB)
    cache["huge"] = _pixmap(20)
    for i in range(6):
        cache["small_%d" % i] = _pixmap(1)
    assert "huge" not in cache, \
        "the oversized page is still resident after six others were cached"


def test_the_budget_is_a_share_of_the_machine_not_a_constant():
    """512 MB is most of a 2 GB classroom laptop and a rounding error on a
    32 GB desk machine."""
    budget = default_budget_bytes()
    assert 192 * MB <= budget <= 640 * MB, \
        "budget is %.0f MB, outside the sane band" % (budget / MB)


def test_the_canvas_uses_the_bounded_cache():
    import ui.canvas.canvas_widget as cw
    from ui.canvas.canvas_widget import CanvasWidget
    c = CanvasWidget()
    assert isinstance(c._pixmap_cache, PixmapCache), \
        "the canvas is back on a plain dict"


def test_clearing_the_cache_does_not_replace_it_with_a_dict():
    """main_window resets it when a board opens. Rebinding a ``{}`` there
    would silently remove the bound."""
    import inspect
    import ui.main_window as mw
    src = inspect.getsource(mw.MainWindow)
    assert "_pixmap_cache = {}" not in src, \
        "somewhere in main_window the cache is rebound to a plain dict"


# ── the warning ─────────────────────────────────────────────────────────────

def _deck(slides):
    import zipfile
    f = Path(tempfile.mkdtemp()) / "deck.pptx"
    with zipfile.ZipFile(f, "w") as z:
        for i in range(slides):
            z.writestr("ppt/slides/slide%d.xml" % (i + 1), "<x/>")
    return f


def _asked(slides, answer):
    """(whether the import goes ahead, what was asked)."""
    from ui.util.import_progress import confirm_large_deck
    import ui.panels.aero_alert as aa
    real, seen = aa.AeroAlert.question, []
    aa.AeroAlert.question = staticmethod(
        lambda parent, title, body, *a, **k: seen.append(body) or answer(aa))
    try:
        src = _deck(slides)
        return confirm_large_deck(None, src), seen
    finally:
        aa.AeroAlert.question = real


def test_an_ordinary_deck_is_not_warned_about():
    assert _asked(399, lambda aa: aa.AeroAlert.No) == (True, [])


def test_a_large_deck_is_warned_about_and_can_be_declined():
    went, seen = _asked(1200, lambda aa: aa.AeroAlert.No)
    assert went is False and "1,200" in seen[0] and "deck.pptx" in seen[0]
    assert _asked(400, lambda aa: aa.AeroAlert.Yes)[0] is True


def test_a_file_that_is_no_deck_counts_as_none():
    from ui.util.ppt_renderer import count_ppt_slides
    bad = Path(tempfile.mkdtemp()) / "old.ppt"
    bad.write_bytes(b"not a zip")
    assert count_ppt_slides(bad) == 0


if __name__ == "__main__":
    import logging
    logging.disable(logging.ERROR)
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
    sys.exit(1 if failures else 0)
