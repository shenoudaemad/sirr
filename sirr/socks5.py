"""A minimal SOCKS5 client (RFC 1928 + RFC 1929), standard library only.

Tor exposes a SOCKS5 listener (9050 by default). Point sirr at it with
--socks-host/--socks-port and every request leaves through it.
"""
import socket
import struct


class SocksError(Exception):
    """SOCKS5 negotiation failed."""


def _recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise SocksError("connection closed during SOCKS5 negotiation")
        buf += chunk
    return buf


def connect(host, port, socks_host="127.0.0.1", socks_port=9050,
            username="", password="", timeout=20.0):
    """Open a TCP stream to host:port through a SOCKS5 proxy."""
    sock = socket.create_connection((socks_host, socks_port), timeout=timeout)
    sock.settimeout(timeout)
    try:
        if username:
            sock.sendall(b"\x05\x02\x00\x02")
        else:
            sock.sendall(b"\x05\x01\x00")
        ver, method = _recv_exact(sock, 2)
        if ver != 5:
            raise SocksError("proxy is not SOCKS5")
        if method == 2:
            if not username:
                raise SocksError("proxy wants username/password but none given")
            u = username.encode("utf-8")
            p = password.encode("utf-8")
            sock.sendall(b"\x01" + bytes([len(u)]) + u + bytes([len(p)]) + p)
            _, status = _recv_exact(sock, 2)
            if status != 0:
                raise SocksError("SOCKS5 username/password rejected")
        elif method != 0:
            raise SocksError("no acceptable SOCKS5 auth method (got 0x%02x)" % method)

        host_bytes = host.encode("idna")
        request = b"\x05\x01\x00\x03" + bytes([len(host_bytes)]) + host_bytes + struct.pack(">H", port)
        sock.sendall(request)

        ver, rep, _, atyp = _recv_exact(sock, 4)
        if ver != 5:
            raise SocksError("bad SOCKS5 reply version")
        if rep != 0:
            raise SocksError("SOCKS5 connect failed: %s" % _REPLIES.get(rep, "code %d" % rep))
        if atyp == 1:
            _recv_exact(sock, 4)
        elif atyp == 3:
            length = _recv_exact(sock, 1)[0]
            _recv_exact(sock, length)
        elif atyp == 4:
            _recv_exact(sock, 16)
        else:
            raise SocksError("bad SOCKS5 address type")
        _recv_exact(sock, 2)
        return sock
    except Exception:
        sock.close()
        raise


_REPLIES = {
    1: "general failure",
    2: "connection not allowed by ruleset",
    3: "network unreachable",
    4: "host unreachable",
    5: "connection refused",
    6: "TTL expired",
    7: "command not supported",
    8: "address type not supported",
}
