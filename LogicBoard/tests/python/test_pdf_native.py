"""
test_pdf_native.py — PDF pages are drawn from the PDF.

    python tests/python/test_pdf_native.py

A page of a PDF on a board is a reference to it (imports/a.pdf#page=3), drawn
at the size it is shown by a process of its own. What has to hold:

  * nothing is rendered or written at import, whatever the length;
  * what is on screen is the page, pixel-sharp at that size, in both views,
    as a background, as an object and in the previews;
  * the board never waits on a heavy page, and survives a deadly one;
  * boards that still hold the old WEBP pages open and look as they did.
"""
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.path.isdir("C:/Windows/Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.abspath(os.path.join(HERE, "..", "..")), HERE]

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

_app = QApplication.instance() or QApplication([])

from pdf_samples import COLOURS, make_pdf
from ui.util import pdf_pages
from ui.util.media_library import MediaItem, MediaLibrary

A4 = (595, 842)
WIDE = (960, 540)


def _tmp() -> Path:
    return Path(tempfile.mkdtemp(prefix="lb_pdf_"))


def _until(what, limit=8.0) -> bool:
    end = time.time() + limit
    while time.time() < end:
        _app.processEvents()
        if what():
            return True
        time.sleep(0.002)
    return False


def _window(sizes, fit="auto", style="one_page"):
    """A window whose board is this PDF, page for page."""
    from ui.main_window import MainWindow
    w = MainWindow()
    w.resize(1200, 800)
    w.show()
    lib = w._media_library()
    item = lib.import_file(make_pdf(_tmp() / "book.pdf", sizes))
    w._canvas.set_canvas_style(style)
    w._media_set_whole_background(item.id, fit)
    w._canvas.goto_page(0)
    return w, item


def _drawn(c):
    """Nothing asked for is still missing, and it has been painted."""
    def settled():
        c.grab()                # may ask for another size of the same page
        return not c._pdf_wanted
    return _until(settled)


def _near(a, b, tol=6):
    a, b = QColor(a), QColor(b)
    return all(abs(x - y) <= tol for x, y in zip(a.getRgb()[:3], b.getRgb()[:3]))


# ── references ──────────────────────────────────────────────────────────────

def test_a_reference_names_a_file_and_a_page():
    r = pdf_pages.page_ref("imports/a #page=2 b.pdf", 11)
    assert r == "imports/a #page=2 b.pdf#page=12"
    assert pdf_pages.split_ref(r) == ("imports/a #page=2 b.pdf", 11)
    assert pdf_pages.split_ref("imports/photo.png") is None
    assert pdf_pages.split_ref("imports/a.pdf") is None
    assert pdf_pages.file_of(r) == "imports/a #page=2 b.pdf"
    assert pdf_pages.file_of("imports/photo.png") == "imports/photo.png"


def test_unreadable_files_have_no_pages():
    d = _tmp()
    (d / "bad.pdf").write_bytes(b"this is not a pdf")
    assert pdf_pages.count_pdf_pages(d / "bad.pdf") == 0
    assert pdf_pages.count_pdf_pages(d / "missing.pdf") == 0


# ── import ──────────────────────────────────────────────────────────────────

def test_importing_copies_the_file_and_makes_nothing_else():
    d = _tmp()
    src = make_pdf(d / "long.pdf", [A4] * 300)
    lib = MediaLibrary(d / "board")
    before = pdf_pages.service().drawn
    t = time.perf_counter()
    item = lib.import_file(src)
    took = time.perf_counter() - t
    assert item.preview_count == 300 and not item.needs_render
    assert took < 3.0, "importing 300 pages took %.1f s" % took
    assert pdf_pages.service().drawn == before, "pages were drawn at import"
    files = [p for p in (d / "board").rglob("*") if p.is_file()]
    assert {p.name for p in files} == {"long.pdf", "library.json"}, files
    assert item.size_bytes == src.stat().st_size
    # And it comes back from the board's own list of media.
    again = MediaLibrary(d / "board").get(item.id)
    assert len(lib.preview_paths(again)) == 300
    assert pdf_pages.split_ref(lib.page_path(again, 299))[1] == 299
    assert lib.page_path(again, 300) is None


def test_the_original_can_be_deleted_while_its_pages_are_in_use():
    w, item = _window([A4] * 3)
    assert _drawn(w._canvas)
    f = w._media_library().absolute_path(item.original_relpath)
    assert w._media_library().delete(item.id)
    assert not f.exists(), "the PDF is held open"


def test_a_long_book_goes_onto_the_board_without_a_wait():
    for style in ("one_page", "scroll_list"):
        t = time.perf_counter()
        w, _item = _window([WIDE] * 600, style=style)
        took = time.perf_counter() - t
        assert w._canvas.page_count == 600
        assert took < 8.0, "%s: 600 pages took %.1f s" % (style, took)
        assert w._canvas.scene_at(599).bg_image.endswith("#page=600")
        w._canvas.stack_at(599).undo(w._canvas.scene_at(599))
        assert not w._canvas.scene_at(599).has_bg_image


# ── on the board ────────────────────────────────────────────────────────────

def test_each_board_page_shows_its_own_pdf_page():
    for style in ("one_page", "scroll_list"):
        w, _item = _window([WIDE, A4, WIDE], style=style)
        c = w._canvas
        for i in range(3):
            c.goto_page(i)
            assert _drawn(c), (style, i, c._pdf_wanted)
            c.stop_fling()
            img = c.grab().toImage()
            if style == "scroll_list":
                r = c.page_rect_on_screen(i)
                at = (r.x() + r.width() * .2, max(r.y(), 0) + 40)
            else:
                at = (c.width() * .2, 60)
            assert _near(img.pixelColor(int(at[0]), int(at[1])), COLOURS[i]), \
                (style, i, img.pixelColor(int(at[0]), int(at[1])).name())


def test_the_picture_is_made_at_the_size_it_is_shown():
    """One pixel of the page to one of the screen, so nothing is resampled."""
    w, item = _window([A4])
    c = w._canvas
    assert _drawn(c)
    src = c.scene_at(0).bg_image
    dest = c._bg_dest_rect(c.scene_at(0))
    want = round(dest.width() * c._view_scale * c.devicePixelRatioF())
    assert c._pdf_have[src] == {want}, (c._pdf_have, want)
    # The list shows it smaller: drawn again for that, not shrunk.
    c.set_canvas_style("scroll_list")
    c.set_list_scale(0.5)
    assert _drawn(c)
    want = round(dest.width() * 0.5 * c.devicePixelRatioF())
    assert want in c._pdf_have[src], (c._pdf_have, want)


def test_turning_to_the_next_page_is_already_drawn():
    w, _item = _window([WIDE] * 4)
    c = w._canvas
    assert _drawn(c)
    nxt = c.scene_at(1).bg_image
    assert _until(lambda: c._pdf_have.get(nxt)), "the next page was not fetched"
    c.next_page()
    img = c.grab().toImage()
    assert _near(img.pixelColor(100, 60), COLOURS[1])
    assert nxt not in c._pdf_wanted


def test_a_page_as_an_object_is_sharp_and_settles():
    w, item = _window([A4, A4])
    c, lib = w._canvas, w._media_library()
    p = lib.page_path(item, 1)
    rel = w._relpath_from_board(p)
    assert rel == item.original_relpath + "#page=2"
    w._add_image_object(rel, p)
    o = c.scene_at(0).object_at(c.scene_at(0).object_count - 1)
    assert abs(o.size.y / o.size.x - A4[1] / A4[0]) < 0.01, "wrong shape"
    assert _drawn(c)
    assert max(c._pdf_have[rel]) >= o.size.x * c._view_scale, "it is upscaled"
    # The same page at two sizes: both are had, and it stops there.
    w._add_image_object(rel, p, size=(o.size.x / 3, o.size.y / 3), origin=(5, 5))
    c.invalidate_cache()
    assert _drawn(c)
    s = pdf_pages.service()         # the page after this one is fetched too
    assert _until(lambda: not s._queue and s._now is None)
    n = s.drawn
    for _ in range(5):
        c.invalidate_cache()
        c.grab()
        _app.processEvents()
    assert pdf_pages.service().drawn == n, "it keeps drawing the same page"


def test_more_pages_in_view_than_the_queue_holds_all_arrive():
    """Asked for once and left alone: only the board's own repaints."""
    w, _item = _window([WIDE] * 40, style="scroll_list")
    c = w._canvas
    s = pdf_pages.service()
    real, s.QUEUE = s.QUEUE, 2
    try:
        c.set_list_scale(0.12)
        c.clear_media_caches()
        c.invalidate_cache()
        c.update()

        def seen():
            return [i for i, r in c.page_layout()
                    if r.bottom() < c._scroll_y + c.height()
                    and r.top() > c._scroll_y]
        assert len(seen()) > 5, seen()
        assert _until(lambda: all(c._pdf_have.get(c.scene_at(i).bg_image)
                                  for i in seen()))
    finally:
        s.QUEUE = real


def test_a_heavy_page_does_not_hold_up_the_board():
    w, _item = _window([A4] * 3, style="scroll_list")
    c = w._canvas
    assert _drawn(c)
    s = pdf_pages.service()
    real = s._ask

    def slow(job):
        time.sleep(0.6)
        return real(job)
    s._ask = slow
    try:
        c.clear_media_caches()
        c.invalidate_cache()
        t = time.perf_counter()
        c.grab()
        took = time.perf_counter() - t
        assert took < 0.3, "a paint waited %.2f s for a page" % took
        assert c._pdf_wanted, "nothing was missing: the test tests nothing"
        assert _drawn(c), "the page never arrived"
    finally:
        s._ask = real
    r = c.page_rect_on_screen(0)
    px = c.grab().toImage().pixelColor(int(r.x() + 60), int(max(r.y(), 0) + 60))
    assert _near(px, COLOURS[0]), px.name()


def test_it_carries_on_when_the_drawing_process_dies():
    w, _item = _window([WIDE] * 3)
    c = w._canvas
    assert _drawn(c)
    s = pdf_pages.service()
    time.sleep(1.0)                 # past "keeps dying as soon as it starts"
    s._proc.kill()
    s._proc.wait()
    c.clear_media_caches()
    c.goto_page(2)
    assert _drawn(c)
    assert not s._no_process
    assert _near(c.grab().toImage().pixelColor(100, 60), COLOURS[2])


def test_pages_are_still_drawn_where_no_process_can_be_started():
    s = pdf_pages.PdfService()
    s._no_process = True
    f = make_pdf(_tmp() / "a.pdf", [WIDE])
    img = s.picture("k", f, 0, 320, 180, 8000)
    assert img.width() == 320 and _near(img.pixelColor(20, 20), COLOURS[0])
    s.close()


# ── previews ────────────────────────────────────────────────────────────────

def test_the_media_manager_shows_every_page_in_its_shape():
    from ui.panels.media_manager import MediaPreviewView
    d = _tmp()
    lib = MediaLibrary(d / "board")
    item = lib.import_file(make_pdf(d / "mix.pdf", [A4, WIDE, A4]))
    v = MediaPreviewView(lib)
    v.resize(620, 3000)
    v.show()
    v.set_item(item)
    assert _until(lambda: len(v._tiles) == 3
                  and all(t.is_loaded() for t in v._tiles))
    assert v._heights[0] > v._heights[1] * 1.8
    for i, t in enumerate(v._tiles):
        img = t.icon().pixmap(t.iconSize()).toImage()
        assert _near(img.pixelColor(img.width() // 5, img.height() // 5),
                     COLOURS[i]), i


def test_page_previews_are_only_kept_once_they_are_complete():
    w, _item = _window([WIDE] * 3)
    c, mgr = w._canvas, w._thumb_manager
    s = pdf_pages.service()
    real = s._ask

    def slow(job):
        time.sleep(0.25)
        return real(job)
    c.clear_media_caches()
    s._ask = slow
    try:
        mgr.invalidate([2])
        mgr.get_thumbnail(2)
        assert not mgr._disk_path(2).exists(), "a blank preview was saved"
        assert _until(lambda: mgr.is_dirty(2)), "nothing asks for it again"
    finally:
        s._ask = real
    pm = mgr.get_thumbnail(2)
    assert _near(pm.toImage().pixelColor(20, 20), COLOURS[2])
    assert mgr._disk_path(2).exists()


# ── the board's own life ────────────────────────────────────────────────────

def test_a_saved_board_opens_with_its_pages():
    d = _tmp()
    w, item = _window([A4, WIDE])
    c = w._canvas
    refs = [c.scene_at(i).bg_image for i in range(2)]
    w._do_save(d / "Book.lb", silent=True)
    w._new_board()
    w._open_board(d / "Book.lb")
    assert [c.scene_at(i).bg_image for i in range(2)] == refs
    c.goto_page(1)
    assert _drawn(c)
    assert _near(c.grab().toImage().pixelColor(100, 60), COLOURS[1])
    it = w._media_library().get(item.id)
    assert w._count_media_usages(it) == (0, 2)
    assert w._media_library().describe_background(refs[1]) == {
        "title": "PDF Page 2", "detail": it.name}


def _old_item(lib, kind="pdf", n=2):
    """As version 3.1.4 left it: a picture a page."""
    d = lib.cache_root / "old"
    d.mkdir(parents=True)
    lib.imports_dir.mkdir(parents=True, exist_ok=True)
    make_pdf(lib.imports_dir / "old.pdf", [WIDE] * n)
    names = [("page_%03d.webp" if kind == "pdf" else
              "slide_%03d_anim_000.webp") % (i + 1) for i in range(n)]
    for i, name in enumerate(names):
        im = QImage(960, 540, QImage.Format_RGB32)
        im.fill(QColor(COLOURS[i]))
        assert im.save(str(d / name))
    it = MediaItem(type=kind, name="old", original_relpath="imports/old.pdf",
                   cache_dir_relpath="temps/media/old", preview_count=n,
                   cache_format="webp",
                   **({"page_files": names} if kind == "pdf"
                      else {"step_files": [[x] for x in names]}))
    lib.items()
    lib._items.append(it)
    lib.save()
    return it


def test_an_old_board_keeps_its_pictures_and_still_works():
    from ui.main_window import MainWindow
    for kind in ("pdf", "ppt"):
        w = MainWindow()
        w.resize(1200, 800)
        w._canvas.set_canvas_style("one_page")  # not whatever was saved
        lib = w._media_library()
        it = _old_item(lib, kind)
        w._media_set_whole_background(it.id, "auto")
        c = w._canvas
        assert it.preview_count == 2 and not it.pdf_relpath
        assert [c.scene_at(i).bg_image.endswith(".webp") for i in range(2)] \
            == [True, True]
        c.goto_page(1)
        assert _near(c.grab().toImage().pixelColor(100, 60), COLOURS[1], 12)


def test_pages_on_old_pictures_follow_when_the_pdf_replaces_them():
    from ui.main_window import MainWindow
    w = MainWindow()
    w.resize(1200, 800)
    w._canvas.set_canvas_style("one_page")
    lib = w._media_library()
    it = _old_item(lib)
    w._media_set_whole_background(it.id, "auto")
    c = w._canvas
    old = c.scene_at(1).bg_image
    assert lib.regenerate_cache(it.id, force=True)
    assert it.pdf_relpath == "imports/old.pdf"
    for f in lib.item_cache_dir(it).glob("*.webp"):
        f.unlink()
    c.clear_media_caches()
    c.invalidate_cache()
    c.goto_page(1)
    assert c.scene_at(1).bg_image == old, "the board itself was rewritten"
    assert _drawn(c)
    px = c.grab().toImage().pixelColor(100, 60)
    assert _near(px, COLOURS[1]), px.name()


def test_a_reopened_deck_still_turns_its_slides():
    import logicboard_engine as lbe
    from ui.main_window import MainWindow
    w = MainWindow()
    lib = w._media_library()
    lib.items()
    cache = lib.cache_root / "deck"
    cache.mkdir(parents=True)
    make_pdf(cache / "slides.pdf", [WIDE] * 3)
    it = MediaItem(type="ppt", name="deck.pptx",
                   original_relpath="imports/deck.pptx",
                   cache_dir_relpath="temps/media/deck")
    lib._use_pdf(it, "temps/media/deck/slides.pdf", 3)
    lib._items.append(it)
    w._add_ppt_object_from_item(it, start_slide=1)
    o = w._canvas.scene_at(0).object_at(0)
    assert o.src == "temps/media/deck/slides.pdf#page=2", o.src
    w._ppt_to_item.clear()                  # what reopening the board does
    o = w._canvas.scene_at(0).find_mut(o.id)
    assert w._resolve_ppt_item(o) is it
    o.current_slide = 2
    w._sync_ppt_src(o)
    assert o.src.endswith("#page=3")
    del lbe


if __name__ == "__main__":
    import logging
    logging.disable(logging.CRITICAL)
    failures = []
    for name, fn in sorted(globals().items()):
        if not name.startswith("test_") or not callable(fn):
            continue
        try:
            fn()
            print("  ok    " + name, flush=True)
        except AssertionError as exc:
            failures.append(name)
            print("  FAIL  %s: %s" % (name, exc), flush=True)
        except Exception as exc:                       # noqa: BLE001
            failures.append(name)
            print("  ERROR %s: %s: %s" % (name, type(exc).__name__, exc), flush=True)
    pdf_pages.service().close()
    print(("\n%d failed" % len(failures)) if failures else "\nall passed")
    sys.stdout.flush()
    os._exit(1 if failures else 0)
