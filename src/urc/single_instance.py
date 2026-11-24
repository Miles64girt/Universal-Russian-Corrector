"""Single-instance guard using QLocalServer/QLocalSocket."""
from __future__ import annotations

import logging

from PySide6.QtNetwork import QLocalServer, QLocalSocket

log = logging.getLogger(__name__)


class SingleInstance:
    def __init__(self, name: str = "UniversalRussianCorrector-1") -> None:
        self.name = name
        self.server: QLocalServer | None = None
        self._primary = False

    def try_acquire(self) -> bool:
        socket = QLocalSocket()
        socket.connectToServer(self.name)
        if socket.waitForConnected(300):
            socket.write(b"activate\n")
            socket.flush()
            socket.waitForBytesWritten(300)
            socket.disconnectFromServer()
            self._primary = False
            return False

        QLocalServer.removeServer(self.name)
        self.server = QLocalServer()
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not self.server.listen(self.name):
            log.warning("Could not start single-instance server: %s", self.server.errorString())
            self._primary = True
            return True
        self._primary = True
        return True

    @property
    def is_primary(self) -> bool:
        return self._primary

    def close(self) -> None:
        if self.server:
            self.server.close()
            QLocalServer.removeServer(self.name)
            self.server = None
