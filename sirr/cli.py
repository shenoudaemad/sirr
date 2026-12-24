"""sirr command line: crawl, index, search, stats, alerts, changes, export, verify, doctor."""
import argparse
import json
import os
import shutil
import socket
import sys
import time
from urllib.parse import urlsplit

from . import __version__, crawler, export, httpc, safety, search, socks5, tui
from .config import Config
from .store import Store

DDG_ONION = "duckduckgogg42xjoc72x3sjasowoarfbgcmvfimaftt6twagswzczad.onion"


def add_common(parser):
    parser.add_argument("--db", default="sirr.db", help="SQLite index path (default: sirr.db)")
    parser.add_argument("--audit", default="audit.jsonl",
                        help="JSONL audit log path (default: audit.jsonl)")
    parser.add_argument("--socks-host", default="127.0.0.1")
    parser.add_argument("--socks-port", type=int, default=9050,
                        help="Tor SOCKS5 port (9050 for tor daemon, 9150 for Tor Browser)")
    parser.add_argument("--socks-user", default="")
    parser.add_argument("--socks-pass", default="")
    parser.add_argument("--timeout", type=float, default=20.0)


def config_from(args):
    return Config(
        socks_host=args.socks_host, socks_port=args.socks_port,
        socks_user=getattr(args, "socks_user", ""),
        socks_pass=getattr(args, "socks_pass", ""),
        timeout=getattr(args, "timeout", 20.0),
        max_pages=getattr(args, "max_pages", 50),
        max_per_host=getattr(args, "max_per_host", 20),
        max_depth=getattr(args, "max_depth", 3),
        delay=getattr(args, "delay", 2.0),
        db=args.db, audit=args.audit,
        only_onion=not getattr(args, "any_host", False),
    )


def open_store(args):
    return Store(args.db, audit_path=args.audit)


# ---------------------------------------------------------------- crawl
def cmd_crawl(args):
    cfg = config_from(args)
    store = open_store(args)
    blocklist = safety.Blocklist.load(args.blocklist)
    bot = crawler.Crawler(cfg, store, blocklist)
    started = time.time()
    stats = bot.run(args.seed)
    store.rebuild_index()
    notes = store.scan_alerts(lambda q, limit: search.run(store, q, limit=limit)[0])
    took = time.time() - started
    print()
    print("crawl finished in %.1fs: %d fetched, %d new, %d changed, %d robots-blocked, "
          "%d interactive-skipped, %d blocked, %d errors" % (
              took, stats.get("fetched", 0), stats.get("new", 0), stats.get("changed", 0),
              stats.get("robots_disallow", 0), stats.get("skipped_interactive", 0),
              stats.get("blocked", 0), stats.get("error", 0)))
    print("index: %d documents from %d hosts, %d terms" % (
        store.doc_count(), store.stats()["hosts"], store.stats()["terms"]))
    if notes:
        print("alerts: %d new hit(s)" % len(notes))
        for hit in notes:
            print("  ! %s -> %s" % (hit["query"], hit["url"]))
    store.close()


# ---------------------------------------------------------------- index
def cmd_index(args):
    store = open_store(args)
    terms = store.rebuild_index()
    notes = store.scan_alerts(lambda q, limit: search.run(store, q, limit=limit)[0])
    print("indexed %d documents (%d terms) from %s" % (
        store.doc_count(), terms, args.db))
    print("alerts scanned: %d, new hits: %d" % (len(store.alerts()), len(notes)))
    for hit in notes:
        print("  ! %s -> %s" % (hit["query"], hit["url"]))
    store.close()


# ---------------------------------------------------------------- search
def cmd_search(args):
    store = open_store(args)
    results, notes = search.run(store, args.query, limit=args.limit,
                                near=args.near, suggest=not args.no_suggest)
    if args.json:
        print(json.dumps({"query": args.query, "interpreted": notes,
                          "count": len(results), "results": results}, indent=2))
        store.close()
        return
    print('sirr search "%s"  %d result(s)  [%s]' % (args.query, len(results), args.db))
    if notes:
        print("interpreted: " + "; ".join(notes))
    print()
    for index, row in enumerate(results, 1):
        print("%d. %s" % (index, row["title"] or "(no title)"))
        print("   %s" % row["url"])
        print("   %s" % row["snippet"])
        print("   visited %s  v%d  score %.4f" % (row["fetched_at"], row["version"], row["score"]))
        print()
    if not results:
        print("no pages in the local index matched. Try `sirr stats` or crawl more seeds.")
    store.close()


# ---------------------------------------------------------------- stats
def cmd_stats(args):
    store = open_store(args)
    stats = store.stats()
    if args.json:
        print(json.dumps(stats, indent=2))
        store.close()
        return
    print("sirr index: %s" % os.path.abspath(args.db))
    print("  documents        %d" % stats["documents"])
    print("  hosts            %d" % stats["hosts"])
    print("  changed versions %d" % stats["versions"])
    print("  blocked pages    %d (URL + reason stored, never the content)" % stats["blocked"])
    print("  audited requests %d" % stats["requests"])
    print("  stored bytes     %d" % stats["bytes"])
    print("  index terms      %d" % stats["terms"])
    print("  alerts           %d (%d hits)" % (stats["alerts"], stats["alert_hits"]))
    print("  last activity    %s" % (stats["last_crawl"] or "never"))
    if stats["outcomes"]:
        print("  outcomes")
        for outcome, count in stats["outcomes"].items():
            print("    %-20s %d" % (outcome, count))
    if stats["top_hosts"]:
        print("  top hosts")
        for host, count in stats["top_hosts"]:
            print("    %-40s %d" % (host, count))
    store.close()


# ---------------------------------------------------------------- audit
def cmd_audit(args):
    store = open_store(args)
    rows = store.recent_audit(args.limit)
    for row in rows:
        print("%s  %-18s %-4s %7s B %6s ms  %s" % (
            row["ts"], row["outcome"], row["status"] or "-", row["byte_count"],
            row["elapsed_ms"], row["url"]))
    if not rows:
        print("no audit records yet")
    store.close()


def cmd_blocked(args):
    store = open_store(args)
    rows = store.blocked_rows(args.limit)
    for row in rows:
        print("%s  %s\n   reason: %s" % (row["first_seen"], row["url"], row["reason"]))
    if not rows:
        print("no blocked pages")
    store.close()


# ---------------------------------------------------------------- alerts
def cmd_alerts(args):
    store = open_store(args)
    if args.action == "add":
        store.add_alert(args.query)
        print("alert added: %s" % args.query.strip().lower())
    elif args.action == "hits":
        rows = store.alert_hits(args.limit)
        for row in rows:
            print("%s  [%s]\n   %s\n   %s" % (row["ts"], row["query"], row["title"], row["url"]))
        if not rows:
            print("no alert hits yet")
    else:
        items = store.alerts()
        for item in items:
            print(item)
        if not items:
            print("no alerts. add one with: sirr alerts add \"your words\"")
    store.close()


# ---------------------------------------------------------------- changes
def cmd_changes(args):
    store = open_store(args)
    if args.url:
        url = store.find_url(args.url) or args.url
        rows = store.history(url)
        if not rows:
            print("no history for %s" % url)
        for index, row in enumerate(rows):
            print("v%d  %s  %s  %d chars" % (index + 1, row["fetched_at"], row["content_hash"][:12],
                                             row["text_len"]))
            if row["added"]:
                for line in row["added"].splitlines()[:8]:
                    print("    + %s" % line[:160])
            if row["removed"]:
                for line in row["removed"].splitlines()[:8]:
                    print("    - %s" % line[:160])
        store.close()
        return
    rows = store.changed_docs(args.limit)
    for row in rows:
        print("v%-3d %s  %s" % (row["version"], row["fetched_at"], row["url"]))
        print("     %s" % row["title"])
    if not rows:
        print("no page has changed since it was first indexed")
    store.close()


# ---------------------------------------------------------------- export
def cmd_export(args):
    store = open_store(args)
    results, notes = search.run(store, args.query, limit=args.limit)
    if args.format == "json":
        path = export.to_json(args.query, results, args.out, notes)
    elif args.format == "csv":
        path = export.to_csv(args.query, results, args.out)
    else:
        path = export.to_html(args.query, results, args.out, notes)
    print("wrote %s (%d result(s), %s)" % (os.path.abspath(path), len(results), args.format))
    store.close()


# ---------------------------------------------------------------- verify
def cmd_verify(args):
    cfg = config_from(args)
    url = args.url
    if not url.startswith("http"):
        url = "http://" + url
    if not urlsplit(url).hostname:
        print("bad URL: %s" % args.url)
        return 2
    host = urlsplit(url).hostname
    port = urlsplit(url).port or (443 if url.startswith("https") else 80)

    print("sirr verify %s" % __version__)
    print("  proxy   socks5://%s:%d" % (cfg.socks_host, cfg.socks_port))
    print("  target  %s" % url)
    print()

    started = time.time()
    try:
        socket.create_connection((cfg.socks_host, cfg.socks_port), timeout=5).close()
    except OSError as exc:
        print("  proxy   UNREACHABLE (%s)" % exc)
        print("\nNothing is listening on the SOCKS5 port. Run `sirr doctor` for the fix.")
        return 2
    print("  proxy   TCP connect ok (%.0f ms)" % ((time.time() - started) * 1000))

    started = time.time()
    try:
        sock = socks5.connect(host, port, cfg.socks_host, cfg.socks_port,
                              cfg.socks_user, cfg.socks_pass, cfg.timeout)
        sock.close()
    except (socks5.SocksError, OSError) as exc:
        print("  onion   SOCKS5 CONNECT failed: %s" % exc)
        print("\nThe proxy answered but could not reach %s. Tor is probably not" % host)
        print("bootstrapped yet. Run `sirr doctor`.")
        return 3
    print("  onion   SOCKS5 CONNECT ok (%.0f ms)" % ((time.time() - started) * 1000))

    started = time.time()
    try:
        resp = httpc.request(url, cfg)
    except httpc.FetchError as exc:
        print("  http    FAILED: %s" % exc)
        return 3
    elapsed = time.time() - started
    from . import extract
    page = extract.parse(resp.text)
    title = extract.clean_title(page, url) if "html" in (resp.content_type or "html") else ""
    print("  http    %d  %d bytes  %.2fs" % (resp.status, resp.byte_count, elapsed))
    if title:
        print("  title   %s" % title)
    store = Store(args.db, audit_path=args.audit)
    store.audit(url, host, resp.status, resp.byte_count, int(elapsed * 1000),
                "verified-live", "live Tor verification")
    row = store.db.execute("SELECT max(id) FROM audit").fetchone()[0]
    store.close()
    print("  audit   saved as record #%s in %s and %s" % (row, args.db, args.audit))
    print()
    print("VERIFIED: a real .onion host answered over SOCKS5 at %s." % time.strftime("%Y-%m-%d %H:%M:%S"))
    return 0


# ---------------------------------------------------------------- doctor
def cmd_doctor(args):
    cfg = config_from(args)
    print("sirr doctor")
    print("  python          %s" % sys.version.split()[0])
    print("  sqlite          %s" % __import__("sqlite3").sqlite_version)

    proxy_ok = False
    try:
        socket.create_connection((cfg.socks_host, cfg.socks_port), timeout=4).close()
        proxy_ok = True
        print("  socks5          %s:%d  reachable" % (cfg.socks_host, cfg.socks_port))
    except OSError as exc:
        print("  socks5          %s:%d  NOT reachable (%s)" % (cfg.socks_host, cfg.socks_port, exc))

    tor_binary = shutil.which("tor")
    print("  tor binary      %s" % (tor_binary or "not found in PATH"))

    if proxy_ok:
        try:
            sock = socks5.connect(DDG_ONION, 80, cfg.socks_host, cfg.socks_port,
                                  cfg.socks_user, cfg.socks_pass, 10)
            sock.close()
            print("  onion reach     ok (SOCKS5 CONNECT to the DuckDuckGo onion succeeded)")
            print("\nEverything needed for a live crawl is in place. Next:")
            print("  sirr verify")
            print("  sirr crawl --seed http://%s/ --max-pages 5" % DDG_ONION)
        except (socks5.SocksError, OSError) as exc:
            print("  onion reach     FAILED (%s)" % exc)
            print("\nThe SOCKS5 port answers but Tor cannot build a circuit yet. Give Tor")
            print("30-60 seconds after start, then re-run `sirr doctor`.")
        return 0

    print("""
What is missing: a Tor SOCKS5 listener. sirr never talks to the network by
itself, so without one there is nothing to crawl through.

Linux (Debian/Ubuntu):
    sudo apt install tor
    sudo systemctl start tor          # or: tor &
    # listens on 127.0.0.1:9050 by default
    sirr verify

Linux (Fedora/Arch):  sudo dnf install tor   |   sudo pacman -S tor

macOS:
    brew install tor && brew services start tor

Windows (no admin needed):
    Install Tor Browser, open it once, and let it connect.
    Tor Browser runs its own SOCKS5 port on 127.0.0.1:9150.
    sirr verify --socks-port 9150

Windows (service):
    Tor Expert Bundle from https://www.torproject.org/download/tor/
    run tor.exe, then: sirr verify --socks-port 9050

Android/Termux: pkg install tor && tor &
Docker:         docker run -p 9050:9050 dperson/torproxy

Then confirm with: sirr verify            (or --socks-port 9150 for Tor Browser)
""")
    return 1


# ---------------------------------------------------------------- tui
def cmd_tui(args):
    store = open_store(args)
    if not sys.stdout.isatty():
        tui.plain(store, args.query or "", limit=args.limit)
    else:
        tui.interactive(store, args.query or "")
    store.close()


# ---------------------------------------------------------------- parser
def build_parser():
    parser = argparse.ArgumentParser(
        prog="sirr",
        description="Read-only .onion indexer. Crawls public pages over Tor's SOCKS5 "
                    "port and builds a local search index. No buying, no logins, "
                    "no messaging, no downloads, no form submission.")
    parser.add_argument("--version", action="version", version="sirr " + __version__)
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("crawl", help="fetch pages through SOCKS5 and store them")
    p.add_argument("--seed", action="append", required=True, help="starting URL (repeatable)")
    p.add_argument("--max-pages", type=int, default=50)
    p.add_argument("--max-per-host", type=int, default=20)
    p.add_argument("--max-depth", type=int, default=3)
    p.add_argument("--delay", type=float, default=2.0, help="seconds between requests per host")
    p.add_argument("--blocklist", default=None, help="extra blocklist file")
    p.add_argument("--any-host", action="store_true", help="also follow non-.onion hosts")
    add_common(p)
    p.set_defaults(func=cmd_crawl)

    p = sub.add_parser("index", help="rebuild the full-text index and check alerts")
    add_common(p)
    p.set_defaults(func=cmd_index)

    p = sub.add_parser("search", help="query the local index")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--near", type=int, default=None, help="proximity search: NEAR(a b, N)")
    p.add_argument("--no-suggest", action="store_true", help="disable spell correction")
    p.add_argument("--json", action="store_true")
    add_common(p)
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("stats", help="index statistics")
    p.add_argument("--json", action="store_true")
    add_common(p)
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser("audit", help="recent audit records")
    p.add_argument("--limit", type=int, default=25)
    add_common(p)
    p.set_defaults(func=cmd_audit)

    p = sub.add_parser("blocked", help="pages refused by the blocklist")
    p.add_argument("--limit", type=int, default=25)
    add_common(p)
    p.set_defaults(func=cmd_blocked)

    p = sub.add_parser("alerts", help="keyword alerts")
    p.add_argument("action", nargs="?", default="list", choices=["add", "list", "hits"])
    p.add_argument("query", nargs="?", default="")
    p.add_argument("--limit", type=int, default=25)
    add_common(p)
    p.set_defaults(func=cmd_alerts)

    p = sub.add_parser("changes", help="what changed between crawls")
    p.add_argument("--url", default=None, help="full history for one page")
    p.add_argument("--limit", type=int, default=25)
    add_common(p)
    p.set_defaults(func=cmd_changes)

    p = sub.add_parser("export", help="write results as JSON, CSV or an HTML report")
    p.add_argument("--query", required=True)
    p.add_argument("--format", default="html", choices=["html", "json", "csv"])
    p.add_argument("--out", required=True)
    p.add_argument("--limit", type=int, default=100)
    add_common(p)
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("verify", help="visit a real .onion through your Tor and prove it")
    p.add_argument("--url", default="http://%s/" % DDG_ONION)
    add_common(p)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("doctor", help="explain what is missing when Tor is not running")
    add_common(p)
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("tui", help="interactive terminal search")
    p.add_argument("query", nargs="?", default="")
    p.add_argument("--limit", type=int, default=50)
    add_common(p)
    p.set_defaults(func=cmd_tui)

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    return args.func(args) or 0


if __name__ == "__main__":
    sys.exit(main())
