"""The browser terminal's web server: the page, its files, and one WebSocket per open page.

Serves web/ from 127.0.0.1 behind the secret key in the address; only that page may connect.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import http.server
import json
import socket
import struct
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Optional, Set, Tuple

if TYPE_CHECKING:
    from .terminal_session import Session

STATIC_DIR = Path(__file__).resolve().parent / "web"
# Files the page may load; everything else is 404. Content types are fixed here, not guessed.
STATIC_FILES = {
    "xterm.js": "text/javascript; charset=utf-8",
    "xterm.css": "text/css; charset=utf-8",
    "addon-fit.js": "text/javascript; charset=utf-8",
    "addon-web-links.js": "text/javascript; charset=utf-8",
    "addon-search.js": "text/javascript; charset=utf-8",
    "terminal.js": "text/javascript; charset=utf-8",
}
ICON_TYPES = {".ico": "image/x-icon", ".png": "image/png"}

# Largest WebSocket message accepted from the page (a big paste); larger ones close the socket.
MAX_MESSAGE_BYTES = 8_000_000
WEBSOCKET_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


# ---------------------------------------------------------------- WebSocket (RFC 6455, server side)


class WebSocketClosed(Exception):
    pass


class WebSocket:
    """The server end of one WebSocket connection: whole messages in, frames out."""

    def __init__(self, connection: socket.socket) -> None:
        self._socket = connection
        self._send_lock = threading.Lock()

    def _receive_exactly(self, count: int) -> bytes:
        data = bytearray()
        while len(data) < count:
            chunk = self._socket.recv(count - len(data))
            if not chunk:
                raise WebSocketClosed()
            data.extend(chunk)
        return bytes(data)

    def receive(self) -> Tuple[int, bytes]:
        """The next text (1) or binary (2) message; answers pings, raises WebSocketClosed at the end."""
        message = bytearray()
        message_opcode = 0
        while True:
            first, second = self._receive_exactly(2)
            opcode = first & 0x0F
            length = second & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._receive_exactly(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._receive_exactly(8))[0]
            if not second & 0x80 or length > MAX_MESSAGE_BYTES:
                raise WebSocketClosed()  # browsers always mask; anything else is not a browser
            mask = self._receive_exactly(4)
            payload = self._unmask(self._receive_exactly(length), mask)
            if opcode == 0x8:
                with contextlib.suppress(OSError):
                    self.send(0x8, payload[:2])
                raise WebSocketClosed()
            if opcode == 0x9:
                self.send(0xA, payload)
                continue
            if opcode == 0xA:
                continue
            if opcode in (0x1, 0x2):
                message_opcode = opcode
                message = bytearray()
            message.extend(payload)
            if len(message) > MAX_MESSAGE_BYTES:
                raise WebSocketClosed()
            if first & 0x80:  # FIN: the message is complete
                return message_opcode, bytes(message)

    @staticmethod
    def _unmask(payload: bytes, mask: bytes) -> bytes:
        if not payload:
            return payload
        # One big-integer XOR instead of a Python loop per byte: pastes can be megabytes.
        repeated = (mask * (len(payload) // 4 + 1))[: len(payload)]
        value = int.from_bytes(payload, "little") ^ int.from_bytes(repeated, "little")
        return value.to_bytes(len(payload), "little")

    def send(self, opcode: int, payload: bytes) -> None:
        length = len(payload)
        if length < 126:
            header = struct.pack("!BB", 0x80 | opcode, length)
        elif length < 65536:
            header = struct.pack("!BBH", 0x80 | opcode, 126, length)
        else:
            header = struct.pack("!BBQ", 0x80 | opcode, 127, length)
        with self._send_lock:
            self._socket.sendall(header + payload)

    def send_json(self, message: Dict[str, Any]) -> None:
        self.send(0x1, json.dumps(message).encode("utf-8"))

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self.send(0x8, struct.pack("!H", 1000))
        with contextlib.suppress(OSError):
            self._socket.shutdown(socket.SHUT_RDWR)


# ---------------------------------------------------------------- HTTP


def make_handler(session: Session, token: str, hosts: Set[str]) -> type:
    """A request handler class bound to this session; every path starts with /<token>/.

    hosts: the accepted values of the Host header ("name:port"), filled in once the port is known.
    """
    prefix = "/" + token + "/"

    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "BrowserTerminal"
        sys_version = ""

        # typing.override requires Python 3.12; keep this override dependency-free on 3.8.
        def log_message(self, format: str, *args: Any) -> None:  # pyrefly: ignore[missing-override-decorator]
            """No request log: this process's output goes to the run's bootstrap.log."""

        def _host(self) -> str:
            """The Host header when it names this server, else "".

            Any other name would be a web page that uses DNS rebinding to reach this port.
            """
            host = self.headers.get("Host", "")
            return host if host in hosts else ""

        def _reply(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                f"font-src 'self' data:; connect-src ws://{self._host()}; base-uri 'none'; form-action 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if not self._host():
                self._reply(404, b"Not found", "text/plain")
                return
            if not self.path.startswith(prefix):
                # E.g. a bookmark without the key: say what is missing, never what the key is.
                self._reply(404, b"Not found. Open the terminal's full address, including its key.", "text/plain")
                return
            name = self.path[len(prefix) :].split("?", 1)[0]
            if name in ("", "index.html"):
                self._reply(200, self._page(), "text/html; charset=utf-8")
            elif name in STATIC_FILES:
                self._reply(200, (STATIC_DIR / name).read_bytes(), STATIC_FILES[name])
            elif name == "icon":
                self._icon()
            elif name == "ws":
                self._websocket()
            else:
                self._reply(404, b"Not found", "text/plain")

        def _page(self) -> bytes:
            page = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
            # Inside <script type="application/json">: "</" must not end the element.
            data = json.dumps(session.page_settings()).replace("</", "<\\/")
            return page.replace("__BROWSER_TERMINAL_CONFIG__", data).encode("utf-8")

        def _icon(self) -> None:
            path = Path(session.icon_path)
            content_type = ICON_TYPES.get(path.suffix.lower())
            try:
                body = path.read_bytes() if content_type else b""
            except OSError:
                body = b""
            if body and content_type:
                self._reply(200, body, content_type)
            else:
                self._reply(404, b"Not found", "text/plain")

        def _websocket(self) -> None:
            key = self.headers.get("Sec-WebSocket-Key", "")
            # Only this page may connect: a page of another site in the same browser sends its own Origin.
            if (
                self.headers.get("Upgrade", "").lower() != "websocket"
                or not self._host()
                or self.headers.get("Origin") != "http://" + self._host()
                or not key
            ):
                self._reply(403, b"Forbidden", "text/plain")
                return
            # RFC 6455 prescribes SHA-1 for this handshake value; it protects nothing.
            # (usedforsecurity=False would say so, but needs Python 3.9.)
            digest = hashlib.sha1((key + WEBSOCKET_GUID).encode("ascii")).digest()  # noqa: S324
            accept = base64.b64encode(digest).decode("ascii")
            self.send_response(101, "Switching Protocols")
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", accept)
            self.end_headers()
            self.wfile.flush()
            self.close_connection = True
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            client = WebSocket(self.connection)
            try:
                session.connect(client)
                while True:
                    opcode, payload = client.receive()
                    session.receive(opcode, payload)
            except (WebSocketClosed, OSError):
                pass
            finally:
                session.disconnect(client)
                client.close()

    return Handler


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128  # for a socket of its own; see REQUEST_QUEUE_SIZE in opener.py
    # Never share the port with another process (SO_REUSEADDR would allow that on Windows).
    allow_reuse_address = False


def start_server(port: int, handler: type, listener: Optional[socket.socket] = None) -> Server:
    """The server on 127.0.0.1: on port, else the next free of the following 20, else any free port.

    A fixed port keeps a bookmarked address valid; a second instance of the same program then
    gets the next one. listener: a socket already listening (opener.listen), used instead.
    """
    if listener is not None:
        server = Server(listener.getsockname(), handler, bind_and_activate=False)
        server.socket.close()
        server.socket = listener
        # What HTTPServer.server_bind() would have set.
        host, server.server_port = listener.getsockname()[:2]
        server.server_name = socket.getfqdn(host)
        server.server_address = listener.getsockname()
        return server
    if port:
        for candidate in range(port, min(port + 21, 65536)):
            try:
                return Server(("127.0.0.1", candidate), handler)
            except OSError:  # in use
                continue
    return Server(("127.0.0.1", 0), handler)
