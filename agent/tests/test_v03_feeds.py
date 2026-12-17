"""Version 0.3: news and buy-request feeds (RSS / Atom)."""
from kjs_agent.config import AgentConfig
from kjs_agent.connectors import CONNECTORS
from kjs_agent.connectors.feeds import FeedConnector, item_to_finding, parse_feed, real_link
from kjs_agent.pipeline.run import enrich
from tests.test_agent import Ctx

TASK = {"id": 3, "products": ["instant coffee"], "countries": ["AE"], "sources": ["news_feeds"],
        "feed_urls": ["https://www.google.com/alerts/feeds/1/2"]}

# Google Alerts sends Atom with wrapped links and <b> around matched words.
ATOM = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Google Alert - instant coffee supplier</title>
<entry><title type="html">Dubai importer &lt;b&gt;looking for suppliers&lt;/b&gt; of instant coffee</title>
<link href="https://www.google.com/url?rct=j&amp;sa=t&amp;url=https://buyleads.example/rfq/123&amp;ct=ga"/>
<content type="html">We need 2 containers of &lt;b&gt;instant coffee&lt;/b&gt; monthly. Contact buying@gulfcafe.ae or +971 50 123 9876</content>
</entry>
<entry><title>Instant coffee prices rise in 2026</title>
<link href="https://news.example/prices"/><content>Market news about instant coffee.</content></entry>
<entry><title>Looking for suppliers of steel pipes</title><link href="https://x.example/1"/></entry>
</feed>"""

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>Tenders</title>
<item><title>Tender: supply of instant coffee sachets to the Ministry of Health</title>
<link>https://tenders.example/notice/77</link><description>Closing date 30 Jan 2027.</description></item>
</channel></rss>"""


def test_parse_atom_and_rss():
    items = parse_feed(ATOM.encode())
    assert len(items) == 3
    assert items[0]["title"] == "Dubai importer looking for suppliers of instant coffee"  # HTML removed
    assert items[0]["link"] == "https://buyleads.example/rfq/123"  # Google's wrapper removed
    assert "buying@gulfcafe.ae" in items[0]["text"]
    (tender,) = parse_feed(RSS.encode())
    assert tender["link"] == "https://tenders.example/notice/77"
    assert parse_feed(b"<html><body>not a feed</body></html>") == []
    assert parse_feed(b"not xml at all <<<") == []


def test_real_link():
    assert real_link("https://www.google.com/url?url=https://a.example/x&ct=ga") == "https://a.example/x"
    assert real_link("https://www.google.com/url?url=javascript:alert(1)") == "https://www.google.com/url?url=javascript:alert(1)"
    assert real_link("https://a.example/") == "https://a.example/"


def test_only_buy_requests_and_tenders_for_wanted_products_are_kept():
    items = parse_feed(ATOM.encode())
    request = item_to_finding(items[0], TASK, "feed", "AE")
    assert request.kind == "active_demand" and request.source == "news_feeds"
    assert request.emails == ["buying@gulfcafe.ae"] and request.phones == ["+971501239876"]
    assert request.url == "https://buyleads.example/rfq/123" and request.website is None
    assert "2 containers" in request.requirement
    assert item_to_finding(items[1], TASK, "feed", "AE") is None   # news, nobody buying
    assert item_to_finding(items[2], TASK, "feed", "AE") is None   # buying, but not our product
    (tender,) = parse_feed(RSS.encode())
    assert item_to_finding(tender, TASK, "feed", "AE").kind == "tender"
    excluded = dict(TASK, exclude_keywords=["ministry"])
    assert item_to_finding(tender, excluded, "feed", "AE") is None


class Page:
    def __init__(self, body):
        self.body = body


class Fetch:
    def __init__(self, pages):
        self.pages = pages

    async def get(self, url, pdf=False):
        return self.pages.get(url)


async def test_connector_reports_what_it_did():
    assert isinstance(CONNECTORS["news_feeds"], FeedConnector)
    ctx = Ctx(Fetch({"https://a.example/feed": Page(ATOM.encode()), "https://b.example/page": Page(b"<html></html>")}))
    conn = FeedConnector()
    task = dict(TASK, feed_urls=["https://a.example/feed", "https://b.example/page", "https://c.example/down"])
    fs = await conn.find(task, ctx)
    assert [f.kind for f in fs] == ["active_demand"]
    notes = " | ".join(conn.notes)
    assert "Not an RSS / Atom feed: https://b.example/page" in notes
    assert "Feed not available" in notes and "c.example" in notes
    assert "3 feed items read, 1 buy requests or tenders" in notes


async def test_feed_lead_goes_through_enrich_as_active_demand():
    ctx = Ctx(None)
    ctx.cfg = AgentConfig(per_domain_delay=0)
    f = item_to_finding(parse_feed(ATOM.encode())[0], TASK, "feed", "AE")
    lead = await enrich(f, TASK, ctx)
    assert lead["kind"] == "active_demand" and lead["country"] == "AE"
    assert lead["evidence_url"] == "https://buyleads.example/rfq/123"
    assert {c.get("email") for c in lead["contacts"]} >= {"buying@gulfcafe.ae"}
