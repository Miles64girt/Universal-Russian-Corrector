from __future__ import annotations

from urc.diagnostics import collect


def test_diagnostics_has_no_text_payload(temp_data_dir):
    report = collect()
    assert report["app"] == "UniversalRussianCorrector"
    assert "checks" in report
    serialized = str(report).lower()
    for forbidden in ("password", "clipboard_text", "user_text", "original", "corrected"):
        assert forbidden not in serialized
    assert report["checks"]["settings"]["ok"]
