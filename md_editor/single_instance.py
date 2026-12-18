"""Single-instance local IPC manager so opening files reuses the running Maru Note window."""

from __future__ import annotations

import json
from typing import Optional

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

DEFAULT_SERVER_NAME = "MaruNote_SingleInstance_v1"


class SingleInstanceManager(QObject):
    """Coordinates single-window file opening via QLocalServer / QLocalSocket."""

    files_received = Signal(list)

    def __init__(
        self,
        server_name: str = DEFAULT_SERVER_NAME,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.server_name = server_name
        self._server: Optional[QLocalServer] = None
        self._buffers: dict[QLocalSocket, bytearray] = {}

    def try_send_to_existing(self, paths: list[str], timeout_ms: int = 350) -> bool:
        """If another instance is listening, forward file paths and return True."""
        sock = QLocalSocket(self)
        sock.connectToServer(self.server_name)
        if not sock.waitForConnected(timeout_ms):
            sock.abort()
            return False

        payload = json.dumps({"paths": list(paths)}, ensure_ascii=False).encode("utf-8") + b"\n"
        sock.write(payload)
        sock.flush()
        sock.waitForBytesWritten(timeout_ms)
        sock.disconnectFromServer()
        if sock.state() != QLocalSocket.LocalSocketState.UnconnectedState:
            sock.waitForDisconnected(150)
        return True

    def start_server(self) -> bool:
        """Start listening as the primary Maru Note instance."""
        if self._server is not None and self._server.isListening():
            return True

        server = QLocalServer(self)
        if not server.listen(self.server_name):
            # Stale socket left by a terminated process -> remove and retry once
            QLocalServer.removeServer(self.server_name)
            if not server.listen(self.server_name):
                return False

        server.newConnection.connect(self._on_new_connection)
        self._server = server
        return True

    def _on_new_connection(self) -> None:
        if self._server is None:
            return
        while self._server.hasPendingConnections():
            sock = self._server.nextPendingConnection()
            if sock is None:
                continue
            self._buffers[sock] = bytearray()
            sock.readyRead.connect(lambda s=sock: self._on_ready_read(s))
            sock.disconnected.connect(lambda s=sock: self._on_disconnected(s))
            if sock.bytesAvailable() > 0:
                self._on_ready_read(sock)

    def _on_ready_read(self, sock: QLocalSocket) -> None:
        buf = self._buffers.setdefault(sock, bytearray())
        buf.extend(bytes(sock.readAll()))
        while b"\n" in buf:
            idx = buf.index(b"\n")
            line = bytes(buf[:idx])
            del buf[: idx + 1]
            self._process_line(line)

    def _on_disconnected(self, sock: QLocalSocket) -> None:
        buf = self._buffers.pop(sock, bytearray())
        if buf:
            self._process_line(bytes(buf))
        sock.deleteLater()

    def _process_line(self, raw_line: bytes) -> None:
        text = raw_line.decode("utf-8", errors="replace").strip()
        if not text:
            return
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return
        paths = data.get("paths") if isinstance(data, dict) else None
        if isinstance(paths, list):
            clean = [str(p) for p in paths if isinstance(p, str) and p.strip()]
            self.files_received.emit(clean)

    def close(self) -> None:
        for sock in list(self._buffers.keys()):
            try:
                sock.abort()
            except Exception:
                pass
        self._buffers.clear()
        if self._server is not None:
            try:
                self._server.close()
            except Exception:
                pass
            self._server = None
