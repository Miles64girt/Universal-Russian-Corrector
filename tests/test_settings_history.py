from __future__ import annotations

from urc.history import HistoryStore
from urc.settings import Settings, SettingsStore


def test_privacy_defaults():
    s = Settings()
    assert s.save_history is False
    assert s.enabled is True
    assert s.clipboard_fallback is True
    assert s.floating_button is False


def test_settings_roundtrip(temp_data_dir):
    store = SettingsStore()
    store.update(
        enabled=False,
        hotkey="Ctrl+Alt+F9",
        theme="dark",
        save_history=True,
        save_history_texts=False,
    )
    store2 = SettingsStore()
    assert store2.settings.enabled is False
    assert store2.settings.hotkey == "Ctrl+Alt+F9"
    assert store2.settings.theme == "dark"
    assert store2.settings.save_history is True
    assert store2.settings.save_history_texts is False


def test_settings_validation_clamps():
    s = Settings.from_dict(
        {
            "theme": "neon",
            "history_limit": -5,
            "max_input_chars": 1,
            "hotkey": "",
        }
    )
    assert s.theme == "system"
    assert s.history_limit >= 10
    assert s.max_input_chars >= 1000
    assert s.hotkey


def test_history_add_read_clear(temp_data_dir):
    store = HistoryStore()
    assert store.available
    entry_id = store.add(
        app_name="Блокнот",
        window_title="test",
        mode="selection",
        method="uia_selection",
        changes=3,
        original="привет",
        corrected="Привет.",
        summary="3 исправления",
        limit=100,
    )
    assert entry_id
    entries = store.entries()
    assert len(entries) == 1
    assert entries[0].app_name == "Блокнот"
    assert entries[0].changes == 3
    store.set_undo_available(entry_id, True)
    assert store.entries()[0].undo_available is True
    store.clear()
    assert store.entries() == []
    store.close()


def test_history_prunes(temp_data_dir):
    store = HistoryStore()
    for index in range(12):
        store.add(
            app_name="App",
            window_title="",
            mode="field",
            method="uia_value",
            changes=1,
            original="a",
            corrected="A",
            summary="1 исправление",
            limit=10,
        )
    assert len(store.entries()) == 10
    store.close()


def test_history_metadata_only(temp_data_dir):
    store = HistoryStore()
    store.add(
        app_name="App",
        window_title="",
        mode="field",
        method="uia_value",
        changes=1,
        original=None,
        corrected=None,
        summary="1 исправление",
    )
    entry = store.entries()[0]
    assert entry.original is None
    assert entry.corrected is None
    store.close()
