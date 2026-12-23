"""Version 0.3: official lists and PDFs split into the right companies; the list owner's contacts left out;
the optional AI only says where entries are, and its answer is checked."""
import json

import httpx
import respx

from kjs_agent.config import AgentConfig
from kjs_agent.connectors.directory import DirectoryConnector, blocks_from_text, split_by_rules, split_with_ai
from kjs_agent.pipeline.ai import AI

SRC = "https://uae.embassy.example/importers.pdf"

# What pypdf often gives: no blank lines between companies, and the embassy's header repeated on each page.
PDF_TEXT = """Embassy of India, Abu Dhabi - Trade Section
List of Food Importers in the UAE
Tel: +971 2 444 7300 trade@uae.embassy.example
Al Noor Foodstuff Trading LLC
P.O. Box 1234, Dubai
Tel: +971 4 321 7788 Email: info@alnoorfoods.ae
www.alnoorfoods.ae
Gulf Bites General Trading LLC
Contact: Mr. Rahul Mehta
Phone: +971 50 123 9876
rahul@gulfbites.ae
Embassy of India, Abu Dhabi - Trade Section
Tel: +971 2 444 7300
Emirates Snacks FZE
Jebel Ali Free Zone
sales@emiratessnacks.ae
Embassy of India, Abu Dhabi - Trade Section
Tel: +971 2 444 7300
Page 2"""


def test_pdf_without_blank_lines_is_split_per_company():
    fs = {f.name: f for f in blocks_from_text(PDF_TEXT, SRC, "AE")}
    assert set(fs) == {"Al Noor Foodstuff Trading LLC", "Gulf Bites General Trading LLC", "Emirates Snacks FZE"}
    assert fs["Al Noor Foodstuff Trading LLC"].emails == ["info@alnoorfoods.ae"]
    assert fs["Al Noor Foodstuff Trading LLC"].phones == ["+97143217788"]
    assert fs["Al Noor Foodstuff Trading LLC"].website == "http://www.alnoorfoods.ae"
    assert fs["Gulf Bites General Trading LLC"].emails == ["rahul@gulfbites.ae"]
    assert fs["Gulf Bites General Trading LLC"].phones == ["+971501239876"]
    assert fs["Emirates Snacks FZE"].emails == ["sales@emiratessnacks.ae"]


def test_list_owner_contacts_are_left_out():
    fs = blocks_from_text(PDF_TEXT, SRC, "AE")
    every_email = {e for f in fs for e in f.emails}
    every_phone = {p for f in fs for p in f.phones}
    assert "trade@uae.embassy.example" not in every_email   # the embassy's own domain
    assert "+97124447300" not in every_phone                 # printed on every page
    assert not any("Embassy" in f.name or "Page" in f.name for f in fs)


def test_blank_line_lists_still_work_and_one_company_block_is_not_cut():
    text = """1. Bello Foods Ltd
Importers of confectionery
Tel: +234 803 129 4537  Email: info@bellofoods.ng

2. Accra Sweets
Phone +233 24 129 4537"""
    assert [f.name for f in blocks_from_text(text, SRC, None)] == ["Bello Foods Ltd", "Accra Sweets"]
    # "Trading" in an address line of a one-company block does not cut it in two
    lines = ["Kano Traders", "Near Trading Post Road", "+234 803 129 4537"]
    assert split_by_rules(lines) == [(0, 2)]


class FakeListAI:
    available = True

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = 0

    async def split_list(self, lines):
        self.calls += 1
        return self.answers.pop(0) if self.answers else None


async def test_ai_ranges_used_and_gaps_read_by_rules():
    lines = PDF_TEXT.splitlines()
    # The AI finds the first two companies but misses Emirates Snacks (lines 13-15).
    ai = FakeListAI([[(3, 6, "Al Noor Foodstuff Trading LLC"), (7, 10, "Gulf Bites General Trading LLC")]])
    ranges, used = await split_with_ai(lines, ai, max_chunks=5)
    assert used == 1
    from kjs_agent.connectors.directory import entries_to_findings
    names = {f.name for f in entries_to_findings(lines, ranges, SRC, "AE")}
    assert names == {"Al Noor Foodstuff Trading LLC", "Gulf Bites General Trading LLC", "Emirates Snacks FZE"}


async def test_ai_off_or_failing_falls_back_to_rules():
    lines = PDF_TEXT.splitlines()
    ranges, used = await split_with_ai(lines, FakeListAI([None]), max_chunks=5)
    assert used == 0 and all(name is None for *_, name in ranges)
    ai = FakeListAI([[(3, 6, "X Co")]])
    ranges, used = await split_with_ai(lines, ai, max_chunks=0)  # AI budget used up: rules only, AI not asked
    assert used == 0 and ai.calls == 0


def _ollama(entries):
    return httpx.Response(200, json={"message": {"content": json.dumps({"entries": entries})}})


@respx.mock
async def test_ai_answer_is_checked():
    lines = ["Al Noor Trading LLC", "info@alnoor.ae", "Gulf Bites LLC", "+971 50 123 9876", "Emirates Snacks FZE",
             "sales@es.ae"]
    respx.post("http://ollama:11434/api/chat").mock(return_value=_ollama([
        {"name": "Al Noor Trading LLC", "first_line": 0, "last_line": 1},
        {"name": "Gulf Bites", "first_line": 1, "last_line": 3},           # overlaps the entry before: dropped
        {"name": "Invented Foods Co", "first_line": 4, "last_line": 5},    # name not printed there: dropped
        {"name": "Ghost LLC", "first_line": 9, "last_line": 12},           # lines out of range: dropped
    ]))
    ai = AI("http://ollama:11434", "qwen2.5:3b")
    assert await ai.split_list(lines) == [(0, 1, "Al Noor Trading LLC")]
    respx.post("http://ollama:11434/api/chat").mock(return_value=httpx.Response(200, json={"message": {"content": "not json"}}))
    assert await ai.split_list(lines) is None
    await ai.client.aclose()


async def test_connector_uses_ai_and_says_so():
    class Page:
        is_pdf, text, url = False, "<pre>" + PDF_TEXT + "</pre>", SRC

    class Fetch:
        async def get(self, url, pdf=False):
            return Page()

    class Ctx:
        cfg = AgentConfig()
        fetcher = Fetch()
        ai = FakeListAI([[(3, 6, "Al Noor Foodstuff Trading LLC")]])

        def log(self, m):
            pass

    conn = DirectoryConnector()
    fs = await conn.find({"directory_urls": [SRC], "countries": ["AE"]}, Ctx())
    assert "Al Noor Foodstuff Trading LLC" in {f.name for f in fs}
    assert conn.notes and conn.notes[0].startswith("AI split 1 part(s)")


# ---- Review fixes ----

def _names(text, region="AE"):
    return [(f.name, f.emails) for f in blocks_from_text(text, "https://x.gov/list.pdf", region)]


def test_description_line_does_not_take_the_companys_contacts():
    text = "ABC Foodstuff LLC\nTel: +971 4 555 1234\nGeneral Trading of rice and spices\nEmail: abc@abcfood.ae"
    assert _names(text) == [("ABC Foodstuff LLC", ["abc@abcfood.ae"])]


def test_address_numbers_are_not_a_contact():
    text = "Sharma Foods Pvt Ltd\nPlot 12, Sector 18, Noida 201301\nOpp. Sharma Trading Co.\nEmail: a@sharmafoods.in"
    assert _names(text, "IN") == [("Sharma Foods Pvt Ltd", ["a@sharmafoods.in"])]


def test_first_company_after_owner_header_is_kept():
    text = ("Embassy of India, Dubai – Commercial Wing\nList of Importers\nAl Maya Trading LLC\nEmail: info@almaya.ae\n"
            "Gulf Foods LLC\nEmail: sales@gulffoods.ae")
    assert _names(text) == [("Al Maya Trading LLC", ["info@almaya.ae"]), ("Gulf Foods LLC", ["sales@gulffoods.ae"])]


def test_ai_name_only_ranges_keep_the_contact_lines_below():
    import asyncio

    from kjs_agent.connectors.directory import entries_to_findings, split_with_ai

    lines = ["Al Maya Trading LLC", "Tel: +971 4 555 2222", "Email: info@almaya.ae",
             "Gulf Foods LLC", "Email: sales@gulffoods.ae", "Tel: +971 4 555 3333"]

    class AI:
        async def split_list(self, part):
            return [(0, 0, "Al Maya Trading LLC"), (3, 3, "Gulf Foods LLC")]

    ranges, used = asyncio.run(split_with_ai(lines, AI(), 5))
    found = entries_to_findings(lines, ranges, "https://x.gov/list.pdf", "AE")
    assert used == 1 and [(f.name, f.emails) for f in found] == [
        ("Al Maya Trading LLC", ["info@almaya.ae"]), ("Gulf Foods LLC", ["sales@gulffoods.ae"])]
