"""Runtime configuration for sirr."""
from dataclasses import dataclass

DEFAULT_UA = "sirr/0.2 (read-only .onion indexer; +https://github.com/shenoudaemad/sirr)"


@dataclass
class Config:
    """Everything the fetcher and crawler are allowed to do is set here."""

    # transport
    socks_host: str = "127.0.0.1"
    socks_port: int = 9050
    socks_user: str = ""
    socks_pass: str = ""
    timeout: float = 20.0

    # crawl budget
    max_pages: int = 50
    max_per_host: int = 20
    max_depth: int = 3
    delay: float = 2.0
    max_body_bytes: int = 2_000_000

    # identity
    user_agent: str = DEFAULT_UA

    # files
    db: str = "sirr.db"
    audit: str = "audit.jsonl"

    # limits
    respect_robots: bool = True
    follow_redirects: int = 3
    only_onion: bool = True
