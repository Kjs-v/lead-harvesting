import logging
import os
from dataclasses import dataclass, field

log = logging.getLogger("kjs_agent")

VERSION = "0.4.0"

# Free AI services that accept the common "OpenAI-style" request. The model names are the defaults chosen in Dec 2026;
# free model lists change often, so each can be changed in .env without a code change (AGENT_AI_<NAME>_MODEL).
# A service can have several models, comma-separated, tried in that order (one key for all of them).
# rpm = requests per minute the agent allows itself for each model, kept under each free tier's limit.
AI_DEFAULTS: dict[str, dict] = {
    "gemini": {"url": "https://generativelanguage.googleapis.com/v1beta/openai", "model": "gemini-flash-latest", "rpm": 8},
    "groq": {"url": "https://api.groq.com/openai/v1", "model": "openai/gpt-oss-20b,qwen/qwen3-32b", "rpm": 20},
    # Zhipu (Z.ai, China): GLM "Flash" models are free for registered developers. China site: open.bigmodel.cn/api/paas/v4
    "zhipu": {"url": "https://api.z.ai/api/paas/v4", "model": "glm-4.7-flash,glm-4.5-flash", "rpm": 10},
    "mistral": {"url": "https://api.mistral.ai/v1", "model": "mistral-small-latest", "rpm": 20},
    # Alibaba Model Studio (Qwen's own service, international site): free quota for new accounts, then paid.
    "qwen": {"url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "model": "qwen-flash,qwen-plus", "rpm": 20},
    # SiliconFlow (China): some Qwen models are free on the China site (siliconflow.cn).
    "siliconflow": {"url": "https://api.siliconflow.cn/v1", "model": "Qwen/Qwen3-8B,Qwen/Qwen2.5-7B-Instruct", "rpm": 20},
    # OpenRouter: only models ending in ":free" cost nothing; about 50 free requests a day for the whole account.
    "openrouter": {"url": "https://openrouter.ai/api/v1",
                   "model": "qwen/qwen3.8-27b:free,z-ai/glm-4.7-flash:free,meta-llama/llama-3.3-70b-instruct:free",
                   "rpm": 6},
}
DEFAULT_AI_ORDER = "gemini,groq,zhipu,mistral,qwen,siliconflow,openrouter,ollama"


def _models(text: str) -> list[str]:
    out: list[str] = []
    for m in (x.strip() for x in text.split(",")):
        if m and m not in out:
            out.append(m)
    return out


def _short(model: str) -> str:
    return model.rsplit("/", 1)[-1]


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


@dataclass
class AgentConfig:
    website_url: str = field(default_factory=lambda: _env("AGENT_WEBSITE_URL", "http://localhost:8000").rstrip("/"))
    agent_secret: str = field(default_factory=lambda: _env("AGENT_SECRET"))
    searxng_url: str = field(default_factory=lambda: _env("AGENT_SEARXNG_URL").rstrip("/"))   # empty = web search off
    ollama_url: str = field(default_factory=lambda: _env("AGENT_OLLAMA_URL").rstrip("/"))     # empty = rules only
    ollama_model: str = field(default_factory=lambda: _env("AGENT_OLLAMA_MODEL", "qwen2.5:7b"))
    # AI models to use, in order. When one is at its limit or failing, the next one answers. See ai_providers().
    ai_order: str = field(default_factory=lambda: _env("AGENT_AI_ORDER") or DEFAULT_AI_ORDER)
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
    # Trade fair exhibitor lists: pages read from the fair websites per run (lists, sitemaps, exhibitor pages).
    # Pages already read are kept for FAIR_CACHE_DAYS and not fetched again.
    fair_pages_per_run: int = field(default_factory=lambda: int(_env("AGENT_FAIR_PAGES_PER_RUN", "60")))
    ai_list_chunks: int = field(default_factory=lambda: int(_env("AGENT_AI_LIST_CHUNKS", "20")))
    max_page_bytes: int = 5_000_000
    max_pdf_bytes: int = 10_000_000
    timeout_seconds: float = 25.0

    def ai_providers(self) -> list[dict]:
        """The AI models switched on, in the order of AGENT_AI_ORDER. A hosted service is on when its API key is set
        (AGENT_AI_<NAME>_KEY); Ollama when AGENT_OLLAMA_URL is set. Models, address and requests per minute can be
        changed with AGENT_AI_<NAME>_MODEL (comma-separated, tried in order), _URL and _RPM. Services not in
        AI_DEFAULTS need _URL, _MODEL and _KEY. A service with several models shows them as "service:model"."""
        out, seen = [], set()
        for name in [n.strip().lower() for n in self.ai_order.split(",") if n.strip()]:
            if name in seen:
                continue
            seen.add(name)
            if name == "ollama":
                if self.ollama_url:
                    models = _models(self.ollama_model)
                    out += [{"name": "ollama" if len(models) == 1 else f"ollama:{m}", "group": "ollama", "kind": "ollama",
                             "url": self.ollama_url, "model": m, "key": "", "rpm": 0} for m in models]
                continue
            d = AI_DEFAULTS.get(name, {})
            up = name.upper()
            key = _env(f"AGENT_AI_{up}_KEY")
            # An empty setting (Docker passes unset ones as "") means the built-in default.
            url = (_env(f"AGENT_AI_{up}_URL") or d.get("url", "")).rstrip("/")
            models = _models(_env(f"AGENT_AI_{up}_MODEL") or d.get("model", ""))
            if not key:
                continue  # not signed up for this one: skip it quietly
            if not (url and models):
                log.warning("AI service %s skipped: set AGENT_AI_%s_URL and AGENT_AI_%s_MODEL", name, up, up)
                continue
            try:
                rpm = float(_env(f"AGENT_AI_{up}_RPM") or d.get("rpm", 10))
            except ValueError:
                rpm = float(d.get("rpm", 10))
            out += [{"name": name if len(models) == 1 else f"{name}:{_short(m)}", "group": name, "kind": "openai",
                     "url": url, "model": m, "key": key, "rpm": rpm} for m in models]
        return out

    @property
    def user_agent(self) -> str:
        return f"KJSLeadAgent/{VERSION} (+{self.bot_info_url})"

    @property
    def robots_token(self) -> str:
        return "KJSLeadAgent"
