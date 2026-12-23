"""Several AI models in order: the next one answers when one is at its limit, failing or set up wrong."""
import json
from collections import Counter

import httpx
import pytest
import respx

from kjs_agent.config import AgentConfig
from kjs_agent.pipeline import ai as ai_mod
from kjs_agent.pipeline.ai import AI, usage_note

GEM = "https://gem.test/v1/chat/completions"
GROQ = "https://groq.test/v1/chat/completions"
OLLAMA = "http://ollama:11434/api/chat"

VERDICT = {"is_company": True, "buyer_type": "importer", "products": ["coffee"], "matches_task": True,
           "people": [{"name": "Jane Doe", "role": "Purchase Manager"}, {"name": "Invented Person", "role": "CEO"}]}
PAGE = "Acme Imports LLC imports instant coffee. Purchase Manager: Jane Doe."
TASK = {"products": ["instant coffee"], "countries": ["AE"], "buyer_types": ["importer"]}


def chat(content) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content if isinstance(content, str) else json.dumps(content)}}]})


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    async def sleep(self, s):
        self.t += s


def make_ai(clock, rpm=0, with_ollama=False):
    providers = [
        {"name": "gemini", "kind": "openai", "url": "https://gem.test/v1", "model": "g-model", "key": "KEY-G", "rpm": rpm},
        {"name": "groq", "kind": "openai", "url": "https://groq.test/v1", "model": "q-model", "key": "KEY-Q", "rpm": rpm},
    ]
    if with_ollama:
        providers.append({"name": "ollama", "kind": "ollama", "url": "http://ollama:11434", "model": "qwen2.5:3b"})
    return AI(providers=providers, clock=clock, sleep=clock.sleep)


@respx.mock
async def test_first_model_answers_and_gets_the_key_and_json_mode():
    clock = Clock()
    gem = respx.post(GEM).mock(return_value=chat(VERDICT))
    groq = respx.post(GROQ).mock(return_value=chat(VERDICT))
    ai = make_ai(clock)
    v = await ai.judge_page(PAGE, TASK)
    assert v.buyer_type == "importer"
    assert [p.name for p in v.people] == ["Jane Doe"]  # names not on the page are still dropped
    assert gem.call_count == 1 and groq.call_count == 0
    req = gem.calls[0].request
    assert req.headers["authorization"] == "Bearer KEY-G"
    body = json.loads(req.content)
    assert body["model"] == "g-model" and body["response_format"] == {"type": "json_object"}
    assert "JSON schema" in body["messages"][0]["content"]
    await ai.client.aclose()


@respx.mock
async def test_model_at_its_limit_is_rested_and_the_next_one_answers():
    clock = Clock()
    gem = respx.post(GEM).mock(return_value=httpx.Response(429, json={"error": "rate limit"}))
    groq = respx.post(GROQ).mock(return_value=chat(VERDICT))
    ai = make_ai(clock)
    assert (await ai.judge_page(PAGE, TASK)).buyer_type == "importer"
    assert gem.call_count == 1 and groq.call_count == 1
    # While gemini rests, it is not asked at all.
    await ai.judge_page(PAGE, TASK)
    assert gem.call_count == 1 and groq.call_count == 2
    # After the rest (60 s for a first "too many requests") it is asked first again.
    clock.t += ai_mod.LIMIT_REST + 1
    gem.mock(return_value=chat(VERDICT))
    await ai.judge_page(PAGE, TASK)
    assert gem.call_count == 2 and groq.call_count == 2
    await ai.client.aclose()


@respx.mock
async def test_rest_follows_retry_after_and_daily_quota_rests_longer():
    clock = Clock()
    respx.post(GEM).mock(return_value=httpx.Response(429, headers={"retry-after": "300"}, text="slow down"))
    respx.post(GROQ).mock(return_value=httpx.Response(429, text="Rate limit reached: requests per day (RPD)"))
    ai = make_ai(clock)
    assert await ai.judge_page(PAGE, TASK) is None  # nobody free: the rules are used
    gem, groq = ai.providers
    assert gem.rest_until == pytest.approx(clock.t + 300)
    assert groq.rest_until == pytest.approx(clock.t + ai_mod.DAILY_REST)
    assert ai.usage[("-", "none")] == 1
    await ai.client.aclose()


@respx.mock
async def test_limits_in_a_row_rest_longer_each_time_and_reset_after_success():
    clock = Clock()
    gem = respx.post(GEM).mock(return_value=httpx.Response(429))
    respx.post(GROQ).mock(return_value=chat(VERDICT))
    ai = make_ai(clock)
    g = ai.providers[0]
    rests = []
    for _ in range(3):
        await ai.judge_page(PAGE, TASK)
        rests.append(g.rest_until - clock.t)
        clock.t = g.rest_until + 1
    assert rests == [60, 120, 240]
    gem.mock(return_value=chat(VERDICT))
    await ai.judge_page(PAGE, TASK)
    assert g.limit_hits == 0
    await ai.client.aclose()


@respx.mock
async def test_wrong_key_or_model_rests_long_and_never_logs_the_key(caplog):
    clock = Clock()
    respx.post(GEM).mock(return_value=httpx.Response(404, json={"error": "model not found"}))
    respx.post(GROQ).mock(return_value=chat(VERDICT))
    ai = make_ai(clock)
    assert (await ai.judge_page(PAGE, TASK)) is not None
    assert ai.providers[0].rest_until == clock.t + ai_mod.BAD_SETUP_REST
    assert "check its API key" in caplog.text and "KEY-G" not in caplog.text
    assert "KEY-G" not in repr(ai.providers[0])
    await ai.client.aclose()


@respx.mock
async def test_unusable_answers_go_to_the_next_model_and_rest_after_strikes():
    clock = Clock()
    respx.post(GEM).mock(side_effect=[chat("not json"), chat({"is_company": True}), chat("```json\n" + json.dumps(VERDICT) + "\n```")]
                         + [httpx.Response(500)] * 3)
    groq = respx.post(GROQ).mock(return_value=chat(VERDICT))
    ai = make_ai(clock)
    for _ in range(3):
        assert await ai.judge_page(PAGE, TASK) is not None
    assert groq.call_count == 2  # the third gemini answer came in a ```json fence and was used
    g = ai.providers[0]
    assert g.strikes == 0 and g.rest_until == 0
    for _ in range(3):  # three server errors in a row: rested
        await ai.judge_page(PAGE, TASK)
    assert g.rest_until == clock.t + ai_mod.FAIL_REST
    await ai.client.aclose()


@respx.mock
async def test_network_failure_tries_the_next_model():
    clock = Clock()
    respx.post(GEM).mock(side_effect=httpx.ConnectTimeout("timeout"))
    respx.post(GROQ).mock(return_value=chat(VERDICT))
    ai = make_ai(clock)
    assert (await ai.judge_page(PAGE, TASK)) is not None
    assert ai.usage[("gemini", "error")] == 1 and ai.usage[("groq", "ok")] == 1
    await ai.client.aclose()


@respx.mock
async def test_requests_are_spaced_and_spill_over_to_the_next_model():
    clock = Clock()
    gem = respx.post(GEM).mock(return_value=chat(VERDICT))
    groq = respx.post(GROQ).mock(return_value=chat(VERDICT))
    ai = make_ai(clock, rpm=6)  # one request every 10 s per model
    for _ in range(2):
        await ai.judge_page(PAGE, TASK)
    assert gem.call_count == 1 and groq.call_count == 1  # gemini's slot was taken: groq answered at once
    await ai.judge_page(PAGE, TASK)  # both busy: waits for the first free slot (10 s), no error
    assert gem.call_count == 2 and clock.t == pytest.approx(1010)
    await ai.client.aclose()


async def test_no_wait_longer_than_max_wait():
    clock = Clock()
    ai = make_ai(clock, rpm=1)  # one request a minute
    for p in ai.providers:
        p.next_slot = clock.t + 59
    assert await ai.ask("x", {}, lambda d: d) is None
    assert clock.t == 1000  # did not sleep
    await ai.client.aclose()


@respx.mock
async def test_local_ollama_is_the_last_fallback_and_lists_work_too():
    clock = Clock()
    respx.post(GEM).mock(return_value=httpx.Response(429))
    respx.post(GROQ).mock(return_value=httpx.Response(401))
    respx.post(OLLAMA).mock(return_value=httpx.Response(200, json={"message": {"content": json.dumps(
        {"entries": [{"name": "Al Noor Trading LLC", "first_line": 0, "last_line": 1}]})}}))
    ai = make_ai(clock, with_ollama=True)
    assert await ai.split_list(["Al Noor Trading LLC", "info@alnoor.ae"]) == [(0, 1, "Al Noor Trading LLC")]
    note = usage_note(ai.take_usage())
    assert note == "AI: gemini: at its limit 1× · groq: key or model name refused, check .env · ollama: 1 answers"
    assert ai.take_usage() == Counter()
    await ai.client.aclose()


def test_usage_note_mentions_rules_only():
    u = Counter({("gemini", "ok"): 12, ("gemini", "limit"): 2, ("groq", "bad_answer"): 1, ("-", "none"): 3})
    assert usage_note(u) == "AI: gemini: 12 answers, at its limit 2× · groq: failed 1× · rules only for 3 (no AI model free)"
    assert usage_note(Counter()) is None


def test_old_single_ollama_setup_still_works():
    ai = AI("http://ollama:11434", "qwen2.5:3b")
    assert ai.available and ai.names == ["ollama"]
    assert not AI().available


ALL_SERVICES = ("GEMINI", "GROQ", "ZHIPU", "MISTRAL", "QWEN", "SILICONFLOW", "OPENROUTER")


@pytest.fixture
def clean_env(monkeypatch):
    for k in ALL_SERVICES:
        for part in ("KEY", "MODEL", "URL", "RPM"):
            monkeypatch.delenv(f"AGENT_AI_{k}_{part}", raising=False)
    for k in ("AGENT_AI_ORDER", "AGENT_OLLAMA_URL", "AGENT_OLLAMA_MODEL"):
        monkeypatch.delenv(k, raising=False)
    return monkeypatch


def test_config_turns_on_only_services_with_a_key(clean_env):
    m = clean_env
    m.setenv("AGENT_AI_GROQ_KEY", "gsk_x")
    m.setenv("AGENT_AI_GEMINI_KEY", "g_x")
    m.setenv("AGENT_AI_GEMINI_MODEL", "gemini-other")
    m.setenv("AGENT_AI_GEMINI_RPM", "bad")
    m.setenv("AGENT_OLLAMA_URL", "http://ollama:11434")
    ps = AgentConfig().ai_providers()
    assert [p["name"] for p in ps] == ["gemini", "groq:gpt-oss-20b", "groq:qwen3-32b", "ollama"]
    assert ps[0]["model"] == "gemini-other" and ps[0]["rpm"] == 8 and ps[0]["url"].startswith("https://generativelanguage")
    assert {p["group"] for p in ps[1:3]} == {"groq"} and ps[2]["model"] == "qwen/qwen3-32b"
    m.setenv("AGENT_AI_ORDER", "groq, gemini, groq, unknown")
    m.setenv("AGENT_AI_UNKNOWN_KEY", "k")  # no URL or model known for it: skipped
    m.setenv("AGENT_AI_GROQ_MODEL", "qwen/qwen3-32b")
    assert [p["name"] for p in AgentConfig().ai_providers()] == ["groq", "gemini"]


def test_chinese_and_qwen_services(clean_env):
    m = clean_env
    for k in ALL_SERVICES:
        m.setenv(f"AGENT_AI_{k}_KEY", "k")
    m.setenv("AGENT_OLLAMA_URL", "http://ollama:11434")
    m.setenv("AGENT_OLLAMA_MODEL", "qwen2.5:3b, qwen2.5:1.5b")
    ps = AgentConfig().ai_providers()
    names = [p["name"] for p in ps]
    assert names == ["gemini", "groq:gpt-oss-20b", "groq:qwen3-32b", "zhipu:glm-4.7-flash", "zhipu:glm-4.5-flash",
                     "mistral", "qwen:qwen-flash", "qwen:qwen-plus", "siliconflow:Qwen3-8B",
                     "siliconflow:Qwen2.5-7B-Instruct", "openrouter:qwen3.8-27b:free", "openrouter:glm-4.7-flash:free",
                     "openrouter:llama-3.3-70b-instruct:free", "ollama:qwen2.5:3b", "ollama:qwen2.5:1.5b"]
    by = {p["name"]: p for p in ps}
    assert by["zhipu:glm-4.7-flash"]["url"] == "https://api.z.ai/api/paas/v4"
    assert by["qwen:qwen-flash"]["url"].startswith("https://dashscope-intl.aliyuncs.com")
    assert by["siliconflow:Qwen3-8B"]["model"] == "Qwen/Qwen3-8B"
    assert by["ollama:qwen2.5:1.5b"]["group"] == "ollama" and by["ollama:qwen2.5:1.5b"]["kind"] == "ollama"


ZAI = "https://zai.test/v4/chat/completions"


def service_ai(clock):
    return AI(providers=[
        {"name": "zhipu:glm-a", "group": "zhipu", "kind": "openai", "url": "https://zai.test/v4", "model": "glm-a", "key": "Z"},
        {"name": "zhipu:glm-b", "group": "zhipu", "kind": "openai", "url": "https://zai.test/v4", "model": "glm-b", "key": "Z"},
        {"name": "groq", "kind": "openai", "url": "https://groq.test/v1", "model": "q", "key": "Q"},
    ], clock=clock, sleep=clock.sleep)


def models_asked(route) -> list[str]:
    return [json.loads(c.request.content)["model"] for c in route.calls]


@respx.mock
async def test_busy_model_moves_to_the_next_model_of_the_same_service():
    clock = Clock()
    zai = respx.post(ZAI).mock(side_effect=[httpx.Response(429, text="too many requests"), chat(VERDICT)])
    ai = service_ai(clock)
    assert await ai.judge_page(PAGE, TASK) is not None
    assert models_asked(zai) == ["glm-a", "glm-b"]
    a, b, _ = ai.providers
    assert a.rest_until > clock.t and b.rest_until == 0  # only the busy model rests
    await ai.client.aclose()


@respx.mock
async def test_used_up_quota_or_wrong_key_rests_the_whole_service():
    clock = Clock()
    zai = respx.post(ZAI).mock(return_value=httpx.Response(429, text="daily quota exceeded"))
    groq = respx.post(GROQ).mock(return_value=chat(VERDICT))
    ai = service_ai(clock)
    assert await ai.judge_page(PAGE, TASK) is not None
    assert models_asked(zai) == ["glm-a"] and groq.call_count == 1  # glm-b not asked: same quota
    assert all(p.rest_until == clock.t + ai_mod.DAILY_REST for p in ai.providers[:2])

    clock.t += ai_mod.DAILY_REST + 1
    zai.mock(return_value=httpx.Response(401))
    await ai.judge_page(PAGE, TASK)
    assert all(p.rest_until == clock.t + ai_mod.BAD_SETUP_REST for p in ai.providers[:2])
    await ai.client.aclose()


@respx.mock
async def test_wrong_model_name_rests_only_that_model():
    clock = Clock()
    zai = respx.post(ZAI).mock(side_effect=[httpx.Response(404), chat(VERDICT)])
    ai = service_ai(clock)
    assert await ai.judge_page(PAGE, TASK) is not None
    assert models_asked(zai) == ["glm-a", "glm-b"]
    assert ai.providers[0].rest_until > clock.t and ai.providers[1].rest_until == 0
    await ai.client.aclose()


def test_empty_settings_mean_the_defaults(clean_env):
    """Docker passes unset settings as empty values: they must not switch a service off."""
    m = clean_env
    m.setenv("AGENT_AI_ORDER", "")
    m.setenv("AGENT_AI_ZHIPU_KEY", "k")
    for part in ("MODEL", "URL", "RPM"):
        m.setenv(f"AGENT_AI_ZHIPU_{part}", "")
    ps = AgentConfig().ai_providers()
    assert [p["name"] for p in ps] == ["zhipu:glm-4.7-flash", "zhipu:glm-4.5-flash"]
    assert ps[0]["url"] == "https://api.z.ai/api/paas/v4" and ps[0]["rpm"] == 10
