"""Application bootstrap."""
from __future__ import annotations

import argparse
import ctypes
import logging
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtNetwork import QLocalServer
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

from . import APP_NAME, APP_ID, __version__
from .controller import AppController
from .logging_setup import install_exception_hook, setup_logging
from .paths import data_dir
from .settings import SettingsStore
from .single_instance import SingleInstance
from .ui.main_window import MainWindow
from .ui.theme import ThemeManager

log = logging.getLogger(__name__)


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(add_help=True, prog="UniversalRussianCorrector")
    parser.add_argument("--autostart", action="store_true", help="запуск из автозагрузки")
    parser.add_argument("--show", action="store_true", help="показать окно при запуске")
    parser.add_argument("--debug", action="store_true", help="подробный журнал")
    parser.add_argument("--version", action="store_true", help="версия")
    parser.add_argument(
        "--self-test",
        nargs="?",
        const="",
        default=None,
        metavar="FILE",
        help="проверить компоненты и сохранить JSON-отчёт",
    )
    parser.add_argument("--data-dir", default="", help="каталог данных (для тестов)")
    return parser.parse_args(argv)


def _set_app_user_model_id() -> None:
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            f"{APP_ID}.App.1"
        )
    except Exception:
        pass


def _connect_activation(server: QLocalServer, window: MainWindow) -> None:
    def on_new_connection() -> None:
        while server.hasPendingConnections():
            socket = server.nextPendingConnection()
            if socket is None:
                continue
            try:
                # The second instance writes immediately and disconnects.  Read
                # synchronously while the socket is guaranteed to be alive;
                # QTimer callbacks can arrive after Qt has deleted it.
                if not socket.bytesAvailable():
                    socket.waitForReadyRead(300)
                data = bytes(socket.readAll())
                if b"activate" in data:
                    window.show_window()
            except RuntimeError:
                pass
            except Exception:
                log.debug("Single-instance activation read failed", exc_info=True)
            finally:
                try:
                    socket.disconnectFromServer()
                    socket.deleteLater()
                except RuntimeError:
                    pass

    server.newConnection.connect(on_new_connection)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(list(sys.argv[1:] if argv is None else argv))
    if args.version:
        print(f"Universal Russian Corrector {__version__}")
        return 0
    if args.data_dir:
        os.environ["URC_DATA_DIR"] = args.data_dir
    setup_logging(debug=bool(args.debug))
    install_exception_hook()
    log.info("Starting Universal Russian Corrector %s", __version__)

    if args.self_test is not None:
        import json

        from .diagnostics import collect, write_report

        if args.self_test:
            target = write_report(args.self_test)
            print(f"Diagnostic report written to {target}")
        else:
            print(json.dumps(collect(), ensure_ascii=False, indent=2))
        return 0

    _set_app_user_model_id()
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName("Универсальный корректор русского текста")
    app.setOrganizationName("Universal Russian Corrector")
    app.setQuitOnLastWindowClosed(False)
    theme = ThemeManager(app)
    app.setWindowIcon(theme.app_icon())

    instance = SingleInstance("UniversalRussianCorrector-v1")
    if not instance.try_acquire():
        log.info("Another instance is already running; activation sent")
        return 0

    try:
        settings_store = SettingsStore()
        theme.apply(settings_store.settings.theme)
        controller = AppController(settings_store)
        window = MainWindow(controller, theme)
        if instance.server is not None:
            _connect_activation(instance.server, window)
        app.aboutToQuit.connect(controller.shutdown)
        app.aboutToQuit.connect(instance.close)
        if (
            args.show
            or not (args.autostart or settings_store.settings.start_minimized)
            or not QSystemTrayIcon.isSystemTrayAvailable()
        ):
            window.show_window()
        else:
            window.hide()
        controller.initialize()
        log.info("Application ready")
        return int(app.exec())
    except Exception:
        log.exception("Fatal startup error")
        message = (
            "Не удалось запустить приложение.\n\n"
            "Подробности записаны в журнал:\n"
            f"{data_dir() / 'logs' / 'corrector.log'}"
        )
        try:
            QMessageBox.critical(None, APP_NAME, message)
        except Exception:
            pass
        return 1
    finally:
        try:
            instance.close()
        except Exception:
            pass
