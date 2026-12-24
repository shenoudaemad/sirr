"""Local search: FTS5 ranking, synonym expansion, spell fix, proximity."""
import difflib
import os
import re

TOKEN = re.compile(r"[0-9a-zA-Z\u0600-\u06ff]{2,}")
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def load_synonyms(path=None):
    path = path or os.path.join(DATA, "synonyms.txt")
    table = {}
    if not os.path.exists(path):
        return table
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.split("#", 1)[0].strip()
            if not line or ":" not in line:
                continue
            head, tail = line.split(":", 1)
            key = head.strip().lower()
            values = [v.strip().lower() for v in tail.split(",") if v.strip()]
            if not key or not values:
                continue
            group = [key] + [v for v in values if v != key]
            for member in group:
                others = [g for g in group if g != member]
                merged = table.get(member, [])
                for other in others:
                    if other not in merged:
                        merged.append(other)
                table[member] = merged
    return table


def tokens(query):
    return [t.lower() for t in TOKEN.findall(query or "")]


def expand(query, vocab, synonyms, suggest=True):
    """Return per-token synonym groups plus human-readable notes."""
    groups, notes = [], []
    for token in tokens(query):
        forms = [token]
        for extra in synonyms.get(token, []):
            if extra not in forms:
                forms.append(extra)
        if suggest and token not in vocab and len(token) >= 4:
            close = difflib.get_close_matches(token, list(vocab), n=1, cutoff=0.8)
            if close and close[0] != token:
                notes.append("spelling: %s -> %s" % (token, close[0]))
                forms.append(close[0])
        for extra in list(forms[1:]):
            if extra in synonyms:
                for second in synonyms[extra]:
                    if second not in forms:
                        forms.append(second)
        if len(forms) > 1:
            notes.append("%s = %s" % (token, ", ".join(forms[1:])))
        groups.append(forms)
    return groups, notes


def build_match(query, vocab, synonyms, near=None, prefix=True, suggest=True):
    groups, notes = expand(query, vocab, synonyms, suggest=suggest)
    if not groups:
        return "", notes
    if near:
        a, b = groups[0][0], groups[1][0] if len(groups) > 1 else groups[0][0]
        return 'NEAR("%s" "%s", %d)' % (a, b, int(near)), notes
    parts = []
    for i, forms in enumerate(groups):
        last = (i == len(groups) - 1)
        rendered = []
        for form in forms:
            star = "*" if (prefix and last) else ""
            if re.fullmatch(r"[0-9a-z\u0600-\u06ff]+", form):
                rendered.append(form + star)          # bare token: prefix works
            else:
                rendered.append('"%s"%s' % (form.replace('"', ""), star))
        parts.append("(" + " OR ".join(rendered) + ")")
    return " AND ".join(parts), notes


def run(store, query, limit=10, near=None, suggest=True, synonyms=None):
    """Search the local index. Returns (results, notes)."""
    synonyms = synonyms if synonyms is not None else load_synonyms()
    vocab = store.vocab()
    match, notes = build_match(query, vocab, synonyms, near=near, suggest=suggest)
    if not match:
        return [], notes
    sql = (
        "SELECT d.url, d.host, d.title, d.fetched_at, d.version,"
        " snippet(docs_fts, 2, '[', ']', ' ... ', 20) AS snip,"
        " snippet(docs_fts, 0, '[', ']', ' ... ', 12) AS title_snip,"
        " bm25(docs_fts, 6.0, 3.0, 1.0) AS score"
        " FROM docs_fts JOIN docs d ON d.id = docs_fts.rowid"
        " WHERE docs_fts MATCH ? AND d.state='indexed'"
        " ORDER BY score LIMIT ?"
    )
    rows = []
    for row in store.db.execute(sql, (match, limit)):
        snippet = (row["snip"] or "").strip()
        if not snippet:
            snippet = (row["title_snip"] or row["title"] or "")[:200]
        snippet = re.sub(r"\s+", " ", snippet)
        rows.append({
            "url": row["url"],
            "host": row["host"],
            "title": row["title"],
            "snippet": snippet,
            "fetched_at": row["fetched_at"],
            "version": row["version"],
            "score": round(-row["score"], 4),
        })
    return rows, notes
