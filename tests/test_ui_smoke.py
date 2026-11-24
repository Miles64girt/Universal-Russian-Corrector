from __future__ import annotations

import pytest

from urc.controller import AppController
from urc.settings import SettingsStore
from urc.ui.main_window import MainWindow
from urc.ui.theme import ThemeManager


@pytest.mark.windows
def test_main_window_smoke(qtbot, temp_data_dir):
    from PySide6.QtWidgets import QApplication

    store = SettingsStore()
    app = QApplication.instance()
    theme = ThemeManager(app)
    theme.apply()
    controller = AppController(store)
    window = MainWindow(controller, theme)
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(100)

    # One window, one page: no tabs and no history/help sections.
    assert not hasattr(window, "stack")
    assert window.enabled_switch.isChecked() is True
    assert window.hotkey_label.text() == store.settings.hotkey
    assert set(window.check_rows) == {
        "check_spelling",
        "check_grammar",
        "check_punctuation",
    }
    assert window.undo_button.isEnabled() is False

    window._quitting = True
    window.hide()
    window.deleteLater()
    controller.shutdown()


@pytest.mark.windows
def test_switches_write_settings(qtbot, temp_data_dir):
    from PySide6.QtWidgets import QApplication

    store = SettingsStore()
    app = QApplication.instance()
    theme = ThemeManager(app)
    theme.apply()
    controller = AppController(store)
    window = MainWindow(controller, theme)
    qtbot.addWidget(window)

    window.check_rows["check_spelling"].switch.click()
    assert controller.settings.check_spelling is False
    assert SettingsStore().settings.check_spelling is False

    window.enabled_switch.click()
    assert controller.settings.enabled is False
    assert window.enabled_label.text() == "Выключен"

    window._quitting = True
    window.deleteLater()
    controller.shutdown()
