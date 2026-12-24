"""Enforced limits: URL deny list, interactive-page deny list, content blocklist.

The blocklist is a heuristic, not a classifier. When it fires, sirr stores the
URL and the reason only - never the page text - and moves on.
"""
import os
import re

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

# Paths that belong to a shop or an account: never fetched, never indexed.
URL_DENY_PATHS = (
    "/login", "/signin", "/sign-in", "/sign_in", "/auth", "/register", "/signup",
    "/checkout", "/cart", "/basket", "/pay", "/payment", "/purchase", "/order",
    "/wallet", "/deposit", "/withdraw", "/account", "/profile", "/settings",
    "/message", "/messages", "/inbox", "/compose", "/pm/", "/contact-seller",
    "/add-to-cart", "/buy", "/sell", "/submit",
)

# Default content indicators. Override with --blocklist FILE.
DEFAULT_TERMS = (
    "child sexual abuse material",
    "csam",
    "child porn",
    "childporn",
    "child sex",
    "preteen sex",
    "underage sex",
    "lolita",
    "pedo",
    "jailbait",
)


class Blocklist:
    def __init__(self, terms=None, hosts=None, paths=None):
        self.terms = [t.lower() for t in (terms if terms is not None else DEFAULT_TERMS)]
        self.hosts = [h.lower() for h in (hosts or [])]
        self.paths = [p.lower() for p in (paths or [])]

    @classmethod
    def load(cls, path=None):
        terms, hosts, paths = list(DEFAULT_TERMS), [], []
        if path and os.path.exists(path):
            with open(path, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.split("#", 1)[0].strip()
                    if not line:
                        continue
                    if line.startswith("host "):
                        hosts.append(line[5:].strip())
                    elif line.startswith("path "):
                        paths.append(line[5:].strip())
                    elif line.startswith("term "):
                        terms.append(line[5:].strip())
        return cls(terms, hosts, paths)

    def check_url(self, url):
        """Reason string if the URL itself is off limits, else ''."""
        low = url.lower()
        for host in self.hosts:
            if host and host in low:
                return "blocklisted host"
        for path in self.paths:
            if path and path in low:
                return "blocklisted path"
        return ""

    def check_content(self, title, description, text):
        """Reason string if the page content trips the blocklist, else ''."""
        haystack = ("%s\n%s\n%s" % (title, description, text)).lower()
        for term in self.terms:
            if term and term in haystack:
                return "content indicator: %s" % term
        return ""


def url_is_interactive(url):
    """Reason string if the URL path looks like a shop or account endpoint."""
    path = re.sub(r"^https?://[^/]+", "", url.lower()).split("?")[0]
    for deny in URL_DENY_PATHS:
        if path.startswith(deny):
            return "interactive endpoint %s" % deny
    return ""


def is_onion_host(host):
    return bool(host) and host.lower().endswith(".onion")
