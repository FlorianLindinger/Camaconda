"""A company's proxy for test_company_windows.py: opens every HTTPS connection with its own certificate."""

from __future__ import annotations

import contextlib
import http.server
import select
import shutil
import socket
import ssl
import subprocess
import threading
import time
from pathlib import Path
from typing import Dict, List, Set, Tuple

IDLE_SECONDS = 120


class CompanyProxy(http.server.ThreadingHTTPServer):
    """Listens on a free port of this PC only. `folder` gets its certificates; ca.crt is the one to trust."""

    daemon_threads = True

    def __init__(self, folder: Path) -> None:
        super().__init__(("127.0.0.1", 0), _Connection)
        self.hosts: Set[str] = set()  # connections whose certificate the other side accepted
        self.refused: List[str] = []
        self._folder = folder
        self._contexts: Dict[str, ssl.SSLContext] = {}
        self._lock = threading.Lock()
        self._program = openssl()
        key = ["-newkey", "rsa:2048", "-nodes"]
        usage = ["-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign"]
        own = ["req", "-x509", *key, "-days", "2", "-subj", "/CN=PyApp Test Company CA", *usage]
        self._openssl(*own, "-keyout", "ca.key", "-out", "ca.crt")
        self._openssl("req", *key, "-subj", "/CN=proxy", "-keyout", "proxy.key", "-out", "proxy.csr")

    @property
    def port(self) -> int:
        return self.server_address[1]

    def context(self, host: str) -> ssl.SSLContext:
        """The proxy's certificate for `host`. Like many such proxies', it names no address to ask for withdrawals."""
        with self._lock:
            if host not in self._contexts:
                name = f"host{len(self._contexts)}"
                details = f"subjectAltName=DNS:{host}\nextendedKeyUsage=serverAuth\nbasicConstraints=CA:FALSE\n"
                (self._folder / f"{name}.ext").write_text(details, encoding="ascii")
                signed = ["x509", "-req", "-in", "proxy.csr", "-CA", "ca.crt", "-CAkey", "ca.key", "-days", "2"]
                number = ["-set_serial", str(time.time_ns())]
                self._openssl(*signed, *number, "-extfile", f"{name}.ext", "-out", f"{name}.crt")
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                context.load_cert_chain(str(self._folder / f"{name}.crt"), str(self._folder / "proxy.key"))
                self._contexts[host] = context
            return self._contexts[host]

    def _openssl(self, *arguments: str) -> None:
        # Fixed arguments for the OpenSSL of Git; host names come from this test's own guest.
        subprocess.run(  # noqa: S603
            [self._program, *arguments], cwd=str(self._folder), check=True, capture_output=True, timeout=60
        )


def openssl() -> str:
    """OpenSSL on PATH or the one that Git for Windows brings."""
    found = shutil.which("openssl")
    git = shutil.which("git")
    if found or git is None:
        if found:
            return found
        raise RuntimeError("openssl.exe was not found. Git for Windows brings it: winget install Git.Git")
    # git.exe is in cmd, bin or mingw64\bin of Git's folder.
    for folder in Path(git).resolve().parents:
        candidate = folder / "usr" / "bin" / "openssl.exe"
        if candidate.is_file():
            return str(candidate)
    raise RuntimeError(f"openssl.exe was not found in the folder of {git}.")


# --- Private helpers ---


class _Connection(http.server.BaseHTTPRequestHandler):
    def log_message(  # pyrefly: ignore[missing-override-decorator]
        self, format: str, *args: object
    ) -> None:
        """Say nothing: the test prints which hosts were reached."""

    def do_CONNECT(self) -> None:
        host, port = _address(self.path)
        proxy = self.server
        if not isinstance(proxy, CompanyProxy):
            raise TypeError("This handles only connections of CompanyProxy.")
        self.send_response(200)
        self.end_headers()
        self.wfile.flush()
        self.close_connection = True
        try:
            self.connection.settimeout(60)
            client = proxy.context(host).wrap_socket(self.connection, server_side=True)
        except OSError as error:  # includes ssl.SSLError
            proxy.refused.append(f"{host}: {error}")
            return
        proxy.hosts.add(host)
        trusted = ssl.create_default_context()
        trusted.minimum_version = ssl.TLSVersion.TLSv1_2
        with contextlib.suppress(OSError), client, socket.create_connection(
            (host, port), 30
        ) as connection, trusted.wrap_socket(connection, server_hostname=host) as server:
            _relay(client, server)


def _address(text: str) -> Tuple[str, int]:
    host, port = text.rsplit(":", 1)
    return host, int(port)


def _relay(client: ssl.SSLSocket, server: ssl.SSLSocket) -> None:
    """Pass data both ways in one thread: reading and writing one TLS socket in two threads can block forever."""
    other = {client: server, server: client}
    while True:
        # Decrypted data that waits inside a socket does not make select() return.
        ready = [side for side in other if side.pending()]
        ready = ready or select.select(list(other), [], [], IDLE_SECONDS)[0]
        if not ready:
            return
        for side in ready:
            side.settimeout(0)
            try:
                data = side.recv(65536)
            except ssl.SSLWantReadError:
                continue  # TLS's own messages, nothing to pass on
            if not data:
                return
            other[side].settimeout(60)
            other[side].sendall(data)
