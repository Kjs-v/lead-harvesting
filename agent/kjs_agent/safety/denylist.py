"""Sites the agent never opens, and sites that are never treated as a lead's own website."""

# Login walls or terms that forbid automated access. Links to these are stored, never fetched.
NEVER_FETCH = {
    "linkedin.com", "facebook.com", "fb.com", "instagram.com", "x.com", "twitter.com", "tiktok.com", "threads.net",
    "alibaba.com", "aliexpress.com", "1688.com", "indiamart.com", "made-in-china.com", "globalsources.com",
    "whatsapp.com", "wa.me", "t.me", "telegram.org", "pinterest.com", "snapchat.com", "google.com", "bing.com",
}

# Real sites, but never a buyer's own website (marketplaces, media, directories, reference sites).
NOT_A_COMPANY = NEVER_FETCH | {
    "wikipedia.org", "wikimedia.org", "wikidata.org", "youtube.com", "youtu.be", "amazon.com", "amazon.in", "ebay.com",
    "reddit.com", "quora.com", "medium.com", "blogspot.com", "wordpress.com", "yelp.com", "tripadvisor.com",
    "tradeindia.com", "exportersindia.com", "go4worldbusiness.com", "tradekey.com", "europages.com", "kompass.com",
    "yellowpages.com", "justdial.com", "glassdoor.com", "indeed.com", "crunchbase.com", "bloomberg.com", "reuters.com",
    "forbes.com", "statista.com", "researchgate.net", "scribd.com", "slideshare.net", "issuu.com", "github.com",
    "openstreetmap.org", "duckduckgo.com", "yahoo.com", "apple.com", "microsoft.com", "play.google.com",
}


def host_matches(host: str | None, domains: set[str] | list[str]) -> bool:
    if not host:
        return False
    h = host.lower().rstrip(".")
    return any(h == d or h.endswith("." + d) for d in domains)
