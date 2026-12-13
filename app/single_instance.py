"""Single-instance guard with a narrow local IPC channel.

The first process owns a QLocalServer; later launches connect, ask the running
instance to show Settings (or exit) and then quit.  Local sockets keep this
fully inside the user session with no privileges and no network exposure.
"""

from __future__ import annotations

import ctypes
import getpass
import hashlib
import logging
import os
import re
import time
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from windows import native_api

log = logging.getLogger(__name__)

_ERROR_ALREADY_EXISTS = 183


def server_name() -> str:
    user = re.sub(r"[^A-Za-z0-9_.-]", "_", getpass.getuser()) or "user"
    scope = hashlib.sha1(str(Path.home()).encode("utf-8")).hexdigest()[:8]
    return f"GhostCodeAI-{user}-{scope}"


class SingleInstance(QObject):
    activated = Signal()
    shutdown_requested = Signal()

    def __init__(self, name: str | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._name = name or server_name()
        self._server: QLocalServer | None = None
        self._mutex: int | None = None

    @property
    def name(self) -> str:
        return self._name

    def acquire(self) -> bool:
        if self._server is not None:
            return True
        mutex = self._acquire_mutex()
        if mutex is None:
            log.info("Another GhostCode AI instance is already running")
            return False
        server = QLocalServer(self)
        server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        server.newConnection.connect(self._on_new_connection)
        if server.listen(self._name):
            self._server = server
            self._mutex = mutex
            log.info("Primary instance listening on %s", self._name)
            return True
        log.warning("Could not open the single-instance channel; continuing without it")
        server.deleteLater()
        self._release_mutex(mutex)
        return False

    def _acquire_mutex(self) -> int | None:
        if not native_api.IS_WINDOWS:
            return 1
        handle = native_api.kernel32.CreateMutexW(None, False, f"Local\\{self._name}")
        if not handle:
            return None
        if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
            native_api.kernel32.CloseHandle(handle)
            return None
        return int(handle)

    @staticmethod
    def _release_mutex(mutex: int | None) -> None:
        if mutex and mutex != 1 and native_api.IS_WINDOWS:
            native_api.kernel32.CloseHandle(ctypes.c_void_p(mutex))

    def notify_existing(self, command: str = "show", timeout_ms: int = 1500) -> bool:
        socket = QLocalSocket()
        socket.connectToServer(self._name)
        if not socket.waitForConnected(timeout_ms):
            log.warning("Could not reach the running instance")
            return False
        socket.write((command.strip() + "\n").encode("utf-8"))
        socket.flush()
        # Windows pipe writes are asynchronous; pump events until the payload
        # leaves this process, otherwise disconnecting would drop it.
        deadline = time.monotonic() + timeout_ms / 1000.0
        while socket.bytesToWrite() > 0 and time.monotonic() < deadline:
            QCoreApplication.processEvents()
            time.sleep(0.005)
        drained = socket.bytesToWrite() == 0
        if not drained:
            log.warning("Could not deliver the IPC command")
        socket.disconnectFromServer()
        if socket.state() != QLocalSocket.LocalSocketState.UnconnectedState:
            socket.waitForDisconnected(timeout_ms)
        return drained

    def close(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None
        self._release_mutex(self._mutex)
        self._mutex = None

    def _on_new_connection(self) -> None:
        if self._server is None:
            return
        while self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            if socket is None:
                continue
            socket.readyRead.connect(lambda s=socket: self._read(s))
            socket.disconnected.connect(socket.deleteLater)
            # The client may already have written before we attached readyRead.
            self._read(socket)

    def _read(self, socket: QLocalSocket) -> None:
        if socket.property("ghostcode_handled"):
            return
        if not socket.bytesAvailable():
            return
        payload = bytes(socket.readAll()).decode("utf-8", errors="replace").strip()
        if not payload:
            return
        socket.setProperty("ghostcode_handled", True)
        log.info("IPC command received: %s", payload)
        if payload == "show":
            self.activated.emit()
        elif payload == "exit":
            self.shutdown_requested.emit()
        socket.disconnectFromServer()
