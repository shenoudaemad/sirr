"""SQLite storage: documents, FTS5 index, audit log, snapshots, alerts."""
import difflib
import hashlib
import json
import os
import re
import sqlite3
from collections import Counter
from datetime import datetime, timezone

SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS docs(
  id INTEGER PRIMARY KEY,
  url TEXT UNIQUE NOT NULL,
  host TEXT NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  description TEXT NOT NULL DEFAULT '',
  text TEXT NOT NULL DEFAULT '',
  fetched_at TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  http_status INTEGER,
  byte_count INTEGER,
  version INTEGER NOT NULL DEFAULT 1,
  state TEXT NOT NULL DEFAULT 'indexed'
);

CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(
  title, description, text,
  content='docs', content_rowid='id',
  tokenize="unicode61 remove_diacritics 2"
);

CREATE TRIGGER IF NOT EXISTS docs_ai AFTER INSERT ON docs BEGIN
  INSERT INTO docs_fts(rowid, title, description, text)
  VALUES (new.id, new.title, new.description, new.text);
END;

CREATE TRIGGER IF NOT EXISTS docs_ad AFTER DELETE ON docs BEGIN
  INSERT INTO docs_fts(docs_fts, rowid, title, description, text)
  VALUES ('delete', old.id, old.title, old.description, old.text);
END;

CREATE TRIGGER IF NOT EXISTS docs_au AFTER UPDATE ON docs BEGIN
  INSERT INTO docs_fts(docs_fts, rowid, title, description, text)
  VALUES ('delete', old.id, old.title, old.description, old.text);
  INSERT INTO docs_fts(rowid, title, description, text)
  VALUES (new.id, new.title, new.description, new.text);
END;

CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY, ts TEXT, url TEXT, host TEXT, status INTEGER,
  byte_count INTEGER, elapsed_ms INTEGER, outcome TEXT, note TEXT
);

CREATE TABLE IF NOT EXISTS snapshots(
  id INTEGER PRIMARY KEY, url TEXT, fetched_at TEXT, content_hash TEXT,
  title TEXT, text_len INTEGER, added TEXT, removed TEXT
);

CREATE TABLE IF NOT EXISTS blocked(
  url TEXT PRIMARY KEY, host TEXT, first_seen TEXT, reason TEXT
);

CREATE TABLE IF NOT EXISTS alerts(
  id INTEGER PRIMARY KEY, query TEXT UNIQUE, created_at TEXT
);

CREATE TABLE IF NOT EXISTS alert_hits(
  id INTEGER PRIMARY KEY, alert_id INTEGER, url TEXT, title TEXT,
  snippet TEXT, ts TEXT, UNIQUE(alert_id, url, ts)
);

CREATE TABLE IF NOT EXISTS vocab(term TEXT PRIMARY KEY, n INTEGER);

CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
"""

WORD = re.compile(r"[a-z0-9]{2,}", re.UNICODE)


def now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def digest(*parts):
    h = hashlib.sha256()
    for part in parts:
        h.update((part or "").encode("utf-8", "replace"))
        h.update(b"\x00")
    return h.hexdigest()


class Store:
    def __init__(self, path, audit_path=None):
        self.path = path
        self.audit_path = audit_path
        directory = os.path.dirname(os.path.abspath(path))
        if directory and not os.path.isdir(directory):
            os.makedirs(directory, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.commit()

    def close(self):
        self.db.close()

    # -- writes -------------------------------------------------------
    def audit(self, url, host, status, byte_count, elapsed_ms, outcome, note=""):
        self.db.execute(
            "INSERT INTO audit(ts,url,host,status,byte_count,elapsed_ms,outcome,note)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (now_iso(), url, host, status, byte_count, elapsed_ms, outcome, note),
        )
        self.db.commit()
        if self.audit_path:
            record = {"ts": now_iso(), "url": url, "host": host, "status": status,
                      "bytes": byte_count, "elapsed_ms": elapsed_ms,
                      "outcome": outcome, "note": note}
            directory = os.path.dirname(os.path.abspath(self.audit_path))
            if directory and not os.path.isdir(directory):
                os.makedirs(directory, exist_ok=True)
            with open(self.audit_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    def block(self, url, host, reason):
        self.db.execute(
            "INSERT INTO blocked(url,host,first_seen,reason) VALUES(?,?,?,?)"
            " ON CONFLICT(url) DO UPDATE SET reason=excluded.reason",
            (url, host, now_iso(), reason),
        )
        self.db.commit()

    def put_doc(self, url, host, title, description, text, http_status, byte_count):
        """Insert or refresh a document. Returns (changed, version, diff)."""
        content_hash = digest(title, text)
        row = self.db.execute(
            "SELECT id,title,text,content_hash,version FROM docs WHERE url=?", (url,)
        ).fetchone()
        stamp = now_iso()
        if row is None:
            cur = self.db.execute(
                "INSERT INTO docs(url,host,title,description,text,fetched_at,"
                "content_hash,http_status,byte_count,version,state)"
                " VALUES(?,?,?,?,?,?,?,?,?,1,'indexed')",
                (url, host, title, description, text, stamp, content_hash,
                 http_status, byte_count),
            )
            self.db.execute(
                "INSERT INTO snapshots(url,fetched_at,content_hash,title,text_len,added,removed)"
                " VALUES(?,?,?,?,?,?,?)",
                (url, stamp, content_hash, title, len(text), "", ""),
            )
            self.db.commit()
            return True, 1, {"added": 0, "removed": 0}

        if row["content_hash"] == content_hash:
            self.db.execute("UPDATE docs SET fetched_at=? WHERE id=?", (stamp, row["id"]))
            self.db.commit()
            return False, row["version"], {"added": 0, "removed": 0}

        diff = self._diff(row["text"], text)
        version = row["version"] + 1
        self.db.execute(
            "UPDATE docs SET title=?,description=?,text=?,fetched_at=?,content_hash=?,"
            "http_status=?,byte_count=?,version=?,state='indexed' WHERE id=?",
            (title, description, text, stamp, content_hash, http_status,
             byte_count, version, row["id"]),
        )
        self.db.execute(
            "INSERT INTO snapshots(url,fetched_at,content_hash,title,text_len,added,removed)"
            " VALUES(?,?,?,?,?,?,?)",
            (url, stamp, content_hash, title, len(text),
             "\n".join(diff["added_lines"])[:4000],
             "\n".join(diff["removed_lines"])[:4000]),
        )
        self.db.commit()
        return True, version, diff

    @staticmethod
    def _diff(old_text, new_text):
        old_lines = [l for l in (old_text or "").splitlines() if l.strip()]
        new_lines = [l for l in (new_text or "").splitlines() if l.strip()]
        added, removed = [], []
        for line in difflib.unified_diff(old_lines, new_lines, lineterm="", n=0):
            if line.startswith("+++") or line.startswith("---") or line.startswith("@@"):
                continue
            if line.startswith("+"):
                added.append(line[1:].strip())
            elif line.startswith("-"):
                removed.append(line[1:].strip())
        return {"added": len(added), "removed": len(removed),
                "added_lines": added, "removed_lines": removed}

    # -- index --------------------------------------------------------
    def rebuild_index(self):
        self.db.execute("INSERT INTO docs_fts(docs_fts) VALUES('rebuild')")
        counts = Counter()
        for row in self.db.execute("SELECT title, description, text FROM docs WHERE state='indexed'"):
            blob = "%s %s %s" % (row["title"], row["description"], row["text"])
            counts.update(WORD.findall(blob.lower()))
        self.db.execute("DELETE FROM vocab")
        self.db.executemany("INSERT INTO vocab(term,n) VALUES(?,?)", counts.most_common())
        self.db.execute(
            "INSERT INTO meta(k,v) VALUES('indexed_at',?)"
            " ON CONFLICT(k) DO UPDATE SET v=excluded.v", (now_iso(),))
        self.db.commit()
        return len(counts)

    def vocab(self):
        return {r["term"]: r["n"] for r in self.db.execute("SELECT term,n FROM vocab")}

    # -- alerts -------------------------------------------------------
    def add_alert(self, query):
        self.db.execute(
            "INSERT OR IGNORE INTO alerts(query,created_at) VALUES(?,?)",
            (query.strip().lower(), now_iso()))
        self.db.commit()

    def alerts(self):
        return [r["query"] for r in self.db.execute("SELECT query FROM alerts ORDER BY id")]

    def scan_alerts(self, search_fn):
        """Run every stored alert against the index; record new hits."""
        new_hits = []
        for row in self.db.execute("SELECT id,query FROM alerts"):
            for hit in search_fn(row["query"], limit=10):
                exists = self.db.execute(
                    "SELECT 1 FROM alert_hits WHERE alert_id=? AND url=? AND ts=?",
                    (row["id"], hit["url"], hit["fetched_at"])).fetchone()
                if exists:
                    continue
                self.db.execute(
                    "INSERT INTO alert_hits(alert_id,url,title,snippet,ts) VALUES(?,?,?,?,?)",
                    (row["id"], hit["url"], hit["title"], hit["snippet"], hit["fetched_at"]))
                new_hits.append({"query": row["query"], **hit})
        self.db.commit()
        return new_hits

    def alert_hits(self, limit=50):
        return [dict(r) for r in self.db.execute(
            "SELECT a.query, h.url, h.title, h.snippet, h.ts FROM alert_hits h"
            " JOIN alerts a ON a.id=h.alert_id ORDER BY h.id DESC LIMIT ?", (limit,))]

    # -- reads --------------------------------------------------------
    def doc_count(self, state="indexed"):
        return self.db.execute(
            "SELECT count(*) FROM docs WHERE state=?", (state,)).fetchone()[0]

    def stats(self):
        q = self.db.execute
        out = {
            "documents": self.doc_count(),
            "hosts": q("SELECT count(DISTINCT host) FROM docs WHERE state='indexed'").fetchone()[0],
            "versions": q("SELECT coalesce(sum(version-1),0) FROM docs").fetchone()[0],
            "blocked": q("SELECT count(*) FROM blocked").fetchone()[0],
            "requests": q("SELECT count(*) FROM audit").fetchone()[0],
            "bytes": q("SELECT coalesce(sum(byte_count),0) FROM docs").fetchone()[0],
            "alerts": q("SELECT count(*) FROM alerts").fetchone()[0],
            "alert_hits": q("SELECT count(*) FROM alert_hits").fetchone()[0],
            "terms": q("SELECT count(*) FROM vocab").fetchone()[0],
            "last_crawl": (q("SELECT max(ts) FROM audit").fetchone()[0] or ""),
        }
        out["outcomes"] = {r[0]: r[1] for r in q(
            "SELECT outcome, count(*) FROM audit GROUP BY outcome ORDER BY 2 DESC")}
        out["top_hosts"] = [(r[0], r[1]) for r in q(
            "SELECT host, count(*) c FROM docs WHERE state='indexed'"
            " GROUP BY host ORDER BY c DESC LIMIT 5")]
        return out

    def recent_audit(self, limit=20):
        return [dict(r) for r in self.db.execute(
            "SELECT ts,url,status,byte_count,elapsed_ms,outcome FROM audit"
            " ORDER BY id DESC LIMIT ?", (limit,))]

    def changed_docs(self, limit=20):
        return [dict(r) for r in self.db.execute(
            "SELECT url,title,version,fetched_at FROM docs WHERE version>1"
            " ORDER BY version DESC, fetched_at DESC LIMIT ?", (limit,))]

    def history(self, url):
        return [dict(r) for r in self.db.execute(
            "SELECT fetched_at,content_hash,title,text_len,added,removed FROM snapshots"
            " WHERE url=? ORDER BY id", (url,))]

    def find_url(self, needle):
        row = self.db.execute(
            "SELECT url FROM docs WHERE url LIKE ? OR title LIKE ? LIMIT 1",
            ("%" + needle + "%", "%" + needle + "%")).fetchone()
        return row["url"] if row else None

    def blocked_rows(self, limit=50):
        return [dict(r) for r in self.db.execute(
            "SELECT url,host,reason,first_seen FROM blocked ORDER BY first_seen DESC LIMIT ?",
            (limit,))]

    def export_rows(self):
        return [dict(r) for r in self.db.execute(
            "SELECT url,host,title,description,fetched_at,version,byte_count"
            " FROM docs WHERE state='indexed' ORDER BY id")]

    def dump_json(self, path):
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"generated_at": now_iso(), "stats": self.stats(),
                       "documents": self.export_rows()}, fh, indent=2, ensure_ascii=False)
