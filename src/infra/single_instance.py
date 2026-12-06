"""Version-aware single-instance guard using QLocalServer / QLocalSocket."""

from __future__ import annotations

import time
from typing import Callable, Optional

from PyQt5.QtCore import QObject
from PyQt5.QtNetwork import QLocalServer, QLocalSocket


class SingleInstanceGuard(QObject):
    """Ensures one interactive instance runs; newer versions cleanly replace older ones."""

    def __init__(self, server_name: str, version: str = "2.0.0", parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.server_name = server_name
        self.version = version
        self._server: Optional[QLocalServer] = None
        self._on_activate: Optional[Callable[[], None]] = None
        self._on_replace: Optional[Callable[[], None]] = None

    def try_acquire(
        self,
        on_activate: Optional[Callable[[], None]] = None,
        on_replace: Optional[Callable[[], None]] = None,
        force_replace: bool = False,
    ) -> bool:
        self._on_activate = on_activate
        self._on_replace = on_replace

        probe = QLocalSocket()
        probe.connectToServer(self.server_name)
        if probe.waitForConnected(250):
            payload = b"REPLACE" if force_replace else f"ACTIVATE:{self.version}".encode("utf-8")
            probe.write(payload)
            probe.flush()
            probe.waitForBytesWritten(250)
            resp = b""
            if probe.waitForReadyRead(300):
                resp = bytes(probe.readAll())
            probe.disconnectFromServer()
            if resp.startswith(b"REPLACING"):
                time.sleep(0.45)
            elif not force_replace:
                return False

        QLocalServer.removeServer(self.server_name)
        server = QLocalServer(self)
        if not server.listen(self.server_name):
            return True
        server.newConnection.connect(self._handle_new_connection)
        self._server = server
        return True

    def _handle_new_connection(self) -> None:
        if self._server is None:
            return
        sock = self._server.nextPendingConnection()
        if sock is None:
            return
        msg = ""
        if sock.waitForReadyRead(200):
            msg = bytes(sock.readAll()).decode("utf-8", errors="ignore").strip()

        other_ver = msg.split(":", 1)[1] if ":" in msg else ""
        if (msg == "REPLACE" or (other_ver and other_ver != self.version)) and self._on_replace is not None:
            sock.write(b"REPLACING")
            sock.flush()
            sock.waitForBytesWritten(150)
            sock.close()
            sock.deleteLater()
            self.release()
            self._on_replace()
            return

        sock.write(b"OK")
        sock.flush()
        sock.waitForBytesWritten(150)
        sock.close()
        sock.deleteLater()
        if self._on_activate is not None:
            self._on_activate()

    def release(self) -> None:
        if self._server is not None:
            try:
                self._server.close()
            except Exception:
                pass
            self._server = None
