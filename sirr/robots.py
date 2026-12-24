"""robots.txt parsing and matching (RFC 9309, longest-match wins)."""
from urllib.parse import urlsplit


class Rules:
    def __init__(self, groups=None, crawl_delay=None):
        self.groups = groups or []          # list of (agents, [(allow, path)])
        self.crawl_delay = crawl_delay

    def allowed(self, path, user_agent="sirr"):
        rules = self._rules_for(user_agent)
        best_len = -1
        best_allow = True
        for allow, pattern in rules:
            if _match(pattern, path):
                if len(pattern) > best_len or (len(pattern) == best_len and allow):
                    best_len = len(pattern)
                    best_allow = allow
        return best_allow

    def _rules_for(self, user_agent):
        ua = user_agent.lower()
        chosen = []
        star = []
        for agents, rules in self.groups:
            if any(a == "*" for a in agents):
                star.extend(rules)
            elif any(a and a in ua for a in agents):
                chosen.extend(rules)
        return chosen if chosen else star

    @classmethod
    def parse(cls, text):
        groups = []
        agents = []
        rules = []
        crawl_delay = None
        seen_rule = False
        for raw in (text or "").splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line or ":" not in line:
                continue
            field, value = line.split(":", 1)
            field = field.strip().lower()
            value = value.strip()
            if field == "user-agent":
                if seen_rule:
                    groups.append((agents, rules))
                    agents, rules, seen_rule = [], [], False
                agents.append(value.lower())
            elif field in ("allow", "disallow"):
                seen_rule = True
                if value == "" and field == "disallow":
                    continue
                rules.append((field == "allow", value))
            elif field == "crawl-delay":
                try:
                    crawl_delay = float(value)
                except ValueError:
                    pass
        if agents or rules:
            groups.append((agents, rules))
        return cls(groups, crawl_delay)


def _match(pattern, path):
    if not pattern:
        return False
    anchored = pattern.endswith("$")
    if anchored:
        pattern = pattern[:-1]
    if "*" in pattern:
        import fnmatch
        return fnmatch.fnmatchcase(path, pattern + ("" if anchored else "*"))
    return path.startswith(pattern)


def robots_url(url):
    parts = urlsplit(url)
    return "%s://%s/robots.txt" % (parts.scheme, parts.netloc)
