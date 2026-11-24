"""Clipboard snapshot/restore without leaving the user's clipboard modified.

The snapshot covers every clipboard format backed by global memory (Unicode
text, HTML, RTF, file drop lists and private application formats).  GDI handles
(bitmaps, metafiles, palettes) cannot be safely cloned with the documented
clipboard API; they are skipped and the limitation is documented.  The normal
text clipboard is always restored.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import time
from dataclasses import dataclass

log = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

CF_TEXT = 1
CF_BITMAP = 2
CF_METAFILEPICT = 3
CF_SYLK = 4
CF_DIF = 5
CF_TIFF = 6
CF_OEMTEXT = 7
CF_DIB = 8
CF_PALETTE = 9
CF_PENDATA = 10
CF_RIFF = 11
CF_WAVE = 12
CF_UNICODETEXT = 13
CF_ENHMETAFILE = 14
CF_HDROP = 15
CF_LOCALE = 16
CF_DIBV5 = 17
CF_OWNERDISPLAY = 0x0080
CF_DSPBITMAP = 0x0082
CF_DSPMETAFILEPICT = 0x0083
CF_DSPENHMETAFILE = 0x008E
CF_PRIVATEFIRST = 0x0200
CF_PRIVATELAST = 0x02FF
CF_GDIOBJFIRST = 0x0300
CF_GDIOBJLAST = 0x03FF

GMEM_MOVEABLE = 0x0002

# These use GDI handles or owner-drawn data and cannot be restored as global
# memory blocks.
_SKIP_FORMATS = {
    CF_BITMAP,
    CF_METAFILEPICT,
    CF_PALETTE,
    CF_ENHMETAFILE,
    CF_OWNERDISPLAY,
    CF_DSPBITMAP,
    CF_DSPMETAFILEPICT,
    CF_DSPENHMETAFILE,
    CF_TIFF,
}
_MAX_FORMAT_BYTES = 16 * 1024 * 1024
_MAX_TOTAL_BYTES = 48 * 1024 * 1024

user32.OpenClipboard.argtypes = [wt.HWND]
user32.OpenClipboard.restype = wt.BOOL
user32.CloseClipboard.restype = wt.BOOL
user32.EmptyClipboard.restype = wt.BOOL
user32.EnumClipboardFormats.argtypes = [wt.UINT]
user32.EnumClipboardFormats.restype = wt.UINT
user32.GetClipboardData.argtypes = [wt.UINT]
user32.GetClipboardData.restype = wt.HANDLE
user32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
user32.SetClipboardData.restype = wt.HANDLE
user32.GetClipboardSequenceNumber.restype = wt.DWORD
user32.IsClipboardFormatAvailable.argtypes = [wt.UINT]
user32.IsClipboardFormatAvailable.restype = wt.BOOL
kernel32.GlobalSize.argtypes = [wt.HGLOBAL]
kernel32.GlobalSize.restype = ctypes.c_size_t
kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]
kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wt.HGLOBAL
kernel32.GlobalFree.argtypes = [wt.HGLOBAL]


class ClipboardError(RuntimeError):
    pass


@dataclass
class ClipboardSnapshot:
    formats: list[tuple[int, bytes]]
    sequence: int
    skipped: list[int]
    truncated: bool = False

    @property
    def has_data(self) -> bool:
        return bool(self.formats)


def _open(retries: int = 20, delay: float = 0.015) -> None:
    last_error = 0
    for _ in range(max(1, retries)):
        if user32.OpenClipboard(None):
            return
        last_error = ctypes.get_last_error()
        time.sleep(delay)
    raise ClipboardError(f"Буфер обмена занят другим приложением (код {last_error})")


def _close() -> None:
    try:
        user32.CloseClipboard()
    except Exception:
        pass


def sequence_number() -> int:
    return int(user32.GetClipboardSequenceNumber())


def _read_format(fmt: int) -> bytes | None:
    handle = user32.GetClipboardData(fmt)
    if not handle:
        return None
    size = int(kernel32.GlobalSize(handle))
    if size <= 0:
        return None
    if size > _MAX_FORMAT_BYTES:
        return None
    pointer = kernel32.GlobalLock(handle)
    if not pointer:
        return None
    try:
        return ctypes.string_at(pointer, size)
    finally:
        kernel32.GlobalUnlock(handle)


def snapshot() -> ClipboardSnapshot:
    _open()
    formats: list[tuple[int, bytes]] = []
    skipped: list[int] = []
    total = 0
    truncated = False
    try:
        fmt = 0
        seen: set[int] = set()
        while True:
            fmt = int(user32.EnumClipboardFormats(fmt))
            if fmt == 0:
                break
            if fmt in seen:
                continue
            seen.add(fmt)
            if fmt in _SKIP_FORMATS:
                skipped.append(fmt)
                continue
            data = _read_format(fmt)
            if data is None:
                skipped.append(fmt)
                continue
            if total + len(data) > _MAX_TOTAL_BYTES:
                truncated = True
                skipped.append(fmt)
                continue
            formats.append((fmt, data))
            total += len(data)
    finally:
        _close()
    if skipped:
        log.debug("Clipboard formats not snapshotted: %s", skipped)
    return ClipboardSnapshot(
        formats=formats,
        sequence=sequence_number(),
        skipped=skipped,
        truncated=truncated,
    )


def _alloc(data: bytes):
    handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, max(1, len(data)))
    if not handle:
        raise ClipboardError("Не удалось выделить память для буфера обмена")
    pointer = kernel32.GlobalLock(handle)
    if not pointer:
        kernel32.GlobalFree(handle)
        raise ClipboardError("Не удалось заблокировать память буфера обмена")
    try:
        if data:
            ctypes.memmove(pointer, data, len(data))
    finally:
        kernel32.GlobalUnlock(handle)
    return handle


def restore(snap: ClipboardSnapshot, *, expected_sequence: int | None = None) -> bool:
    """Restore a snapshot.  Returns False if another app changed the clipboard.

    ``expected_sequence`` lets the caller protect a newer user clipboard change:
    if the current sequence is not the one produced by our temporary write, the
    snapshot is not written over the user's new data.
    """
    current = sequence_number()
    if expected_sequence is not None and current != expected_sequence:
        log.info("Clipboard changed by another app; snapshot not restored")
        return False
    _open()
    try:
        if not user32.EmptyClipboard():
            raise ClipboardError("Не удалось очистить буфер обмена")
        for fmt, data in snap.formats:
            handle = _alloc(data)
            if not user32.SetClipboardData(fmt, handle):
                kernel32.GlobalFree(handle)
                log.warning("Could not restore clipboard format %s", fmt)
    finally:
        _close()
    return True


def set_text(text: str) -> int:
    """Replace the clipboard with Unicode text and return the new sequence."""
    _open()
    try:
        if not user32.EmptyClipboard():
            raise ClipboardError("Не удалось очистить буфер обмена")
        data = (text + "\0").encode("utf-16-le")
        handle = _alloc(data)
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            kernel32.GlobalFree(handle)
            raise ClipboardError("Не удалось записать текст в буфер обмена")
    finally:
        _close()
    return sequence_number()


def get_text(max_chars: int = 200_000) -> str:
    _open()
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return ""
        try:
            size = min(int(kernel32.GlobalSize(handle)), max_chars * 2 + 2)
            if size <= 0:
                return ""
            raw = ctypes.string_at(pointer, size)
        finally:
            kernel32.GlobalUnlock(handle)
        return raw.decode("utf-16-le", errors="ignore").split("\x00", 1)[0]
    finally:
        _close()


def wait_for_change(previous_sequence: int, timeout: float = 0.8) -> bool:
    deadline = time.monotonic() + max(0.0, timeout)
    while time.monotonic() < deadline:
        if sequence_number() != previous_sequence:
            return True
        time.sleep(0.025)
    return sequence_number() != previous_sequence


def has_text() -> bool:
    _open()
    try:
        return bool(user32.IsClipboardFormatAvailable(CF_UNICODETEXT))
    finally:
        _close()
