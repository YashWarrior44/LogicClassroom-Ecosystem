"""
ppt_renderer.py — PowerPoint rendering via pywin32 COM (Windows-only).

    Original PPTX  →  PowerPoint (COM)  →  temps/media/<name>/slides.pdf

PowerPoint saves the deck as a PDF, once, and that PDF is the slides from then
on: the board draws them straight from it (see pdf_pages). One page a slide,
everything on it visible.

Design notes
────────────
* COM lifecycle is the safety-critical part. `_PowerPointSession` is a
  context manager so even on an unhandled exception POWERPNT.EXE gets
  closed and `CoUninitialize` is called. We also `gc.collect()` between
  the COM-release and Uninitialize to make sure the wrapper objects let
  go of their interface pointers.
* Cache reuse: a `cache_manifest.json` carries the source file's
  (size, mtime, sha1-of-first-1MB) fingerprint. On reopen we don't export
  unless the source actually changed.

Public API:

    render_ppt(source_pptx, cache_dir, *, force=False, on_progress=None)
        → PptRenderResult

    fingerprint_file(path)              → dict
    is_cache_fresh(source, cache_dir)   → bool
    have_powerpoint()                   → bool
"""
from __future__ import annotations

import atexit
import gc
import hashlib
import json
import logging
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger(__name__)

# ── Windows-only deps (pywin32) ──────────────────────────────────────────────
try:
    import pythoncom               # type: ignore
    import win32com.client          # type: ignore
    _HAS_COM = True
except ImportError:
    _HAS_COM = False


# PowerPoint COM constants (subset of msocore.h that we actually use)
msoFalse = 0
msoTrue  = -1


__all__ = [
    "PptRenderResult", "PptRenderError",
    "fingerprint_file", "is_cache_fresh",
    "render_ppt", "count_ppt_slides", "have_powerpoint", "powerpoint_installed",
    "NO_POWERPOINT_MESSAGE",
]


# ════════════════════════════════════════════════════════════════════════════
# Result + error types
# ════════════════════════════════════════════════════════════════════════════

class PptRenderError(RuntimeError):
    pass


@dataclass
class PptRenderResult:
    slide_count:  int = 0
    pdf:          str = ""          # its file name in the cache folder

    def to_dict(self) -> dict:
        return {"slide_count": self.slide_count, "pdf": self.pdf}

    @classmethod
    def from_dict(cls, d: dict) -> "PptRenderResult":
        return cls(slide_count=int(d.get("slide_count", 0)),
                   pdf=str(d.get("pdf", "") or ""))


# ════════════════════════════════════════════════════════════════════════════
# Dependency probes
# ════════════════════════════════════════════════════════════════════════════

# What to tell a teacher whose computer has no PowerPoint. One wording,
# used by the import alerts, the Media Manager and the Render action alike.
NO_POWERPOINT_MESSAGE = (
    "LogicBoard needs Microsoft PowerPoint to render PowerPoint files, and "
    "PowerPoint isn't installed on this computer — so this presentation "
    "couldn't be rendered. Install PowerPoint, then press Render in the "
    "Media Manager.")


def powerpoint_installed() -> bool:
    """Is Microsoft PowerPoint registered for automation on this computer?

    Read from the registry (HKCR\\PowerPoint.Application\\CLSID), which the
    PowerPoint installer writes and uninstalling removes. Instant, and it
    does not start PowerPoint. ``have_powerpoint`` used to check only that
    pywin32 was importable — true on every LogicBoard build —
    so a board without PowerPoint went on to try the render, failed to
    start PowerPoint, and told the teacher only that the file "couldn't be
    read".
    """
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT,
                            r"PowerPoint.Application\CLSID"):
            return True
    except OSError:
        return False


def have_powerpoint() -> bool:
    """True iff PowerPoint can actually render here: Windows, pywin32 — and
    PowerPoint itself installed."""
    if sys.platform != "win32":
        return False
    return _HAS_COM and powerpoint_installed()


# ════════════════════════════════════════════════════════════════════════════
# Cache fingerprint (size + mtime + sha1 of first 1 MB — fast + collision-safe)
# ════════════════════════════════════════════════════════════════════════════

_HASH_SAMPLE_BYTES = 1024 * 1024   # 1 MB


def fingerprint_file(path: Path) -> dict:
    p = Path(path)
    try:
        st = p.stat()
    except OSError:
        return {"size": 0, "mtime": 0, "sha1_1mb": "", "name": getattr(p, "name", "")}

    h = hashlib.sha1()
    try:
        with p.open("rb") as f:
            h.update(f.read(_HASH_SAMPLE_BYTES))
    except OSError:
        pass

    return {
        "size":      st.st_size,
        "mtime":     int(st.st_mtime),
        "sha1_1mb":  h.hexdigest(),
        "name":      p.name,
    }


def is_cache_fresh(source: Path, cache_dir: Path) -> bool:
    manifest = Path(cache_dir) / "cache_manifest.json"
    if not manifest.exists():
        return False
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except Exception:
        return False
    src_fp    = fingerprint_file(Path(source))
    cached_fp = data.get("fingerprint") or {}
    if src_fp.get("size")  != cached_fp.get("size"):  return False
    # CONTENT decides, not the clock.
    #
    # This used to also require an exact mtime match, which quietly threw the
    # cache away every time a saved board was reopened: a .lb is a zip, and
    # ``zipfile.extractall`` does NOT restore timestamps, so the extracted
    # .pptx gets "now" as its mtime while the manifest — being data — still
    # carries the mtime from import. Byte-identical file, mismatched clock,
    # verdict "stale". Every Set As Background after opening a board then
    # relaunched PowerPoint and re-rendered the entire deck (tens of seconds
    # for a 50 MB deck, plus a POWERPNT.EXE per attempt) to produce images
    # that were already sitting on disk.
    #
    # Same size AND the same sha1 over the first megabyte is a far stronger
    # statement about identity than a timestamp. mtime is kept only as the
    # fallback for legacy manifests written before hashes existed.
    if src_fp.get("sha1_1mb") and cached_fp.get("sha1_1mb"):
        if src_fp["sha1_1mb"] != cached_fp["sha1_1mb"]:
            return False
    elif src_fp.get("mtime") != cached_fp.get("mtime"):
        return False
    # Spot-check listed files actually exist.
    cd = Path(cache_dir)
    for rel in data.get("files", []):
        if not (cd / rel).exists():
            return False
    return True


def count_ppt_slides(src: Path) -> int:
    """Slides in a .pptx, or 0 if unknown.

    A .pptx is a zip with one ``ppt/slides/slideN.xml`` per slide, so this
    reads its directory; PowerPoint is not asked. An old binary .ppt is not a
    zip, and comes back 0."""
    import re
    import zipfile
    try:
        with zipfile.ZipFile(str(src)) as zf:
            pattern = re.compile(r"^ppt/slides/slide\d+\.xml$")
            return sum(1 for name in zf.namelist() if pattern.match(name))
    except Exception:
        log.debug("could not count slides in %s", src, exc_info=True)
        return 0


# ════════════════════════════════════════════════════════════════════════════
# POWERPNT.EXE process bookkeeping
# ════════════════════════════════════════════════════════════════════════════
#
# ``Application.Quit()`` is a POLITE REQUEST sent over COM, not a guarantee.
# It is ignored or deferred whenever PowerPoint decides it is busy — an export
# still flushing, a modal "do you want to save" prompt behind the scenes, a
# wrapper object released a moment too late — and the process then sits there
# holding a few hundred MB and a lock on the user's deck. One orphan per
# render, and they accumulate silently until the machine is out of RAM.
#
# So each session records exactly WHICH POWERPNT.EXE it is responsible for,
# gives Quit() a few seconds to work, and terminates whatever is left. Two
# rules keep this safe:
#
#   * only pids that appeared while WE were starting are ever touched, so a
#     teacher's own open PowerPoint is never in the set (DispatchEx already
#     guarantees ours is a separate process from theirs);
#   * the set is module-level and swept again at interpreter exit, so a crash
#     mid-render can't leave one behind either.
_OUR_PPT_PIDS: set = set()

_PROCESS_TERMINATE = 0x0001
_SYNCHRONIZE       = 0x00100000
_WAIT_OBJECT_0     = 0x00000000


def _k32():
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    # Handles are pointer-sized. Without these restypes ctypes truncates them
    # to a 32-bit int on 64-bit Python and every call silently fails.
    k.CreateToolhelp32Snapshot.restype  = wintypes.HANDLE
    k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k.OpenProcess.restype   = wintypes.HANDLE
    k.OpenProcess.argtypes  = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.CloseHandle.argtypes  = [wintypes.HANDLE]
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.TerminateProcess.argtypes    = [wintypes.HANDLE, ctypes.c_uint]
    return k, ctypes, wintypes


def _running_ppt_pids() -> set:
    """Pids of every POWERPNT.EXE currently running (empty off Windows)."""
    if sys.platform != "win32":
        return set()
    try:
        k, ctypes, wintypes = _k32()

        class _PE32W(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD),
                        ("cntUsage", wintypes.DWORD),
                        ("th32ProcessID", wintypes.DWORD),
                        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
                        ("th32ModuleID", wintypes.DWORD),
                        ("cntThreads", wintypes.DWORD),
                        ("th32ParentProcessID", wintypes.DWORD),
                        ("pcPriClassBase", ctypes.c_long),
                        ("dwFlags", wintypes.DWORD),
                        ("szExeFile", ctypes.c_wchar * 260)]

        k.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PE32W)]
        k.Process32NextW.argtypes  = [wintypes.HANDLE, ctypes.POINTER(_PE32W)]
        snap = k.CreateToolhelp32Snapshot(0x00000002, 0)   # TH32CS_SNAPPROCESS
        if not snap or snap == ctypes.c_void_p(-1).value:
            return set()
        pids = set()
        try:
            e = _PE32W(); e.dwSize = ctypes.sizeof(_PE32W)
            ok = k.Process32FirstW(snap, ctypes.byref(e))
            while ok:
                if (e.szExeFile or "").lower() == "powerpnt.exe":
                    pids.add(int(e.th32ProcessID))
                ok = k.Process32NextW(snap, ctypes.byref(e))
        finally:
            k.CloseHandle(snap)
        return pids
    except Exception as e:
        log.debug("PowerPoint pid scan failed: %s", e)
        return set()


def _reap_pid(pid: int, grace_ms: int = 0) -> bool:
    """Wait up to ``grace_ms`` for ``pid`` to exit on its own, then terminate
    it. True if the process is gone (or was never there) afterwards."""
    if sys.platform != "win32":
        return True
    try:
        k, ctypes, _wt = _k32()
        h = k.OpenProcess(_SYNCHRONIZE | _PROCESS_TERMINATE, False, int(pid))
        if not h:
            return True                       # already exited, or not ours
        try:
            if grace_ms > 0 and k.WaitForSingleObject(h, grace_ms) == _WAIT_OBJECT_0:
                return True                   # Quit() worked, nothing to kill
            log.info("PowerPoint pid %s outlived Quit() — terminating", pid)
            k.TerminateProcess(h, 0)
            k.WaitForSingleObject(h, 2000)
            return True
        finally:
            k.CloseHandle(h)
    except Exception as e:
        log.debug("Could not reap PowerPoint pid %s: %s", pid, e)
        return False


def close_all_powerpoint_instances(grace_ms: int = 0) -> int:
    """Close every POWERPNT.EXE LogicBoard started that is still alive.

    Safe to call at any time: only pids this process launched are in the set,
    and ones that already exited are no-ops. Returns how many were reaped.
    Called on app shutdown and again at interpreter exit.
    """
    n = 0
    for pid in list(_OUR_PPT_PIDS):
        if _reap_pid(pid, grace_ms):
            n += 1
        _OUR_PPT_PIDS.discard(pid)
    return n


# Last line of defence: if a render is interrupted (crash, kill, unhandled
# exception on the way out), the interpreter still sweeps what we started.
atexit.register(close_all_powerpoint_instances)


# ════════════════════════════════════════════════════════════════════════════
# PowerPoint COM session (context manager — guarantees process cleanup)
# ════════════════════════════════════════════════════════════════════════════

class _PowerPointSession:
    """Owns one PowerPoint.Application COM instance for the duration of a
    `with` block. Guarantees POWERPNT.EXE is killed even on exception."""

    # How long Quit() gets to work before the process is terminated. Generous
    # enough that a busy PowerPoint finishing a flush is never killed
    # mid-write, short enough that nobody sits watching a frozen app.
    _QUIT_GRACE_MS = 5000

    def __init__(self):
        self._app          = None
        self._presentation = None
        self._com_init     = False
        self._pids: set    = set()      # the POWERPNT.EXE this session owns

    def __enter__(self):
        # Apartment-threaded COM is required by Office automation.
        pythoncom.CoInitialize()
        self._com_init = True
        before = _running_ppt_pids()
        try:
            # DispatchEx forces a NEW PowerPoint instance — never piggy-backs
            # onto a user's already-open PowerPoint, so closing ours doesn't
            # kill their work.
            self._app = win32com.client.DispatchEx("PowerPoint.Application")
            # Office 2013+ requires DisplayAlerts = 1 (ppAlertsNone).
            try: self._app.DisplayAlerts = 1
            except Exception: pass
        except Exception as e:
            # Adopt anything the failed launch left running before unwinding —
            # a half-started PowerPoint is exactly the kind of orphan that
            # used to survive forever.
            self._adopt(_running_ppt_pids() - before)
            self.__exit__(type(e), e, None)
            raise PptRenderError(
                f"Could not start PowerPoint COM: {e}\n"
                f"Ensure Microsoft PowerPoint is installed and licensed."
            )
        self._adopt(_running_ppt_pids() - before)
        self._adopt_from_hwnd()
        return self

    def _adopt(self, pids) -> None:
        """Take ownership of pids — ours to close, and registered globally so
        an interpreter-exit sweep catches them if we never get to __exit__."""
        for p in pids:
            self._pids.add(int(p))
            _OUR_PPT_PIDS.add(int(p))

    def _adopt_from_hwnd(self) -> None:
        """Ask the Application object which process it lives in.

        The snapshot diff is usually exact, but it can miss (PowerPoint was
        slow to appear in the process list) or over-match (the user launched
        their own PowerPoint in the same instant). The window handle is the
        authoritative answer, so use it when PowerPoint will give us one.
        """
        if sys.platform != "win32" or self._app is None:
            return
        try:
            import ctypes
            from ctypes import wintypes
            hwnd = int(self._app.HWND)
            if not hwnd:
                return
            pid = wintypes.DWORD()
            ctypes.windll.user32.GetWindowThreadProcessId(
                wintypes.HWND(hwnd), ctypes.byref(pid))
            if pid.value:
                self._adopt({pid.value})
        except Exception as e:
            log.debug("PowerPoint HWND→pid failed (using pid scan): %s", e)

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._presentation is not None:
            try: self._presentation.Close()
            except Exception as e: log.debug("Presentation.Close: %s", e)
            self._presentation = None
        if self._app is not None:
            # A window left open keeps PowerPoint "busy" and makes Quit() a
            # no-op on some Office builds, so close them first.
            try:
                for i in range(self._app.Windows.Count, 0, -1):
                    try: self._app.Windows.Item(i).Close()
                    except Exception: pass
            except Exception as e:
                log.debug("Windows.Close sweep: %s", e)
            try: self._app.Quit()
            except Exception as e: log.debug("Application.Quit: %s", e)
            self._app = None
        # Critical: release COM wrapper objects BEFORE CoUninitialize.
        # Otherwise pywin32 may try to release them after the COM apartment
        # is torn down, leaving an orphan POWERPNT.EXE.
        gc.collect()
        if self._com_init:
            try: pythoncom.CoUninitialize()
            except Exception: pass
            self._com_init = False
        # Now verify rather than assume. Quit() is asynchronous and best-effort;
        # this is what actually makes "no orphan POWERPNT.EXE" true.
        for pid in list(self._pids):
            _reap_pid(pid, self._QUIT_GRACE_MS)
            self._pids.discard(pid)
            _OUR_PPT_PIDS.discard(pid)
        return False  # never suppress exceptions

    def open(self, pptx_path: Path):
        if self._app is None:
            raise PptRenderError("PowerPoint application not running.")
        try:
            self._presentation = self._app.Presentations.Open(
                FileName = str(Path(pptx_path).absolute()),
                # Read-only: exporting only READS the deck, so the original
                # file is never modified. And no window: nothing about an
                # export needs one, and it flashed up over the lesson.
                ReadOnly = msoTrue,
                Untitled = msoFalse,
                WithWindow = msoFalse,
            )
        except Exception as e:
            raise PptRenderError(f"PowerPoint couldn't open {pptx_path.name}: {e}")
        return self._presentation


ProgressCb = Callable[[str, float], None]


def render_ppt(
    source_pptx: Path,
    cache_dir:   Path,
    *,
    force:       bool                 = False,
    on_progress: Optional[ProgressCb] = None,
) -> PptRenderResult:
    """Have PowerPoint save `source_pptx` as ``slides.pdf`` in `cache_dir`.

    The original is NEVER modified."""
    src   = Path(source_pptx)
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)

    if not src.exists():
        raise PptRenderError(f"Source missing: {src}")
    if not have_powerpoint():
        raise PptRenderError(
            "PowerPoint rendering needs Windows + pywin32.\n"
            "  pip install pywin32"
        )

    # ── Cache hit? ────────────────────────────────────────────────────────
    manifest_path = cache / "cache_manifest.json"
    if not force and is_cache_fresh(src, cache):
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            res  = PptRenderResult.from_dict(data.get("result", {}))
            if res.slide_count > 0 and res.pdf:
                log.info("PPT cache hit: %s (%d slides)", src.name, res.slide_count)
                if on_progress:
                    on_progress("Using the slides already made", 1.0)
                return res
        except Exception as e:
            log.warning("Manifest unreadable (%s); regenerating.", e)

    if on_progress:
        on_progress("Starting PowerPoint…", 0.02)

    # ONE call for the whole deck. PowerPoint is a single program however many
    # ask it for things, so asking slide by slide in parallel gains nothing
    # and loses slides (measured: 24 of 30 arrived). Its PDF is the one behind
    # "Save as PDF": text stays text, so a slide is sharp at any size.
    from ui.util.pdf_pages import count_pdf_pages
    name = "slides.pdf"
    with tempfile.TemporaryDirectory(prefix="ppt_render_") as tmp:
        made = Path(tmp) / name
        with _PowerPointSession() as sess:
            if on_progress:
                on_progress(f"Opening {src.name}…", 0.10)
            prs = sess.open(src)
            if on_progress:
                on_progress("Exporting deck…", 0.30)
            prs.SaveAs(str(made.absolute()), 32)        # 32 = ppSaveAsPDF
            prs = None
        # ↑ _PowerPointSession.__exit__ cleans up POWERPNT.EXE here.
        if on_progress:
            on_progress("Wrapping up… 🚀", 0.90)
        # Counted in the PDF: PowerPoint leaves hidden slides out of it.
        slide_count = count_pdf_pages(made)
        if not slide_count:
            raise PptRenderError(f"PowerPoint made no slides from {src.name}.")
        shutil.move(str(made), str(cache / name))

    # Only now that there is something better: what an older version made.
    for old in list(cache.glob("slide_*.webp")) + list(cache.glob("thumb_*.webp")):
        try:
            old.unlink()
        except OSError:
            pass
    log.info("PPT exported: %s (%d slides)", src.name, slide_count)
    result = PptRenderResult(slide_count=slide_count, pdf=name)

    # ── Write manifest ────────────────────────────────────────────────────
    try:
        manifest = {
            "schema_version": 4,
            "fingerprint":    fingerprint_file(src),
            "result":         result.to_dict(),
            "files":          [name],
        }
        manifest_path.write_text(json.dumps(manifest, indent=2),
                                 encoding="utf-8")
    except OSError as e:
        log.warning("Manifest write failed: %s", e)

    if on_progress:
        on_progress("Complete", 1.0)

    return result