"""The crawler. GET only, robots-aware, rate-limited, bounded per host."""
import time
from collections import Counter, deque
from urllib.parse import urljoin, urlsplit, urlunsplit

from . import extract, httpc, robots, safety


def normalize(url):
    """Canonical form: no fragment, no default port, lower-case host."""
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        return ""
    host = (parts.hostname or "").lower()
    if not host:
        return ""
    netloc = host
    if parts.port and parts.port not in (80, 443):
        netloc = "%s:%d" % (host, parts.port)
    path = parts.path or "/"
    return urlunsplit((scheme, netloc, path, parts.query, ""))


class Crawler:
    def __init__(self, cfg, store, blocklist=None, out=print):
        self.cfg = cfg
        self.store = store
        self.blocklist = blocklist or safety.Blocklist.load()
        self.out = out
        self.robots_cache = {}
        self.last_hit = {}
        self.per_host = Counter()
        self.pages = 0
        self.stats = Counter()

    # -- robots -------------------------------------------------------
    def _robots(self, url):
        if not self.cfg.respect_robots:
            return robots.Rules(), 0
        parts = urlsplit(url)
        host = parts.hostname
        if host in self.robots_cache:
            return self.robots_cache[host]
        rules = robots.Rules()
        rurl = robots.robots_url(url)
        try:
            self._wait(host)
            resp = httpc.request(rurl, self.cfg)
            self.last_hit[host] = time.time()
            if resp.status == 200:
                rules = robots.Rules.parse(resp.text)
                self.store.audit(rurl, host, resp.status, resp.byte_count,
                                 int(resp.elapsed * 1000), "robots", "")
            else:
                self.store.audit(rurl, host, resp.status, resp.byte_count,
                                 int(resp.elapsed * 1000), "robots-none", "")
        except httpc.FetchError as exc:
            self.store.audit(rurl, host, 0, 0, 0, "robots-error", str(exc)[:200])
        self.robots_cache[host] = rules
        return rules

    def _wait(self, host):
        delay = self.cfg.delay
        rules = self.robots_cache.get(host)
        if rules is not None and rules.crawl_delay:
            delay = max(delay, rules.crawl_delay)
        last = self.last_hit.get(host)
        if last is not None:
            gap = delay - (time.time() - last)
            if gap > 0:
                time.sleep(gap)

    # -- one page -----------------------------------------------------
    def fetch_page(self, url):
        """Fetch and store one page. Returns a small outcome dict."""
        host = urlsplit(url).hostname or ""
        reason = self.blocklist.check_url(url) or safety.url_is_interactive(url)
        if reason:
            self.store.audit(url, host, 0, 0, 0, "skipped-url", reason)
            self.stats["skipped_url"] += 1
            self.out("  - refused          %s (%s)" % (url, reason))
            return {"url": url, "outcome": "skipped-url", "note": reason}

        rules = self._robots(url)
        path = urlsplit(url).path or "/"
        if not rules.allowed(path, "sirr"):
            self.store.audit(url, host, 0, 0, 0, "robots-disallow", path)
            self.stats["robots_disallow"] += 1
            self.out("  - robots disallow  %s" % url)
            return {"url": url, "outcome": "robots-disallow", "note": path}

        self._wait(host)
        try:
            resp = httpc.request(url, self.cfg)
        except httpc.FetchError as exc:
            self.last_hit[host] = time.time()
            self.store.audit(url, host, 0, 0, 0, "error", str(exc)[:200])
            self.stats["error"] += 1
            self.out("  ! error            %s (%s)" % (url, exc))
            return {"url": url, "outcome": "error", "note": str(exc)}
        self.last_hit[host] = time.time()
        elapsed_ms = int(resp.elapsed * 1000)

        if resp.status != 200:
            self.store.audit(url, host, resp.status, resp.byte_count, elapsed_ms, "http-error", "")
            self.stats["http_error"] += 1
            return {"url": url, "outcome": "http-error", "note": "status %d" % resp.status}
        if resp.content_type and "html" not in resp.content_type and \
                not resp.content_type.startswith("text/"):
            self.store.audit(url, host, resp.status, resp.byte_count, elapsed_ms,
                             "skipped-type", resp.content_type)
            self.stats["skipped_type"] += 1
            return {"url": url, "outcome": "skipped-type", "note": resp.content_type}

        page = extract.parse(resp.text)
        title = extract.clean_title(page, url)
        text = page.text

        interactive = page.interactive()
        if interactive:
            self.store.audit(url, host, resp.status, resp.byte_count, elapsed_ms,
                             "skipped-interactive", interactive)
            self.stats["skipped_interactive"] += 1
            self.out("  - interactive      %s (%s)" % (url, interactive))
            return {"url": url, "outcome": "skipped-interactive", "note": interactive,
                    "links": []}

        hit = self.blocklist.check_content(title, page.description, text)
        if hit:
            self.store.block(url, host, hit)
            self.store.audit(url, host, resp.status, resp.byte_count, elapsed_ms,
                             "blocked-content", hit)
            self.stats["blocked"] += 1
            self.out("  x blocked          %s (%s)" % (url, hit))
            return {"url": url, "outcome": "blocked-content", "note": hit, "links": []}

        changed, version, diff = self.store.put_doc(
            url, host, title, page.description, text, resp.status, resp.byte_count)
        self.store.audit(url, host, resp.status, resp.byte_count, elapsed_ms, "fetched", "")
        self.stats["fetched"] += 1
        if changed:
            self.stats["new" if version == 1 else "changed"] += 1
        self.out("  + %-16s %s  %d B  %d links  %.2fs%s" % (
            "new" if version == 1 else ("changed v%d" % version if changed else "unchanged"),
            url, resp.byte_count, len(page.links), resp.elapsed,
            "" if not changed or version == 1 else
            " (+%d/-%d lines)" % (diff["added"], diff["removed"])))

        links = []
        if "nofollow" not in page.meta_robots:
            base = resp.url
            for href in page.links:
                if href.startswith(("mailto:", "javascript:", "#", "magnet:", "data:")):
                    continue
                links.append(urljoin(base, href))
        return {"url": url, "outcome": "fetched", "title": title,
                "links": links, "version": version, "changed": changed}

    # -- the loop -----------------------------------------------------
    def run(self, seeds):
        queue = deque()
        for seed in seeds:
            url = normalize(seed)
            if url:
                queue.append((url, 0))
        seen = set()
        self.out("sirr crawl: %d seed(s), max %d pages, %d/host, %.1fs delay, via SOCKS5 %s:%d" % (
            len(queue), self.cfg.max_pages, self.cfg.max_per_host, self.cfg.delay,
            self.cfg.socks_host, self.cfg.socks_port))
        while queue and self.pages < self.cfg.max_pages:
            url, depth = queue.popleft()
            if url in seen:
                continue
            seen.add(url)
            host = urlsplit(url).hostname or ""
            if self.cfg.only_onion and not safety.is_onion_host(host):
                self.store.audit(url, host, 0, 0, 0, "skipped-host", "not .onion")
                self.stats["skipped_host"] += 1
                continue
            if self.per_host[host] >= self.cfg.max_per_host:
                self.store.audit(url, host, 0, 0, 0, "skipped-budget", "per-host cap")
                self.stats["skipped_budget"] += 1
                continue
            self.per_host[host] += 1
            self.pages += 1
            self.out("[%02d] %s" % (self.pages, url))
            result = self.fetch_page(url)
            if result["outcome"] == "fetched" and depth < self.cfg.max_depth:
                for link in result["links"]:
                    norm = normalize(link)
                    if norm and norm not in seen:
                        queue.append((norm, depth + 1))
        return dict(self.stats)
