from __future__ import annotations

import pytest

from urc.windows import clipboard


@pytest.fixture()
def restore_clipboard():
    try:
        original = clipboard.snapshot()
    except clipboard.ClipboardError as exc:
        pytest.skip(str(exc))
    yield
    try:
        clipboard.restore(original)
    except Exception:
        pass


def test_set_get_and_sequence(restore_clipboard):
    seq = clipboard.set_text("URC clipboard test — привет")
    assert seq > 0
    assert clipboard.get_text() == "URC clipboard test — привет"
    assert clipboard.has_text()


def test_snapshot_roundtrip(restore_clipboard):
    clipboard.set_text("before — до")
    snap = clipboard.snapshot()
    assert snap.formats
    clipboard.set_text("temporary")
    assert clipboard.restore(snap, expected_sequence=clipboard.sequence_number())
    assert clipboard.get_text() == "before — до"
