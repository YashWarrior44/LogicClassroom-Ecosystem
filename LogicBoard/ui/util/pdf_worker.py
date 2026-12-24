"""
pdf_worker.py — the process that draws PDF pages.

Started by ui/util/pdf_pages.py, never by hand. It reads requests from its
standard input, one JSON object a line, and answers each on its standard
output with a header and the page's pixels:

    -> {"path": ..., "page": 0, "w": 1920, "h": 2716}
    <- _HEAD (width, height, bytes per line)  then  height * bytes-per-line

A page that cannot be drawn is answered with a header of zeros. It ends when
its input closes, which is what happens when LogicBoard goes away for any
reason, a crash included.

WHY A PROCESS
=============
Every PDF engine there is a Python binding for holds Python's interpreter
lock while it draws. On a thread that stops the whole board: 38 ms for an
ordinary page at 4K, which is a stutter, and over four seconds for a page of
dense vector art, which is a hang. In a process of its own it costs the board
nothing, and a file that crashes the engine takes this down and not the
lesson.
"""
from __future__ import annotations

import json
import struct
import sys
from collections import OrderedDict

__all__ = ["HEAD", "main"]

HEAD = struct.Struct("<4sIII")
MAGIC = b"LBPG"

#: Documents kept open. Opening one is cheap; reading a big file is not.
_OPEN_MAX = 3
#: Up to this size a file is read into memory, which leaves it free to be
#: deleted or replaced on disk — Windows refuses that for a file held open.
_IN_MEMORY = 128 * 1024 * 1024


def open_document(path: str):
    """(document, everything that must outlive it), or None if unreadable."""
    import os
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtPdf import QPdfDocument
    doc = QPdfDocument()
    keep = []
    try:
        if os.path.getsize(path) <= _IN_MEMORY:
            with open(path, "rb") as fh:
                data = QByteArray(fh.read())
            buf = QBuffer(data)
            buf.open(QIODevice.ReadOnly)
            doc.load(buf)
            keep = [data, buf]
        else:
            doc.load(path)
    except OSError:
        return None
    if doc.status() != QPdfDocument.Status.Ready:
        return None
    return doc, keep


def draw_page(doc, page: int, w: int, h: int):
    """The page on white paper, as an opaque QImage. None if it won't draw."""
    from PySide6.QtCore import QSize, Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtPdf import QPdfDocumentRenderOptions
    if not 0 <= page < doc.pageCount():
        return None
    opts = QPdfDocumentRenderOptions()
    # Notes, highlights and filled-in form fields are part of the page.
    opts.setRenderFlags(QPdfDocumentRenderOptions.RenderFlag.Annotations)
    ink = doc.render(page, QSize(w, h), opts)
    if ink.isNull():
        return None
    # The engine leaves bare paper transparent.
    sheet = QImage(ink.size(), QImage.Format_RGB32)
    if sheet.isNull():
        return None
    sheet.fill(Qt.white)
    p = QPainter(sheet)
    p.drawImage(0, 0, ink)
    p.end()
    return sheet


def _pipes():
    """Our ends of the pipes, as unbuffered binary files.

    Asked of Windows, not taken from sys: a windowed (no console) build has
    no sys.stdin or sys.stdout even when it was started with both."""
    if sys.platform == "win32":
        import ctypes
        import msvcrt
        import os
        k32 = ctypes.windll.kernel32
        k32.GetStdHandle.restype = ctypes.c_void_p
        fin = msvcrt.open_osfhandle(k32.GetStdHandle(-10 & 0xFFFFFFFF),
                                    os.O_RDONLY | os.O_BINARY)
        fout = msvcrt.open_osfhandle(k32.GetStdHandle(-11 & 0xFFFFFFFF),
                                     os.O_BINARY)
        return open(fin, "rb"), open(fout, "wb", buffering=0)
    return sys.stdin.buffer, sys.stdout.buffer.raw


def main() -> int:
    requests, answers = _pipes()
    from PySide6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication(["pdf"])  # noqa: F841
    docs: "OrderedDict[tuple, tuple]" = OrderedDict()

    def send(data) -> None:
        view = memoryview(data).cast("B")
        at = 0
        while at < len(view):
            at += answers.write(view[at:at + 4 * 1024 * 1024])

    for line in requests:
        sheet = None
        try:
            r = json.loads(line)
            if r.get("forget"):
                docs.clear()
                continue
            key = (r["path"], *(r.get("stamp") or ()))
            got = docs.pop(key, None) or open_document(r["path"])
            if got is not None:
                docs[key] = got
                while len(docs) > _OPEN_MAX:
                    docs.popitem(last=False)
                sheet = draw_page(got[0], int(r["page"]),
                                  int(r["w"]), int(r["h"]))
        except Exception as exc:                          # noqa: BLE001
            print("pdf worker:", exc, file=sys.stderr or None)
            sheet = None
        try:
            if sheet is None:
                send(HEAD.pack(MAGIC, 0, 0, 0))
            else:
                send(HEAD.pack(MAGIC, sheet.width(), sheet.height(),
                               sheet.bytesPerLine()))
                send(sheet.constBits())
        except OSError:
            break                           # LogicBoard has gone
    return 0


if __name__ == "__main__":
    main()
    sys.stdout and sys.stdout.flush()
    import os
    os._exit(0)
