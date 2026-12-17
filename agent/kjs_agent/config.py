import os
from dataclasses import dataclass, field

VERSION = "0.2.1"


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


@dataclass
class AgentConfig:
    website_url: str = field(default_factory=lambda: _env("AGENT_WEBSITE_URL", "http://localhost:8000").rstrip("/"))
    agent_secret: str = field(default_factory=lambda: _env("AGENT_SECRET"))
    searxng_url: str = field(default_factory=lambda: _env("AGENT_SEARXNG_URL").rstrip("/"))   # empty = web search off
    ollama_url: str = field(default_factory=lambda: _env("AGENT_OLLAMA_URL").rstrip("/"))     # empty = rules only
    ollama_model: str = field(default_factory=lambda: _env("AGENT_OLLAMA_MODEL", "qwen2.5:7b"))
    store_path: str = field(default_factory=lambda: _env("AGENT_STORE_PATH", "agent_state.db"))
    bot_info_url: str = field(default_factory=lambda: _env("AGENT_BOT_INFO_URL", "https://kjsindia.com/bot"))
    per_domain_delay: float = field(default_factory=lambda: float(_env("AGENT_PER_DOMAIN_DELAY", "5")))
    max_pages_per_site: int = field(default_factory=lambda: int(_env("AGENT_MAX_PAGES_PER_SITE", "6")))
    concurrency: int = field(default_factory=lambda: int(_env("AGENT_CONCURRENCY", "4")))
    max_queries_per_run: int = field(default_factory=lambda: int(_env("AGENT_MAX_QUERIES_PER_RUN", "12")))
    # Seconds between web searches. Free search engines block servers that search too fast.
    search_delay: float = field(default_factory=lambda: float(_env("AGENT_SEARCH_DELAY", "7")))
    # Shops from the map with no website, phone or email: how many to look up on the web per run.
    max_site_lookups: int = field(default_factory=lambda: int(_env("AGENT_MAX_SITE_LOOKUPS", "20")))
    recheck_days: int = field(default_factory=lambda: int(_env("AGENT_RECHECK_DAYS", "30")))
    poll_seconds: int = field(default_factory=lambda: int(_env("AGENT_POLL_SECONDS", "60")))
    # Headless browser fallback for JavaScript websites (needs Playwright + Chromium). Off by default: uses ~300-500 MB.
    browser: bool = field(default_factory=lambda: _env("AGENT_BROWSER", "0").lower() in ("1", "true", "on", "yes"))
    browser_pages: int = field(default_factory=lambda: int(_env("AGENT_BROWSER_PAGES", "2")))
    # With AI on: how many 120-line parts of one official list / PDF the AI splits into companies (rules do the rest).
    ai_list_chunks: int = field(default_factory=lambda: int(_env("AGENT_AI_LIST_CHUNKS", "20")))
    max_page_bytes: int = 5_000_000
    max_pdf_bytes: int = 10_000_000
    timeout_seconds: float = 25.0

    @property
    def user_agent(self) -> str:
        return f"KJSLeadAgent/{VERSION} (+{self.bot_info_url})"

    @property
    def robots_token(self) -> str:
        return "KJSLeadAgent"
