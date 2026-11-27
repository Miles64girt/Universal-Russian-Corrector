from __future__ import annotations

import json

from urc.settings import SCHEMA_VERSION, Settings, SettingsStore


def test_defaults():
    settings = Settings()
    assert settings.enabled is True
    assert settings.check_spelling is True
    assert settings.check_grammar is True
    assert settings.check_punctuation is True
    assert settings.learning_enabled is True
    assert settings.schema_version == SCHEMA_VERSION
    # There is no theme, history, floating-button or autostart option any more.
    for removed in (
        "theme",
        "save_history",
        "floating_button",
        "autostart",
        "show_notifications",
        "start_minimized",
    ):
        assert not hasattr(settings, removed), removed


def test_settings_roundtrip(temp_data_dir):
    store = SettingsStore()
    store.update(enabled=False, hotkey="Ctrl+Alt+F9", check_grammar=False)
    store2 = SettingsStore()
    assert store2.settings.enabled is False
    assert store2.settings.hotkey == "Ctrl+Alt+F9"
    assert store2.settings.check_grammar is False
    assert store2.settings.check_spelling is True


def test_settings_validation_clamps():
    settings = Settings.from_dict(
        {
            "max_input_chars": 1,
            "hotkey": "",
            "check_punctuation": "yes",
        }
    )
    assert settings.max_input_chars >= 1000
    assert settings.hotkey
    assert settings.check_punctuation is True


def test_unknown_keys_are_ignored(temp_data_dir):
    store = SettingsStore()
    store.path.write_text(
        json.dumps({"enabled": True, "totally_unknown": 42}), encoding="utf-8"
    )
    reloaded = SettingsStore()
    assert reloaded.settings.enabled is True


def test_v1_settings_are_migrated(temp_data_dir):
    store = SettingsStore()
    legacy = {
        "schema_version": 1,
        "enabled": False,
        "hotkey": "Ctrl+Alt+C",
        "language": "ru-RU",
        "check_spelling": True,
        "check_grammar": False,
        "check_punctuation": True,
        "check_typography": True,
        "check_capitalization": False,
        "autostart": False,
        "theme": "light",
        "save_history": True,
        "history_limit": 500,
        "max_input_chars": 70000,
    }
    store.path.write_text(json.dumps(legacy), encoding="utf-8")
    migrated = SettingsStore()
    assert migrated.settings.enabled is False
    assert migrated.settings.hotkey == "Ctrl+Alt+C"
    assert migrated.settings.check_grammar is False
    assert migrated.settings.check_punctuation is True
    assert migrated.settings.max_input_chars == 70000
    assert migrated.settings.schema_version == SCHEMA_VERSION
    backup = temp_data_dir / "settings.v1.backup.json"
    assert backup.is_file()
    assert json.loads(backup.read_text(encoding="utf-8"))["theme"] == "light"


def test_learning_switch_roundtrip(temp_data_dir):
    store = SettingsStore()
    store.update(learning_enabled=False)
    assert SettingsStore().settings.learning_enabled is False
    # «yes» must not silently enable it; only a real boolean counts.
    store.update(learning_enabled="")
    assert SettingsStore().settings.learning_enabled is False


def test_v2_settings_are_migrated(temp_data_dir):
    store = SettingsStore()
    store.path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "enabled": True,
                "hotkey": "Ctrl+Alt+K",
                "check_spelling": False,
                "check_grammar": True,
                "check_punctuation": True,
                "max_input_chars": 60000,
            }
        ),
        encoding="utf-8",
    )
    migrated = SettingsStore()
    assert migrated.settings.schema_version == SCHEMA_VERSION
    assert migrated.settings.check_spelling is False
    assert migrated.settings.hotkey == "Ctrl+Alt+K"
    assert migrated.settings.max_input_chars == 60000
    # The new switch defaults to on for an existing profile.
    assert migrated.settings.learning_enabled is True
    assert (temp_data_dir / "settings.v2.backup.json").is_file()


def test_corrupt_settings_fall_back_to_defaults(temp_data_dir):
    store = SettingsStore()
    store.path.write_text("{not json", encoding="utf-8")
    reloaded = SettingsStore()
    assert reloaded.settings.hotkey
    assert reloaded.settings.enabled is True


def test_relative_data_dir_is_resolved(temp_data_dir, monkeypatch):
    from urc.paths import data_dir, lt_config_path

    temp_data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(temp_data_dir)
    monkeypatch.setenv("URC_DATA_DIR", "relative-data")
    resolved = data_dir()
    assert resolved.is_absolute()
    assert lt_config_path().is_absolute()
