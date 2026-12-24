"""HTTP/1.1 GET over a SOCKS5 stream. GET only, by construction.

There is no code path in sirr that sends POST/PUT/PATCH/DELETE, no code path
that sends cookies or credentials, and no code path that writes a response
body to disk. The body is parsed in memory and reduced to text for the index.
"""
import ssl
import time
from urllib.parse import urljoin, urlsplit

from . import socks5


class FetchError(Exception):
    """A request could not be completed."""


class Response:
    __slots__ = ("url", "status", "headers", "body", "elapsed", "byte_count", "truncated")

    def __init__(self, url, status, headers, body, elapsed, byte_count, truncated=False):
        self.url = url
        self.status = status
        self.headers = headers
        self.body = body
        self.elapsed = elapsed
        self.byte_count = byte_count
        self.truncated = truncated

    @property
    def content_type(self):
        return (self.headers.get("content-type") or "").split(";")[0].strip().lower()

    @property
    def text(self):
        charset = "utf-8"
        raw = self.headers.get("content-type") or ""
        if "charset=" in raw:
            charset = raw.split("charset=")[-1].split(";")[0].strip().strip('"') or "utf-8"
        try:
            return self.body.decode(charset, "replace")
        except LookupError:
            return self.body.decode("utf-8", "replace")


class _Reader:
    def __init__(self, sock, limit):
        self.sock = sock
        self.buf = b""
        self.limit = limit
        self.taken = 0

    def _fill(self):
        data = self.sock.recv(65536)
        if not data:
            return False
        self.buf += data
        return True

    def read_until(self, sep, cap=131072):
        while sep not in self.buf:
            if not self._fill():
                break
            if len(self.buf) > cap:
                break
        i = self.buf.find(sep)
        if i < 0:
            out, self.buf = self.buf, b""
            return out
        out, self.buf = self.buf[:i], self.buf[i + len(sep):]
        return out

    def read_exact(self, n):
        while len(self.buf) < n:
            if not self._fill():
                break
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def read_body(self, headers):
        """Read the body, honouring chunked encoding and the byte cap."""
        if (headers.get("transfer-encoding") or "").lower().find("chunked") >= 0:
            return self._read_chunked()
        length = headers.get("content-length")
        if length and length.isdigit():
            want = min(int(length), self.limit)
            data = self.read_exact(want)
            return data, int(length) > self.limit
        return self._read_to_eof()

    def _read_chunked(self):
        parts = []
        total = 0
        while True:
            line = self.read_until(b"\r\n", cap=1024)
            if not line:
                break
            try:
                size = int(line.split(b";")[0].strip(), 16)
            except ValueError:
                break
            if size == 0:
                break
            chunk = self.read_exact(size)
            total += len(chunk)
            if total > self.limit:
                parts.append(chunk[: max(0, self.limit - (total - len(chunk)))])
                return b"".join(parts), True
            parts.append(chunk)
            self.read_exact(2)
        return b"".join(parts), False

    def _read_to_eof(self):
        parts = [self.buf]
        self.buf = b""
        total = sum(len(p) for p in parts)
        while total < self.limit:
            data = self.sock.recv(65536)
            if not data:
                return b"".join(parts), False
            parts.append(data)
            total += len(data)
        return b"".join(parts)[: self.limit], True


def request(url, cfg, timeout=None):
    """GET a URL through cfg's SOCKS5 proxy. Returns a Response."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise FetchError("scheme %r is not allowed" % parts.scheme)
    if not parts.hostname:
        raise FetchError("no host in %r" % url)
    host = parts.hostname
    port = parts.port or (443 if parts.scheme == "https" else 80)
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query

    started = time.time()
    timeout = cfg.timeout if timeout is None else timeout
    try:
        sock = socks5.connect(host, port, cfg.socks_host, cfg.socks_port,
                              cfg.socks_user, cfg.socks_pass, timeout)
    except (socks5.SocksError, OSError) as exc:
        raise FetchError("proxy connection to %s failed: %s" % (host, exc))
    try:
        if parts.scheme == "https":
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
        req = (
            "GET %s HTTP/1.1\r\n"
            "Host: %s\r\n"
            "User-Agent: %s\r\n"
            "Accept: text/html,application/xhtml+xml,text/plain;q=0.8,*/*;q=0.5\r\n"
            "Accept-Encoding: identity\r\n"
            "Connection: close\r\n"
            "\r\n"
        ) % (path, host, cfg.user_agent)
        sock.sendall(req.encode("latin-1"))
        reader = _Reader(sock, cfg.max_body_bytes)
        head = reader.read_until(b"\r\n\r\n")
        if not head:
            raise FetchError("empty response")
        lines = head.split(b"\r\n")
        try:
            status = int(lines[0].split()[1])
        except (IndexError, ValueError):
            raise FetchError("malformed status line")
        headers = {}
        for line in lines[1:]:
            if b":" not in line:
                continue
            k, v = line.split(b":", 1)
            headers[k.decode("latin-1").strip().lower()] = v.decode("latin-1").strip()
        body, truncated = reader.read_body(headers)
    except FetchError:
        raise
    except OSError as exc:
        raise FetchError("read failed: %s" % exc)
    finally:
        try:
            sock.close()
        except OSError:
            pass

    return Response(url, status, headers, body, time.time() - started,
                    int(headers.get("content-length") or len(body)), truncated)


def fetch(url, cfg, max_redirects=None, on_hop=None):
    """GET a URL, following redirects (each hop is reported to on_hop)."""
    max_redirects = cfg.follow_redirects if max_redirects is None else max_redirects
    current = url
    for _ in range(max_redirects + 1):
        if on_hop is not None:
            on_hop(current)
        resp = request(current, cfg)
        if resp.status in (301, 302, 303, 307, 308):
            location = resp.headers.get("location")
            if not location:
                return resp
            current = urljoin(current, location)
            continue
        return resp
    raise FetchError("too many redirects")
