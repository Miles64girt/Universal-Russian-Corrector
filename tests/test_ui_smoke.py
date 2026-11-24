from __future__ import annotations

import pytest
from PySide6.QtCore import Qt

from urc.controller import AppController
from urc.settings import SettingsStore
from urc.ui.main_window import MainWindow
from urc.ui.theme import ThemeManager


@pytest.mark.windows
def test_main_window_smoke(qtbot, temp_data_dir):
    store = SettingsStore()
    store.update(theme="dark", save_history=True)
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    theme = ThemeManager(app)
    theme.apply("dark")
    controller = AppController(store)
    window = MainWindow(controller, theme)
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(100)
    assert window.stack.count() == 4
    assert window.nav_buttons[0].isChecked()
    window._set_page(1)
    assert window.stack.currentIndex() == 1
    window._set_page(3)
    assert window.stack.currentIndex() == 3
    window._quitting = True
    window.hide()
    window.deleteLater()
    controller.shutdown()
