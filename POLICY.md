# POLICY — what sirr is allowed to do

This file is the short version of the rules the code enforces. If you fork sirr,
these are the parts to keep.

## Allowed

1. Fetch a public page with `GET` over a SOCKS5 proxy.
2. Read `robots.txt` and obey it, including `Disallow`, `Allow` and `Crawl-delay`.
3. Extract the title, description and visible text of an HTML page.
4. Store that text in a local SQLite index, with a content hash and a fetch time.
5. Return search results with the page's address and when it was visited.
6. Write an audit record for every request, including the ones it refused.

## Not allowed, and not implemented

- **Buying, ordering, bidding, or any transaction.**
- **Logging in, registering, or creating an account.**
- **Messaging anyone**: no mail, no forms, no contact-seller links, no comments.
- **Downloading content**: no files, archives, media or documents are saved.
- **Submitting a form**: the client has no method other than `GET`.
- **Following a link into a shop or an account page** (`/login`, `/checkout`, `/cart`,
  `/pay`, `/order`, `/account`, ...). Those are refused before the request is made.
- **Indexing a page that contains a login or payment form**, even if the URL looks
  harmless. The page is fetched once, recognised, and thrown away.
- **Storing blocklisted content.** When the blocklist trips, only the URL and the
  reason are kept.

## Blocklist behaviour

`sirr/data/blocklist.txt` accepts three directives:

```
term child sexual abuse material     # substring, case-insensitive, over title+description+text
host exampleonion                     # substring over the whole URL
path /gallery                         # substring over the whole URL
```

The default terms are deliberately narrow and clinical. They are a heuristic: sirr
does not classify images, does not run a model, and cannot promise it catches
everything. When it trips, the page is discarded and the crawl continues. If you need
a stronger filter, point `--blocklist` at your own list — the mechanism is the same.

## Audit log

Every request produces one record in `audit.jsonl` and one row in the `audit` table:

```json
{"ts": "...", "url": "...", "host": "...", "status": 200, "bytes": 959,
 "elapsed_ms": 3, "outcome": "fetched", "note": ""}
```

Outcomes: `fetched`, `robots`, `robots-none`, `robots-disallow`, `robots-error`,
`skipped-url`, `skipped-interactive`, `skipped-type`, `skipped-host`, `skipped-budget`,
`blocked-content`, `http-error`, `error`, `verified-live`.

This log is the evidence that sirr only read. It records refusals too, which is the
point.
