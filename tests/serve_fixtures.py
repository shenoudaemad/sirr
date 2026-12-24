"""Run the SOCKS5 fixture proxy on a fixed port, for demos and manual testing.

    python3 -m tests.serve_fixtures --port 19050 --root tests/fixtures
"""
import argparse
import sys
import time

from .socks5_server import Socks5FixtureServer


def main(argv=None):
    parser = argparse.ArgumentParser(description="SOCKS5 + static fixture server")
    parser.add_argument("--port", type=int, default=19050)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--root", default="tests/fixtures")
    args = parser.parse_args(argv)
    server = Socks5FixtureServer(args.root, args.host, args.port).start()
    print("SOCKS5 fixture proxy on %s:%d serving %s" % (args.host, server.port, args.root),
          flush=True)
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        server.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
