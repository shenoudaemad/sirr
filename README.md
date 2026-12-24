# سِرّ · sirr

> ## ⚠️ Legal warning — read this before you run anything
>
> **Use of this software is entirely your responsibility.** sirr is published for
> **research and analysis**: it builds a local, searchable index of pages that are
> already publicly reachable on the Tor network, the same way a search engine does.
>
> - Running Tor, crawling public onion services, and indexing public web pages are
>   legal in many jurisdictions and **illegal or restricted in others**. Check the law
>   where you live before you use it.
> - sirr does not buy, sell, log in, message anyone, download files or submit forms.
>   Those limits are built into the code (see [POLICY.md](POLICY.md)); keep them if
>   you fork it.
> - Nothing here is legal advice, and the authors accept no liability for how you use
>   it or for anything you find with it.
> - If you find evidence of a crime while using this, report it to the authorities in
>   your country. Do not investigate it yourself.

**Verification status (read this too):** live Tor crawl not executed in the build environment (no tor daemon, no root); verified end-to-end against a local SOCKS5 proxy and local fixtures. The real .onion visit happens on your machine, with your Tor, through `sirr verify`.

Project page: **https://shenoudaemad.github.io/sirr/**

---

sirr (سِرّ, "secret") is a small read-only indexer for `.onion` sites. It walks public
onion pages through a SOCKS5 proxy (your Tor daemon or Tor Browser), extracts the
title, description and body text, stores them in a local SQLite FTS5 index, and gives
you search with synonyms, spell correction and proximity — plus change tracking,
keyword alerts and exports. Everything stays on your disk. No accounts, no cloud, no
telemetry.

Pure Python standard library. No dependencies.

![crawl](docs/screenshots/01-crawl.png)

## What it refuses to do

These are not settings you can flip by accident; they are the only code paths that exist:

| Limit | Where it is enforced |
| --- | --- |
| Only `GET` is ever sent — no POST/PUT/DELETE, so no form can be submitted | `sirr/httpc.py` builds the request; no other method exists |
| No cookies, no credentials, no login | requests carry only `Host`, `User-Agent`, `Accept`, `Accept-Encoding`, `Connection` |
| Payment and account pages are refused before they are fetched | `sirr/safety.py` (`URL_DENY_PATHS`) |
| Pages that contain a login or payment form are skipped, not indexed | `sirr/extract.py` (`Page.interactive`) |
| Blocklisted content is recorded as `blocked`; **the text is never stored** | `sirr/safety.py` + `sirr/crawler.py` |
| No file downloads: only `text/html`/`text/*` bodies are read, capped at 2 MB, never written to disk | `sirr/crawler.py`, `sirr/httpc.py` |
| `robots.txt` is fetched and obeyed, including `Crawl-delay` and `Allow` overrides | `sirr/robots.py` |
| Rate limited per host, with a per-host page budget | `sirr/crawler.py` (`_wait`, `max_per_host`) |
| Every request is written to an audit log (time, status, bytes, outcome) | `sirr/store.py` (`audit`) + `audit.jsonl` |

The blocklist is a **heuristic, not a classifier**. It trips on a list of indicators
(`sirr/data/blocklist.txt`, `--blocklist FILE`). When it trips, sirr keeps the URL and
the reason and throws the page away. It will miss things; treat it as a seatbelt, not
a guarantee.

## Install

```bash
git clone https://github.com/shenoudaemad/sirr
cd sirr
python3 -m sirr --help          # no install needed
# or
pip install -e .
```

Python 3.8+. That is the whole dependency list.

## Quick start

```bash
# 1. Is Tor reachable? (explains exactly what is missing if not)
sirr doctor

# 2. Prove a real .onion answers, through your own Tor
sirr verify
#    Tor Browser instead of a tor daemon?  add --socks-port 9150

# 3. Crawl some seeds
sirr crawl --seed http://duckduckgogg42xjoc72x3sjasowoarfbgcmvfimaftt6twagswzczad.onion/ \
           --max-pages 20 --max-per-host 5 --delay 3

# 4. Search
sirr search "market"
sirr search "market" --near 8        # proximity
sirr search "bazaaar"                # spelling is corrected
sirr search "merchant"               # synonyms are expanded

# 5. Keep an eye on it
sirr alerts add "shortwave radio"
sirr crawl --seed ...                # new hits are reported at the end of the crawl
sirr changes                         # which pages changed, and what changed
sirr stats
sirr tui                             # full-screen terminal search
```

## Commands

| Command | What it does |
| --- | --- |
| `crawl` | Fetch pages over SOCKS5, honouring robots.txt, rate limits and the per-host cap |
| `index` | Rebuild the FTS5 index and the vocabulary, then re-check alerts |
| `search` | Query the local index: title, snippet, `.onion` address, visit time |
| `stats` | Documents, hosts, versions, blocked pages, outcomes, top hosts |
| `alerts` | `add` / `list` / `hits` keyword alerts |
| `changes` | Pages that changed between crawls, with `+`/`-` lines per snapshot |
| `export` | Results as JSON, CSV or a standalone HTML report |
| `tui` | Interactive terminal search (curses) |
| `verify` | Visit a real `.onion` through your Tor and print the proof |
| `doctor` | Say exactly what is missing when Tor is not running, per OS |
| `audit` | The request log: time, status, bytes, outcome |
| `blocked` | URLs refused by the blocklist, with the reason |

Common flags: `--socks-host`, `--socks-port` (9050 daemon, 9150 Tor Browser),
`--delay`, `--max-pages`, `--max-per-host`, `--max-depth`, `--db`, `--audit`,
`--blocklist`.

## Features beyond a plain grep

- **Synonyms, spelling and proximity.** `merchant` finds pages that say *vendor*;
  `bazaaar` finds *bazaar*; `--near 8` finds two words within eight tokens of each
  other. The expansion is printed (`interpreted: ...`) so you can see what ran.
- **Alerts.** Register a phrase; every crawl and every `index` reports new pages that
  match it, once.
- **Change tracking.** Every fetch is hashed. When a page changes, sirr stores a new
  version with the added and removed lines, so `sirr changes --url <page>` shows what
  actually moved.
- **Exports.** JSON, CSV, and a dark, self-contained HTML report you can hand to
  someone who does not have sirr.
- **Audit trail.** Every request — including the refusals — lands in `audit.jsonl` and
  in the `audit` table. That is the evidence that the tool only read.
- **Terminal UI.** `sirr tui` for typing queries without retyping the CLI.

![search](docs/screenshots/02-search.png)

## How it compares

Two public onion search engines people usually name:

| | **Ahmia** | **Torch** | **sirr** |
| --- | --- | --- | --- |
| Index size | large, years of crawling, publicly hosted | very large, oldest onion index | **small: whatever you crawled yourself** |
| Curation | filters known abuse, has a blocklist | minimal filtering | blocklist is local and yours to edit |
| Where the data lives | their servers | their servers | **your disk, one SQLite file** |
| Query features | keyword search | keyword search | keyword + synonyms + spell fix + proximity |
| Change history | no | no | **yes, per page, with a diff** |
| Alerts | no | no | **yes** |
| Audit trail of what was fetched | no | no | **yes, every request** |
| Export | no | no | **JSON / CSV / HTML** |

**Where sirr is better:** it is private and inspectable. Nothing about your queries
leaves the machine, the index is a file you can copy or delete, every fetch is logged,
and it tells you when a page changed and what changed. It also refuses — in code — to
touch a shop or an account page, which a general crawler does not.

**Where sirr is behind:** coverage. Ahmia and Torch have crawled for years with many
machines; sirr sees only the seeds you give it and what they link to, at one request
every few seconds. It has no link graph, no ranking across millions of pages, no
uptime guarantee, and no onion-service discovery beyond following links. If you want a
big index, use them; if you want a small index you control and can prove things about,
use this.

## How it was verified

The build environment had **no tor daemon and no root**, so no real onion service could
be reached from it. Instead the whole path was verified against a local SOCKS5 proxy
(`tests/socks5_server.py`, a ~150-line SOCKS5 + static server) serving local HTML
fixtures that behave like onion sites, including robots.txt rules, a login page, a
payment form, a blocklisted page and a page that changes between crawls.

```bash
python3 -m unittest discover -s tests -t . -v
```

18 tests, all passing. What they assert:

- the crawl reaches pages through SOCKS5 and indexes them (`crawl → index → search`);
- `robots.txt` `Disallow` is obeyed while an explicit `Allow` inside it still works;
- a login page and a payment page are skipped and never indexed;
- a page that trips the blocklist is recorded with its reason and **its text is never stored**;
- **every request the proxy saw was a `GET`** — the proof that nothing was submitted;
- the per-host delay and the per-host page budget held;
- search returns title, snippet, `.onion` address and visit time;
- synonym expansion, spelling correction and proximity each return results;
- an alert fires on a new crawl, a changed page is stored as version 2 with a diff;
- JSON/CSV/HTML exports and the JSONL audit log are complete.

The screenshots in `docs/screenshots/` are renders of the captured output of
`tools/demo.sh`, which runs exactly that flow (`tools/demo.sh` regenerates them from a
live run against the local proxy).

![changes](docs/screenshots/03-changes.png)

## The real thing: `sirr verify`

On a machine with Tor running, nothing needs to change — same commands, just point at
your SOCKS5 port:

```bash
sirr verify                          # tor daemon on 127.0.0.1:9050
sirr verify --socks-port 9150        # Tor Browser
sirr crawl --seed http://<address>.onion/ --max-pages 10
```

`sirr verify` checks three things in order — the SOCKS5 port answers, a real `.onion`
host accepts the CONNECT, and the page comes back — then prints the status code, byte
count, title and time, and writes the record to the audit log. Its default target is
the DuckDuckGo onion service (`duckduckgogg42xjoc72x3sjasowoarfbgcmvfimaftt6twagswzczad.onion`).
If any step fails it says which one and points at `sirr doctor`, which prints the exact
install commands for Linux, macOS, Windows (Tor Browser or Expert Bundle), Termux and
Docker.

![verify](docs/screenshots/04-verify.png)

## Design notes

- **HTTP over a socket, not `urllib`.** Python's `urllib` does not speak SOCKS5, so
  sirr does the handshake itself (`sirr/socks5.py`) and writes the HTTP/1.1 request by
  hand. That is also why the "GET only" rule is structural rather than a convention.
- **Nothing is executed.** No JavaScript, no plugins, no PDFs, no archives. The parser
  is `html.parser`; anything it cannot read as text is skipped and logged.
- **The index is plain SQLite.** `docs`, `docs_fts` (FTS5, external content),
  `snapshots`, `audit`, `blocked`, `alerts`, `alert_hits`, `vocab`. Copy the `.db` file
  and you have the whole index.
- **Scoring** is FTS5 `bm25` with the title weighted 6×, description 3×, body 1×.

## Layout

```
sirr/            the package (cli, crawler, httpc, socks5, robots, extract, safety,
                 store, search, export, tui, data/synonyms.txt, data/blocklist.txt)
tests/           socks5_server.py, serve_fixtures.py, fixtures/hosts/*, test_e2e.py
tools/           demo.sh (regenerates the screenshots), make_shots.py
docs/            screenshots, verification output
POLICY.md        the enforced read-only limits, spelled out
```

## License

MIT — see [LICENSE](LICENSE).
