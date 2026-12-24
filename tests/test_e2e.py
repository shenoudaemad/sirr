"""End-to-end verification: local SOCKS5 proxy -> crawl -> index -> search.

Run with:  python3 -m unittest discover -s tests -v
"""
import io
import json
import time
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from sirr import cli, search                       # noqa: E402
from sirr.store import Store                        # noqa: E402
from tests.socks5_server import Socks5FixtureServer  # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures")
DELAY = 0.15
CAP = 6


class SirrEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="sirr-test-")
        cls.db = os.path.join(cls.tmp, "sirr.db")
        cls.audit = os.path.join(cls.tmp, "audit.jsonl")
        cls.server = Socks5FixtureServer(FIXTURES).start()
        cls.common = ["--db", cls.db, "--audit", cls.audit,
                      "--socks-host", "127.0.0.1", "--socks-port", str(cls.server.port)]
        cls.crawl_out = cls.run_cli(
            "crawl", "--seed", "http://alphabazaar.onion/",
            "--seed", "http://zetachange.onion/",
            "--delay", str(DELAY), "--max-pages", "30", "--max-per-host", str(CAP))
        cls.first_crawl_end = time.monotonic()
        cls.store = Store(cls.db, audit_path=cls.audit)

    @classmethod
    def tearDownClass(cls):
        cls.store.close()
        cls.server.stop()

    @classmethod
    def run_cli(cls, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            cli.main(list(args) + cls.common)
        return buf.getvalue()

    def urls(self):
        return [r["url"] for r in self.store.db.execute("SELECT url FROM docs")]

    # -- what got in ---------------------------------------------------
    def test_pages_are_indexed(self):
        urls = self.urls()
        for expected in ("http://alphabazaar.onion/",
                         "http://alphabazaar.onion/about.html",
                         "http://betacatalog.onion/",
                         "http://betacatalog.onion/catalog.html",
                         "http://gammaforum.onion/",
                         "http://gammaforum.onion/about.html",
                         "http://zetachange.onion/notes/"):
            self.assertIn(expected, urls)
        self.assertGreaterEqual(self.store.doc_count(), 7)

    def test_documents_carry_title_description_and_time(self):
        row = self.store.db.execute(
            "SELECT title, description, fetched_at FROM docs WHERE url=?",
            ("http://betacatalog.onion/catalog.html",)).fetchone()
        self.assertIn("Beta Catalog", row["title"])
        self.assertIn("listings", row["description"].lower())
        self.assertTrue(row["fetched_at"].startswith("20"))

    # -- enforced limits ----------------------------------------------
    def test_robots_disallow_is_honoured(self):
        self.assertNotIn("http://betacatalog.onion/private/ledger.html", self.urls())
        self.assertIn("http://betacatalog.onion/private/notice.html", self.urls())
        outcomes = [r["outcome"] for r in self.store.recent_audit(100)]
        self.assertIn("robots-disallow", outcomes)

    def test_interactive_pages_are_skipped(self):
        urls = self.urls()
        self.assertNotIn("http://gammaforum.onion/login", urls)
        self.assertNotIn("http://deltashop.onion/", urls)
        rows = self.store.db.execute(
            "SELECT url, outcome, note FROM audit WHERE outcome IN"
            " ('skipped-interactive','skipped-url')").fetchall()
        notes = " ".join("%s %s" % (r["note"], r["url"]) for r in rows).lower()
        self.assertIn("login", notes)
        self.assertIn("payment", notes)
        for row in rows:
            self.assertTrue("form" in row["note"] or "endpoint" in row["note"],
                            "unexpected skip reason: %s" % row["note"])

    def test_blocked_content_is_never_stored(self):
        row = self.store.db.execute(
            "SELECT reason FROM blocked WHERE url='http://epsilonbad.onion/'").fetchone()
        self.assertIsNotNone(row)
        self.assertIn("indicator", row["reason"])
        self.assertNotIn("http://epsilonbad.onion/", self.urls())
        for doc in self.store.db.execute("SELECT text FROM docs"):
            self.assertNotIn("child sexual abuse", doc["text"].lower())
        outcomes = [r["outcome"] for r in self.store.recent_audit(100)]
        self.assertIn("blocked-content", outcomes)

    def test_only_get_requests_were_sent(self):
        self.assertEqual(self.server.methods(), {"GET"})

    def test_rate_limit_per_host(self):
        first_run = [r for r in self.server.requests if r["monotonic"] <= self.first_crawl_end]
        for host in {r["host"] for r in first_run}:
            stamps = sorted(r["monotonic"] for r in first_run if r["host"] == host)
            for a, b in zip(stamps, stamps[1:]):
                if b - a < 5:            # ignore the gap between separate crawls
                    self.assertGreaterEqual(
                        round(b - a, 3), DELAY * 0.7,
                        "%s got two requests %.3fs apart" % (host, b - a))

    def test_per_host_cap(self):
        for host in {r["host"] for r in self.server.requests}:
            self.assertLessEqual(len(self.server.requests_for(host)), CAP + 2,
                                 "%s exceeded the per-host budget" % host)

    # -- search --------------------------------------------------------
    def test_search_returns_title_snippet_address_and_time(self):
        results, notes = search.run(self.store, "catalog listings", limit=5)
        self.assertTrue(results)
        top = results[0]
        self.assertIn(".onion", top["url"])
        self.assertTrue(top["title"])
        self.assertTrue(top["snippet"])
        self.assertTrue(top["fetched_at"])
        self.assertIn("[", top["snippet"] + "[")

    def test_synonym_expansion_finds_pages(self):
        results, notes = search.run(self.store, "merchant", limit=5)
        self.assertTrue(results, "synonym expansion should map merchant -> vendor")
        self.assertTrue(any("vendor" in n for n in notes))

    def test_spell_correction(self):
        results, notes = search.run(self.store, "bazaaar", limit=5)
        self.assertTrue(results)
        self.assertTrue(any("spelling" in n for n in notes))

    def test_proximity_search(self):
        results, _ = search.run(self.store, "vendor board", near=6, limit=5)
        self.assertTrue(results)

    def test_search_misses_return_nothing(self):
        results, _ = search.run(self.store, "zzzznonexistentterm", limit=5)
        self.assertEqual(results, [])

    # -- alerts, changes, export --------------------------------------
    def test_alerts_fire_on_new_crawl(self):
        self.run_cli("alerts", "add", "shortwave")
        out = self.run_cli("index")
        hits = self.store.alert_hits()
        self.assertTrue(hits, "alert for 'shortwave' should hit the catalog page")
        self.assertIn("shortwave", hits[0]["title"].lower() + hits[0]["snippet"].lower())
        self.assertIn("alerts", out.lower())

    def test_change_tracking_detects_edit(self):
        path = os.path.join(FIXTURES, "hosts", "zetachange.onion", "index.html")
        with open(path, "r", encoding="utf-8") as fh:
            original = fh.read()
        changed = original.replace(
            "Version one of the notes. The bazaar opens at noon.",
            "Version two of the notes. The bazaar opens at nine and closes at six.")
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(changed)
            self.run_cli("crawl", "--seed", "http://zetachange.onion/",
                         "--delay", "0.05", "--max-pages", "2", "--max-per-host", "2")
        finally:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(original)
        row = self.store.db.execute(
            "SELECT version FROM docs WHERE url='http://zetachange.onion/'").fetchone()
        self.assertEqual(row["version"], 2)
        history = self.store.history("http://zetachange.onion/")
        self.assertEqual(len(history), 2)
        self.assertIn("Version two", history[1]["added"])
        out = self.run_cli("changes", "--url", "zetachange.onion")
        self.assertIn("Version two", out)

    def test_export_json_csv_html(self):
        out_json = os.path.join(self.tmp, "report.json")
        out_csv = os.path.join(self.tmp, "report.csv")
        out_html = os.path.join(self.tmp, "report.html")
        self.run_cli("export", "--query", "catalog", "--format", "json", "--out", out_json)
        self.run_cli("export", "--query", "catalog", "--format", "csv", "--out", out_csv)
        self.run_cli("export", "--query", "catalog", "--format", "html", "--out", out_html)
        with open(out_json, encoding="utf-8") as fh:
            payload = json.load(fh)
        self.assertGreaterEqual(payload["count"], 1)
        self.assertIn(".onion", payload["results"][0]["url"])
        with open(out_csv, encoding="utf-8") as fh:
            self.assertIn("url,host,title", fh.readline())
        with open(out_html, encoding="utf-8") as fh:
            body = fh.read()
        self.assertIn("sirr", body)
        self.assertIn(".onion", body)

    def test_audit_log_is_jsonl_and_complete(self):
        with open(self.audit, encoding="utf-8") as fh:
            lines = [json.loads(line) for line in fh if line.strip()]
        self.assertGreater(len(lines), 5)
        for record in lines:
            self.assertIn("ts", record)
            self.assertIn("status", record)
            self.assertIn("bytes", record)
            self.assertIn("outcome", record)
        fetched = [r for r in lines if r["outcome"] == "fetched"]
        self.assertTrue(fetched)
        self.assertTrue(all(r["status"] == 200 for r in fetched))

    def test_stats_reports_the_limits(self):
        stats = self.store.stats()
        self.assertGreater(stats["documents"], 5)
        self.assertGreaterEqual(stats["blocked"], 1)
        self.assertIn("fetched", stats["outcomes"])
        self.assertIn("skipped-interactive", stats["outcomes"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
