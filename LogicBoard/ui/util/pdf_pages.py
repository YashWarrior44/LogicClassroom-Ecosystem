"""
pdf_pages.py — PDF pages, drawn from the PDF itself.

A page of a PDF is used like any other picture on a board: as a page's
background, as an object, as a preview. What the board stores for it is a
REFERENCE to the page, in the form PDF links have always had:

    imports/chapter 4.pdf#page=12

and whoever wants to show it asks for it at the size it is being shown. So a
page is as sharp as the screen at any size, importing a book is copying one
file, and the board is as big as the book and no bigger. (It used to be
turned into a 4K picture a page, up front: minutes for a long book, and
usually many times its size.)

PowerPoint decks arrive the same way. PowerPoint saves the deck as a PDF
once, and that PDF is the slides.

    page_ref(rel, i)       the reference to page i (from 0)
    split_ref(src)         (file, i), or None when src is not a reference
    page_sizes(path)       every page's (width, height), in points
    service()              draws pages, in another process: see PdfService

The drawing itself, and why it is a process, is in pdf_worker.py.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import List, Optional, Tuple

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

from ui.util.pdf_worker import HEAD, MAGIC, draw_page, open_document

logger = logging.getLogger(__name__)

__all__ = ["page_ref", "split_ref", "file_of", "resolve_alias", "note_pdf",
           "page_sizes", "pixel_size", "preview_image", "page_size",
           "count_pdf_pages", "service", "PdfService", "MAX_PIXELS"]

_REF = re.compile(r"^(.*\.pdf)#page=(\d+)$", re.IGNORECASE | re.DOTALL)

_OLD_PAGE = re.compile(r"^(.*)/(?:page|slide)_(\d+)(?:_anim_\d+)?\.webp$")
_NOTE = "pages.json"

#: The largest picture of one page. 4K across, and a long page down.
MAX_PIXELS = 48_000_000


# ── references ─────────────────────────────────────────────────────────────

def page_ref(rel, index: int) -> str:
    return f"{rel}#page={int(index) + 1}"


def split_ref(src) -> Optional[Tuple[str, int]]:
    m = _REF.match(str(src or ""))
    return (m.group(1), max(0, int(m.group(2)) - 1)) if m else None


def resolve_alias(src, board_dir) -> str:
    """The page that a picture file which is no longer there was OF.

    Boards from before this used a WEBP a page (page_012.webp,
    slide_012_anim_000.webp). They still work as they are. If a document's
    pictures have since been replaced by the document itself, the note left
    beside them (see note_pdf) says which page each one was."""
    m = _OLD_PAGE.match(str(src or "").replace("\\", "/"))
    if m is None or not board_dir:
        return src
    try:
        note = Path(board_dir) / m.group(1) / _NOTE
        rel = json.loads(note.read_text(encoding="utf-8"))["pdf"]
        return page_ref(rel, int(m.group(2)) - 1)
    except (OSError, ValueError, KeyError, TypeError):
        return src


def note_pdf(cache_dir, rel: str) -> None:
    Path(cache_dir, _NOTE).write_text(json.dumps({"pdf": rel}),
                                      encoding="utf-8")


def file_of(src) -> str:
    """The file a source lives in: itself, unless it is a page of a PDF."""
    ref = split_ref(src)
    return ref[0] if ref else str(src or "")


# ── what is in a document ──────────────────────────────────────────────────

_sizes: dict = {}
_sizes_lock = threading.Lock()


def _stamp(path) -> Optional[list]:
    try:
        st = os.stat(path)
        return [st.st_size, st.st_mtime_ns]
    except OSError:
        return None


def page_sizes(path) -> List[Tuple[float, float]]:
    """Every page's size in points; [] for a file that cannot be read.

    About a tenth of a second for a thousand pages, once per document."""
    path = str(path)
    stamp = _stamp(path)
    if stamp is None:
        return []
    key = (os.path.normcase(os.path.abspath(path)), *stamp)
    with _sizes_lock:
        got = _sizes.get(key)
        if got is None:
            got = []
            opened = open_document(path)
            if opened is not None:
                doc = opened[0]
                for i in range(doc.pageCount()):
                    s = doc.pagePointSize(i)
                    got.append((float(s.width()), float(s.height())))
                doc.close()
            _sizes[key] = got
        return got


def page_size(path, index: int) -> Tuple[float, float]:
    sizes = page_sizes(path)
    return sizes[index] if 0 <= index < len(sizes) else (0.0, 0.0)


def count_pdf_pages(path) -> int:
    """Pages in a PDF, or 0 if it cannot be read."""
    try:
        return len(page_sizes(path))
    except Exception:
        logger.debug("could not count pages in %s", path, exc_info=True)
        return 0


def pixel_size(path, index: int, width: float) -> Tuple[int, int]:
    """The picture to ask for so that the page is ``width`` pixels across."""
    pw, ph = page_size(path, index)
    if pw <= 0 or ph <= 0:
        return 0, 0
    w = max(1.0, float(width))
    w = min(w, (MAX_PIXELS * pw / ph) ** 0.5)
    return max(1, int(round(w))), max(1, int(round(w * ph / pw)))


# ── drawing ────────────────────────────────────────────────────────────────

class _Job:
    __slots__ = ("key", "path", "page", "w", "h", "urgent", "done", "image",
                 "hold")

    def __init__(self, key, path, page, w, h, urgent):
        self.key, self.path, self.page = key, path, page
        self.w, self.h, self.urgent = w, h, urgent
        self.done = threading.Event()
        self.image: Optional[QImage] = None
        self.hold = False           # keep it for the next picture() call


class PdfService(QObject):
    """Draws pages in the background; ``ready`` says when one is there.

    One request at a time, urgent ones first and then the newest, since what
    was asked for last is what is on the screen now. A long queue forgets its
    oldest: those pages have been scrolled past.
    """

    #: (key, picture). A null picture means that page will not draw.
    ready = Signal(object, QImage)

    #: Requests kept waiting.
    QUEUE = 12
    #: Seconds one page may take before it is given up on.
    PATIENCE = 45.0

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._cond = threading.Condition()
        self._queue: List[_Job] = []
        self._now: Optional[_Job] = None
        self._proc: Optional[subprocess.Popen] = None
        self._thread: Optional[threading.Thread] = None
        self._closed = False
        self._started_at = 0.0
        self._forget = False
        self._no_process = False    # it would not start: draw in here
        self._late: dict = {}       # drawn after picture() gave up waiting
        self.drawn = 0              # pages drawn so far; the tests watch it

    # -- asking -------------------------------------------------------------
    def request(self, key, path, page: int, w: int, h: int,
                *, urgent: bool = False) -> "_Job":
        """Have a page drawn. Asking again for one that is on its way does
        nothing but move it up."""
        with self._cond:
            if self._now is not None and self._now.key == key:
                return self._now
            job = next((j for j in self._queue if j.key == key), None)
            if job is not None:
                self._queue.remove(job)
                job.urgent = job.urgent or urgent
            else:
                job = _Job(key, str(path), int(page), int(w), int(h), urgent)
            self._queue.append(job)
            while len(self._queue) > self.QUEUE:
                old = next((j for j in self._queue if not j.urgent),
                           self._queue[0])
                self._queue.remove(old)
                old.done.set()
            if self._thread is None and not self._closed:
                self._thread = threading.Thread(target=self._run, daemon=True,
                                                name="pdf-pages")
                self._thread.start()
            self._cond.notify()
            return job

    def busy(self, key) -> bool:
        with self._cond:
            return ((self._now is not None and self._now.key == key)
                    or any(j.key == key for j in self._queue))

    def picture(self, key, path, page: int, w: int, h: int,
                wait_ms: int, *, hold: bool = False) -> Optional[QImage]:
        """The page, if it can be had within ``wait_ms``. If it cannot, it is
        still being drawn: ``ready`` will bring it, and with ``hold`` so will
        asking again."""
        with self._cond:
            if key in self._late:
                return self._late.pop(key)
        job = self.request(key, path, page, w, h, urgent=True)
        job.hold = hold
        if job.done.wait(max(0, wait_ms) / 1000.0):
            with self._cond:
                self._late.pop(key, None)
        return job.image

    def forget(self) -> None:
        """Close every document, so the files can be deleted or replaced."""
        with self._cond:
            self._forget = True
            self._cond.notify()

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._queue.clear()
            self._cond.notify()
        self._kill()

    # -- the thread that talks to the process ---------------------------------
    def _run(self) -> None:
        while True:
            with self._cond:
                while not (self._queue or self._closed or self._forget):
                    self._cond.wait()
                if self._closed:
                    return
                forget, self._forget = self._forget, False
                job = None
                if self._queue:
                    job = next((j for j in reversed(self._queue) if j.urgent),
                               self._queue[-1])
                    self._queue.remove(job)
                    self._now = job
            if forget and self._proc is not None:
                try:
                    self._proc.stdin.write(b'{"forget": true}\n')
                except OSError:
                    pass
            if job is None:
                continue
            image = None
            try:
                image = self._draw(job)
            except Exception:
                logger.exception("drawing %s failed", job.key)
            job.image = image if image is not None else QImage()
            self.drawn += 1
            with self._cond:
                self._now = None
                if job.hold:
                    self._late[job.key] = job.image
                    while len(self._late) > 8:
                        self._late.pop(next(iter(self._late)))
            job.done.set()
            try:
                self.ready.emit(job.key, job.image)
            except RuntimeError:
                return                      # the app is shutting down

    def _draw(self, job: _Job) -> Optional[QImage]:
        # A second try, because the first may have found the process dead of
        # the PREVIOUS page. If this page is what kills it, it is given up.
        for _attempt in range(2):
            if self._no_process or not self._ensure_process():
                got = open_document(job.path)
                return (draw_page(got[0], job.page, job.w, job.h)
                        if got else None)
            watchdog = threading.Timer(self.PATIENCE, self._kill)
            watchdog.daemon = True
            watchdog.start()
            try:
                return self._ask(job)
            except (OSError, ValueError) as exc:
                if self._closed:
                    return None
                slow = not watchdog.is_alive()
                logger.warning("PDF process %s on page %d of %s (%s)",
                               "gave up" if slow else "stopped",
                               job.page + 1, job.path, exc)
                self._kill()
                if slow:
                    return None
            finally:
                watchdog.cancel()
        return None

    def _ask(self, job: _Job) -> Optional[QImage]:
        proc = self._proc
        proc.stdin.write(json.dumps({
            "path": job.path, "stamp": _stamp(job.path), "page": job.page,
            "w": job.w, "h": job.h}).encode("ascii") + b"\n")
        head = bytearray(HEAD.size)
        self._read(proc, memoryview(head))
        magic, w, h, stride = HEAD.unpack(head)
        if magic != MAGIC:
            raise ValueError("out of step")
        if not w or not h:
            return None
        image = QImage(w, h, QImage.Format_RGB32)
        if image.isNull() or image.bytesPerLine() != stride:
            raise ValueError("unexpected picture")
        # Straight from the pipe into the picture: the copy is Windows's, made
        # without holding up anything in this process.
        self._read(proc, memoryview(image.bits()).cast("B"))
        return image

    @staticmethod
    def _read(proc, view) -> None:
        at = 0
        while at < len(view):
            n = proc.stdout.readinto(view[at:])
            if not n:
                raise OSError("the process ended")
            at += n

    def _ensure_process(self) -> bool:
        if self._proc is not None and self._proc.poll() is None:
            return True
        # One that keeps dying as soon as it starts is not going to work here
        # (a security program, a broken install). Pages still have to appear.
        now = time.monotonic()
        if self._proc is not None and now - self._started_at < 1.0:
            self._no_process = True
            logger.error("the PDF process will not stay up; drawing in-app")
            return False
        cmd = ([sys.executable, "--pdf-worker"]
               if getattr(sys, "frozen", False) else
               [sys.executable, str(Path(__file__).with_name("pdf_worker.py"))])
        try:
            self._proc = subprocess.Popen(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, bufsize=0,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self._started_at = now
            return True
        except OSError:
            logger.exception("could not start the PDF process")
            self._no_process = True
            return False

    def _kill(self) -> None:
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass


def preview_image(ref, box_w: float, box_h: float,
                  wait_ms: int = 250) -> Optional[QImage]:
    """A page (``file.pdf#page=3``, an absolute path) to fit a box. None if it
    is not ready yet; ask again shortly. Null if it cannot be drawn."""
    path, index = split_ref(ref)
    pw, ph = page_size(path, index)
    if pw <= 0 or ph <= 0:
        return QImage()
    w, h = pixel_size(path, index, min(box_w, box_h * pw / ph))
    return service().picture(("preview", str(ref), w), path, index, w, h,
                             wait_ms, hold=True)


_service: Optional[PdfService] = None


def service() -> PdfService:
    """The one PdfService of this app, made when first needed (on the UI
    thread) and closed with the app."""
    global _service
    if _service is None:
        _service = PdfService()
        import atexit
        atexit.register(_service.close)
    return _service
