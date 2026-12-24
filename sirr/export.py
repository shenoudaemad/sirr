"""Export search results as JSON, CSV or a standalone HTML report."""
import csv
import html
import json
from datetime import datetime, timezone


def _stamp():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def to_json(query, results, path, notes=None):
    payload = {"query": query, "generated_at": _stamp(),
               "interpreted": notes or [], "count": len(results), "results": results}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    return path


def to_csv(query, results, path):
    fields = ["url", "host", "title", "snippet", "fetched_at", "version", "score"]
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in results:
            writer.writerow(row)
    return path


HTML_HEAD = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>sirr report: %(query)s</title>
<style>
:root { color-scheme: dark; }
body { margin:0; padding:32px; background:#0d1117; color:#c9d1d9;
       font:15px/1.55 ui-monospace,SFMono-Regular,Menlo,monospace; }
h1 { font-size:20px; margin:0 0 4px; color:#e6edf3; }
.meta { color:#8b949e; font-size:13px; margin-bottom:24px; }
.card { border:1px solid #21262d; border-radius:8px; padding:14px 16px; margin:0 0 12px;
        background:#161b22; }
.card a { color:#58a6ff; text-decoration:none; word-break:break-all; }
.card h2 { font-size:15px; margin:0 0 6px; color:#e6edf3; }
.snip { color:#adbac7; margin:6px 0 8px; }
.snip b { color:#f0b72f; background:#3a2d00; padding:0 2px; border-radius:3px; }
.kv { color:#8b949e; font-size:12px; }
.none { color:#8b949e; }
footer { color:#484f58; font-size:12px; margin-top:28px; border-top:1px solid #21262d; padding-top:12px; }
</style></head><body>
<h1>sirr &middot; local index report</h1>
<div class="meta">query: <strong>%(query)s</strong> &middot; %(count)d result(s) &middot; generated %(stamp)s<br>
%(interpreted)s</div>
"""

HTML_TAIL = """<footer>Read-only local index. Nothing in this report was fetched live by the report itself;
each row is a page sirr already crawled and stored. Onion addresses are listed as recorded.</footer>
</body></html>"""


def to_html(query, results, path, notes=None):
    rows = []
    for row in results:
        snippet = html.escape(row.get("snippet", ""))
        snippet = snippet.replace("&lt;b&gt;", "<b>").replace("&lt;/b&gt;", "</b>")
        snippet = snippet.replace("[", "<b>").replace("]", "</b>")
        rows.append(
            '<div class="card"><h2>%s</h2>'
            '<a href="http://%s/">%s</a>'
            '<div class="snip">%s</div>'
            '<div class="kv">visited %s &middot; v%d &middot; score %.4f</div></div>' % (
                html.escape(row.get("title", "")), html.escape(row.get("url", "")),
                html.escape(row.get("url", "")), snippet,
                html.escape(row.get("fetched_at", "")), row.get("version", 1),
                float(row.get("score", 0.0))))
    if not rows:
        rows.append('<p class="none">No pages in the local index matched this query.</p>')
    body = HTML_HEAD % {
        "query": html.escape(query), "count": len(results), "stamp": _stamp(),
        "interpreted": html.escape("; ".join(notes or [])) or "exact terms",
    } + "\n".join(rows) + HTML_TAIL
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(body)
    return path
