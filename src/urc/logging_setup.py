"""Logging configuration.

Privacy rule: user text is never written to logs.  Log records contain only
counts, application/process names, durations and error codes.
"""
from __future__ import annotations

import logging
import logging.handlers
import sys
from pathlib import Path

from .paths import logs_dir


def setup_logging(debug: bool = False) -> Path:
    log_file = logs_dir() / "corrector.log"
    level = logging.DEBUG if debug else logging.INFO
    root = logging.getLogger()
    root.setLevel(level)

    for handler in list(root.handlers):
        root.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass

    formatter = logging.Formatter(
        "%(asctime)s.%(msecs)03d %(levelname)-8s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = logging.handlers.RotatingFileHandler(
        log_file, maxBytes=1_500_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(level)
    root.addHandler(file_handler)

    if not getattr(sys, "frozen", False):
        console = logging.StreamHandler()
        console.setFormatter(formatter)
        console.setLevel(level)
        root.addHandler(console)

    logging.getLogger("urc").info("Logging initialised: %s", log_file)
    return log_file


def install_exception_hook() -> None:
    original = sys.excepthook

    def hook(exc_type, exc_value, exc_tb):
        logging.getLogger("urc").exception(
            "Unhandled exception", exc_info=(exc_type, exc_value, exc_tb)
        )
        original(exc_type, exc_value, exc_tb)

    sys.excepthook = hook
