"""
test_media_preview.py — the Media Manager's previews and default layouts.

    python tests/python/test_media_preview.py

  * a page is shown at the full width of its tile, whatever its shape: tall
    pages get tall tiles, and the tile's width is the same for all;
  * the list still knows where every tile is without asking the widgets;
  * a tall document defaults to filling the page, a wide one to fitting it,
    and a choice made for one kind is not forced on the other;
  * a deck imported when animations could be still shows finished slides.
"""
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__),
                                                "..", "..")))

from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

_app = QApplication.instance() or QApplication([])

from ui.panels.media_manager import (MediaActionsPanel, MediaPreviewView,
                                     load_scaled_pixmap)
from ui.util.media_library import MediaItem, MediaLibrary
from ui.util.scaling import UiScale


def _library(sizes, kind="pdf"):
    """A library holding one document whose pages have these sizes."""
    lib = MediaLibrary(Path(tempfile.mkdtemp()))
    it = MediaItem(type=kind, name="doc", cache_dir_relpath="temps/media/doc")
    d = lib.item_cache_dir(it)
    d.mkdir(parents=True)
    names = []
    for i, (w, h) in enumerate(sizes):
        im = QImage(w, h, QImage.Format_RGB32)
        im.fill(QColor(250, 250, 250))
        names.append("page_%03d.png" % (i + 1))
        im.save(str(d / names[-1]))
    it.preview_count = len(names)
    if kind == "pdf":
        it.page_files = names
    else:
        it.step_files = [[n] for n in names]
    lib._loaded = True
    lib._items.append(it)
    return lib, it


def _view(lib, it, size=(620, 700)):
    v = MediaPreviewView(lib)
    v.resize(*size)
    v.show()
    _app.processEvents()
    v.set_item(it)
    for _ in range(60):
        _app.processEvents()
        time.sleep(0.002)
    return v


def test_every_page_fills_the_width_of_its_tile():
    lib, it = _library([(600, 850), (1600, 900), (800, 800)])
    v = _view(lib, it)
    assert len({t.width() for t in v._tiles}) == 1, "the card width changed"
    for t, (w, h) in zip(v._tiles, ((600, 850), (1600, 900), (800, 800))):
        room = t.iconSize()
        assert abs(room.height() / room.width() - h / w) < 0.01, (
            "a %dx%d page gets %dx%d" % (w, h, room.width(), room.height()))
        assert room.width() == t.width() - UiScale.px(20)


def test_the_list_knows_where_mixed_tiles_are():
    lib, it = _library([(600, 850), (1600, 900)] * 10)
    v = _view(lib, it)
    assert [t.y() for t in v._tiles] == v._tops[:len(v._tiles)]
    assert len(v._tiles) == 20
    loaded = [t.is_loaded() for t in v._tiles]
    assert loaded[0] and not loaded[-1], "all twenty were decoded on opening"
    bar = v.verticalScrollBar()
    bar.setValue(bar.maximum())
    for _ in range(40):
        _app.processEvents()
        time.sleep(0.002)
    assert v._tiles[-1].is_loaded()


def test_a_tall_photo_is_not_shrunk_to_a_sliver():
    lib = MediaLibrary(Path(tempfile.mkdtemp()))
    lib.imports_dir.mkdir(parents=True)
    im = QImage(1500, 2600, QImage.Format_RGB32)
    im.fill(QColor(90, 140, 220))
    im.save(str(lib.imports_dir / "p.png"))
    wide = QImage(2600, 1500, QImage.Format_RGB32)
    wide.fill(QColor(90, 140, 220))
    wide.save(str(lib.imports_dir / "w.png"))
    from PySide6.QtWidgets import QLabel
    got = []
    for n in ("p.png", "w.png"):
        v = _view(lib, MediaItem(type="image", name=n, preview_count=1,
                                 original_relpath="imports/" + n))
        got.append(max(l.width() for l in v.findChildren(QLabel)
                       if l.pixmap() and not l.pixmap().isNull()))
    assert got[0] == got[1], "tall photo %d px wide, wide photo %d" % tuple(got)


def _actions(sizes, kind="pdf"):
    lib, it = _library(sizes, kind)
    p = MediaActionsPanel(library=lib)
    p.set_item(it)
    return p


def test_the_default_layout_follows_the_shape_of_the_document():
    MediaActionsPanel._session_layouts = {True: None, False: None}
    assert _actions([(600, 850)]).layout_mode == "auto"
    assert _actions([(1600, 900)]).layout_mode == "fit"
    assert _actions([(600, 850)], "ppt").layout_mode == "auto"
    assert _actions([(1600, 900)], "ppt").layout_mode == "fit"


def test_a_choice_sticks_for_that_kind_and_leaves_the_other_alone():
    MediaActionsPanel._session_layouts = {True: None, False: None}
    _actions([(1600, 900)])._on_layout_mode_picked("stretch")
    assert _actions([(1280, 720)]).layout_mode == "stretch"
    assert _actions([(600, 850)]).layout_mode == "auto"
    MediaActionsPanel._session_layouts = {True: None, False: None}


def test_an_old_animated_deck_shows_its_finished_slides():
    lib, it = _library([(160, 90)] * 3, "ppt")
    it.step_files = [["page_001.png", "page_002.png", "page_003.png"]]
    it.preview_count = 1
    assert lib.slide_path(it, 0).name == "page_003.png"
    assert lib.slide_path(it, 1) is None
    again = MediaItem(**it.to_dict())
    assert again.step_files == it.step_files


def test_nothing_offers_or_makes_animations_any_more():
    import inspect
    import ui.util.input_calibration as ic
    import ui.util.ppt_renderer as pr
    from ui.panels.settings_panel import SettingsPanel
    assert "with_animations" not in inspect.signature(pr.render_ppt).parameters
    assert "ppt_animations" not in inspect.signature(SettingsPanel.__init__).parameters
    assert "ppt_animations" not in ic.InputCalibration(
        Path(tempfile.mkdtemp()) / "s.json").to_dict()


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
