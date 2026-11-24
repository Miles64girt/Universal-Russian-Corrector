from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


@pytest.fixture(scope="session", autouse=True)
def session_data_dir(tmp_path_factory):
    """Keep settings, logs and LanguageTool config out of the real %APPDATA%."""
    path = tmp_path_factory.mktemp("urc-session-data")
    old = os.environ.get("URC_DATA_DIR")
    os.environ["URC_DATA_DIR"] = str(path)
    yield path
    if old is None:
        os.environ.pop("URC_DATA_DIR", None)
    else:
        os.environ["URC_DATA_DIR"] = old


@pytest.fixture()
def temp_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("URC_DATA_DIR", str(tmp_path / "data"))
    return tmp_path / "data"


@pytest.fixture(scope="session")
def lt_url() -> str:
    """Use URC_LT_URL when supplied, otherwise start the bundled local server."""
    from urc.correction.lt_client import LanguageToolClient

    env_url = os.environ.get("URC_LT_URL")
    if env_url:
        client = LanguageToolClient(env_url)
        if not client.health():
            pytest.skip("URC_LT_URL задан, но сервер недоступен")
        return env_url

    from urc.lt_manager import LanguageToolManager

    manager = LanguageToolManager()
    if not manager.available:
        pytest.skip("Компоненты LanguageTool/JRE не найдены в resources/")
    manager.start_async()
    try:
        if not manager.wait_ready(timeout=40.0):
            status = manager.status
            pytest.skip(f"LanguageTool не запустился: {status.message} {status.detail}")
        assert manager.client is not None
        yield manager.client.base_url
    finally:
        manager.stop()
