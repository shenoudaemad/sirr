"""A tiny SOCKS5 proxy + static web server used to verify sirr without Tor.

It speaks enough SOCKS5 (RFC 1928, no-auth) to accept CONNECT requests, then
serves files from tests/fixtures/hosts/<hostname>/<path>. Every request is
logged with its method, host, path and timestamp so the test suite can assert
that sirr only ever sent GETs, respected the per-host cap and kept its delay.
"""
import os
import socket
import struct
import threading
import time
from datetime import datetime, timezone

MIME = {".html": "text/html; charset=utf-8", ".txt": "text/plain; charset=utf-8",
        ".json": "application/json", ".css": "text/css"}


def _recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("closed")
        buf += chunk
    return buf


class Socks5FixtureServer:
    def __init__(self, root, host="127.0.0.1", port=0):
        self.root = os.path.abspath(root)
        self.host = host
        self.requests = []          # dicts: ts, monotonic, method, host, path, status
        self.lock = threading.Lock()
        self._stop = False
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((host, port))
        self.sock.listen(64)
        self.port = self.sock.getsockname()[1]
        self.thread = None

    # -- lifecycle ----------------------------------------------------
    def start(self):
        self.thread = threading.Thread(target=self._accept_loop, daemon=True)
        self.thread.start()
        return self

    def stop(self):
        self._stop = True
        try:
            self.sock.close()
        except OSError:
            pass

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()

    # -- server -------------------------------------------------------
    def _accept_loop(self):
        while not self._stop:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn):
        try:
            conn.settimeout(10)
            ver, nmethods = _recv_exact(conn, 2)
            if ver != 5:
                return
            _recv_exact(conn, nmethods)
            conn.sendall(b"\x05\x00")
            ver, cmd, _, atyp = _recv_exact(conn, 4)
            if atyp == 3:
                length = _recv_exact(conn, 1)[0]
                host = _recv_exact(conn, length).decode("ascii", "replace")
            elif atyp == 1:
                host = socket.inet_ntoa(_recv_exact(conn, 4))
            else:
                host = "unknown"
            port = struct.unpack(">H", _recv_exact(conn, 2))[0]
            conn.sendall(b"\x05\x00\x00\x01" + socket.inet_aton("127.0.0.1") + struct.pack(">H", 0))
            self._serve_http(conn, host, port)
        except (OSError, ConnectionError):
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _serve_http(self, conn, host, port):
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = conn.recv(4096)
            if not chunk:
                return
            data += chunk
        head = data.split(b"\r\n\r\n", 1)[0].decode("latin-1")
        lines = head.split("\r\n")
        method, path, _ = (lines[0].split(" ") + ["", ""])[:3]
        path = path.split("?")[0]

        status, body, ctype = self._lookup(host, path)
        with self.lock:
            self.requests.append({
                "ts": datetime.now(timezone.utc).isoformat(),
                "monotonic": time.monotonic(),
                "method": method,
                "host": host,
                "port": port,
                "path": path,
                "status": status,
            })
        payload = body.encode("utf-8")
        response = (
            "HTTP/1.1 %d %s\r\nContent-Type: %s\r\nContent-Length: %d\r\n"
            "Connection: close\r\n\r\n" % (status, "OK" if status == 200 else "Not Found",
                                           ctype, len(payload))
        ).encode("latin-1") + payload
        conn.sendall(response)

    def _lookup(self, host, path):
        base = os.path.join(self.root, "hosts", host)
        if not os.path.isdir(base):
            return 404, "<h1>404 unknown host</h1>", "text/html; charset=utf-8"
        rel = path.lstrip("/") or "index.html"
        candidate = os.path.join(base, rel)
        if os.path.isdir(candidate):
            candidate = os.path.join(candidate, "index.html")
        if not os.path.exists(candidate) and not os.path.splitext(candidate)[1]:
            if os.path.exists(candidate + ".html"):
                candidate += ".html"
        if not os.path.isfile(candidate):
            return 404, "<h1>404</h1>", "text/html; charset=utf-8"
        with open(candidate, "r", encoding="utf-8") as fh:
            return 200, fh.read(), MIME.get(os.path.splitext(candidate)[1],
                                            "text/html; charset=utf-8")

    # -- assertions helpers -------------------------------------------
    def requests_for(self, host):
        with self.lock:
            return [r for r in self.requests if r["host"] == host]

    def methods(self):
        with self.lock:
            return {r["method"] for r in self.requests}
