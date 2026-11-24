"""Lifecycle management for the bundled local LanguageTool server."""
from __future__ import annotations

import logging
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .correction.lt_client import LanguageToolClient
from .paths import app_dir, lt_config_path, logs_dir, resource_dir
from .windows.job import KillOnCloseJob

log = logging.getLogger(__name__)


@dataclass
class EngineStatus:
    state: str = "starting"  # starting | ready | unavailable | error | stopped
    version: str = ""
    message: str = "Локальный движок запускается…"
    port: int | None = None
    detail: str = ""

    @property
    def ready(self) -> bool:
        return self.state == "ready"


def _find_lt_root() -> Path | None:
    bases = [
        resource_dir() / "languagetool",
        app_dir() / "languagetool",
        Path(__file__).resolve().parents[2] / "resources" / "languagetool",
    ]
    for base in bases:
        if not base.is_dir():
            continue
        direct = base / "languagetool-server.jar"
        if direct.is_file():
            return base
        for child in sorted(base.iterdir(), reverse=True):
            if child.is_dir() and (child / "languagetool-server.jar").is_file():
                return child
    return None


def _find_java() -> Path | None:
    candidates: list[Path] = []
    for root in (
        resource_dir() / "jre",
        app_dir() / "jre",
        Path(__file__).resolve().parents[2] / "resources" / "jre",
    ):
        candidates.extend([root / "bin" / "javaw.exe", root / "bin" / "java.exe"])
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        candidates.extend(
            [Path(java_home) / "bin" / "javaw.exe", Path(java_home) / "bin" / "java.exe"]
        )
    for name in ("javaw.exe", "java.exe"):
        found = shutil.which(name)
        if found:
            candidates.append(Path(found))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _version_from_root(root: Path) -> str:
    match = re.search(r"LanguageTool-(\d+(?:\.\d+)*)", root.name)
    return match.group(1) if match else ""


class LanguageToolManager:
    """Starts a hidden Java process and exposes a localhost-only client."""

    def __init__(self) -> None:
        self.lt_root = _find_lt_root()
        self.java = _find_java()
        self.process: subprocess.Popen[bytes] | None = None
        self.client: LanguageToolClient | None = None
        self.status = EngineStatus()
        self._lock = threading.RLock()
        self._ready = threading.Event()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._stderr_handle = None
        self._status_callback: Callable[[EngineStatus], None] | None = None
        self._last_error = ""
        self._job: KillOnCloseJob | None = None

    @property
    def available(self) -> bool:
        return self.lt_root is not None and self.java is not None

    def _set_status(
        self,
        state: str,
        message: str,
        *,
        port: int | None = None,
        detail: str = "",
    ) -> None:
        with self._lock:
            self.status = EngineStatus(
                state=state,
                version=self.status.version,
                message=message,
                port=port if port is not None else self.status.port,
                detail=detail,
            )
            status = self.status
        callback = self._status_callback
        if callback:
            try:
                callback(status)
            except Exception:
                log.exception("Engine status callback failed")

    def start_async(self, callback: Callable[[EngineStatus], None] | None = None) -> None:
        self._status_callback = callback
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run, name="LanguageToolManager", daemon=True
        )
        self._thread.start()

    def _run(self) -> None:
        try:
            self._start_process()
            if self._wait_until_ready(timeout=25.0):
                with self._lock:
                    version = self.status.version
                self._ready.set()
                self._set_status(
                    "ready",
                    f"LanguageTool {version} готов".strip() if version else "LanguageTool готов",
                    port=self.status.port,
                )
                log.info(
                    "LanguageTool ready on 127.0.0.1:%s (version %s)",
                    self.status.port,
                    version or "?",
                )
                self._monitor()
            else:
                if self._stop_event.is_set():
                    return
                self._set_status(
                    "error",
                    "Не удалось запустить локальный LanguageTool",
                    detail=self._last_error,
                )
        except Exception as exc:
            log.exception("LanguageTool manager failed")
            self._set_status(
                "error",
                "Ошибка локального LanguageTool",
                detail=str(exc)[:300],
            )
        finally:
            if not self._ready.is_set():
                self.client = None

    def _start_process(self) -> None:
        if not self.lt_root:
            self._set_status(
                "unavailable",
                "Компоненты LanguageTool не найдены",
                detail="Переустановите приложение или укажите папку ресурсов.",
            )
            return
        if not self.java:
            self._set_status(
                "unavailable",
                "Не найдена Java для локального движка",
                detail="Установите Java 17+ или переустановите приложение.",
            )
            return
        self._set_status("starting", "Запускаю локальный LanguageTool…")
        port = _free_port()
        config = self._write_config()
        root = self.lt_root
        jar = root / "languagetool-server.jar"
        java = self.java
        log_path = logs_dir() / "languagetool.log"
        try:
            self._stderr_handle = open(log_path, "ab", buffering=0)
        except OSError:
            self._stderr_handle = None
        creationflags = 0
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        cmd = [
            str(java),
            # A single desktop user never needs a large heap: the Russian rule
            # set fits comfortably in 512 MB, and the lower cap keeps the
            # application light when it idles in the notification area.
            "-Xms64m",
            "-Xmx448m",
            "-XX:MaxMetaspaceSize=176m",
            "-XX:+UseSerialGC",
            "-cp",
            str(jar),
            "org.languagetool.server.HTTPServer",
            "--port",
            str(port),
            "--config",
            str(config),
        ]
        log.info(
            "Starting LanguageTool: java=%s, root=%s, port=%s",
            java.name,
            root.name,
            port,
        )
        try:
            self.process = subprocess.Popen(
                cmd,
                cwd=str(root),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=self._stderr_handle or subprocess.DEVNULL,
                creationflags=creationflags,
            )
        except OSError as exc:
            self._last_error = str(exc)
            raise
        self._job = KillOnCloseJob()
        if self.process and self._job:
            self._job.assign(self.process.pid)
        self.client = LanguageToolClient(f"http://127.0.0.1:{port}")
        self._set_status(
            "starting",
            "Локальный LanguageTool запускается…",
            port=port,
        )
        version = _version_from_root(root)
        with self._lock:
            self.status.version = version

    def _wait_until_ready(self, timeout: float) -> bool:
        started = time.monotonic()
        while time.monotonic() - started < timeout:
            if self._stop_event.is_set():
                return False
            if self.process and self.process.poll() is not None:
                self._last_error = f"Процесс завершился с кодом {self.process.returncode}"
                return False
            if self.client and self.client.health():
                return True
            time.sleep(0.35)
        self._last_error = "Истекло время ожидания запуска (25 с)"
        return False

    def _monitor(self) -> None:
        while not self._stop_event.wait(2.0):
            process = self.process
            if process and process.poll() is not None:
                log.warning("LanguageTool exited with code %s", process.returncode)
                self._ready.clear()
                self._set_status(
                    "error",
                    "Локальный LanguageTool остановился",
                    detail=f"Код завершения {process.returncode}",
                )
                return

    def _write_config(self) -> Path:
        path = lt_config_path()
        content = "\n".join(
            [
                "maxTextLength=20000",
                "maxTextHardLength=60000",
                # The corrector is a single-user desktop tool; one check thread
                # keeps the JVM footprint at a minimum.
                "maxCheckThreads=1",
                "cacheSize=200",
                "cacheTTLSeconds=300",
                "requestLimit=1200",
                "requestLimitPeriodInSeconds=60",
                "maxWorkQueueSize=20",
                "",
            ]
        )
        path.write_text(content, encoding="ascii")
        return path

    def wait_ready(self, timeout: float = 0.0) -> bool:
        if timeout <= 0:
            return self._ready.is_set()
        return self._ready.wait(timeout)

    @property
    def is_ready(self) -> bool:
        return self._ready.is_set()

    def stop(self) -> None:
        self._stop_event.set()
        process = self.process
        if process and process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=4)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    process.kill()
                    process.wait(timeout=2)
                except (OSError, subprocess.TimeoutExpired):
                    pass
        self.process = None
        self.client = None
        self._ready.clear()
        if self._job:
            self._job.close()
            self._job = None
        if self._stderr_handle:
            try:
                self._stderr_handle.close()
            except OSError:
                pass
            self._stderr_handle = None
        self._set_status("stopped", "Локальный движок остановлен")
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=3)
        self._thread = None
