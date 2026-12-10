"""Sites the agent never opens, and sites that are never treated as a lead's own website."""
import re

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
    # News and magazines
    "bbc.co.uk", "bbc.com", "cnn.com", "nytimes.com", "theguardian.com", "washingtonpost.com", "wsj.com", "ft.com",
    "economist.com", "businessinsider.com", "cnbc.com", "foxnews.com", "usatoday.com", "apnews.com", "aljazeera.com",
    "abc.net.au", "smh.com.au", "theage.com.au", "news.com.au", "afr.com", "theaustralian.com.au", "punchng.com",
    "vanguardngr.com", "guardian.ng", "premiumtimesng.com", "businessday.ng", "nairametrics.com", "thisdaylive.com",
    "dailytrust.com", "khaleejtimes.com", "gulfnews.com", "thenationalnews.com", "arabnews.com", "timesofindia.com",
    "indiatimes.com", "economictimes.com", "thehindu.com", "hindustantimes.com", "livemint.com", "foodnavigator.com",
    "fooddive.com", "just-food.com", "dailycoffeenews.com", "worldcoffeeportal.com", "perfectdailygrind.com",
    # Jobs
    "seek.com.au", "jobberman.com", "monster.com", "naukri.com", "ziprecruiter.com", "simplyhired.com", "careerbuilder.com",
    "jooble.org", "adzuna.com", "bayt.com", "reed.co.uk", "totaljobs.com", "stepstone.de", "myjobmag.com", "salary.com",
    # Reviews, maps, company registers and directories (never the buyer's own site)
    "trustpilot.com", "yellowpages.com.au", "truelocal.com.au", "hotfrog.com", "hotfrog.com.au", "cylex.com.au",
    "dnb.com", "zoominfo.com", "opencorporates.com", "bizapedia.com", "manta.com", "mapquest.com", "foursquare.com",
    "businesslist.com.ng", "vconnect.com", "finelib.com", "nigeriagalleria.com", "yelp.com.au", "yelp.co.uk",
    "yell.com", "chamberofcommerce.com", "buzzfile.com", "volza.com", "importgenius.com", "panjiva.com",
    "importyeti.com", "seair.co.in", "zauba.com", "infobelpro.com", "companieslist.co.uk", "endole.co.uk",
    "find-and-update.company-information.service.gov.uk", "abr.business.gov.au", "rocketreach.co", "apollo.io",
    "signalhire.com", "lusha.com", "owler.com", "cbinsights.com", "pitchbook.com", "tracxn.com",
    # Dictionaries, reference, recipes, health
    "merriam-webster.com", "dictionary.com", "cambridge.org", "collinsdictionary.com", "britannica.com",
    "wiktionary.org", "investopedia.com", "allrecipes.com", "healthline.com", "webmd.com", "medicalnewstoday.com",
    "verywellfit.com", "nih.gov", "sciencedirect.com", "springer.com", "mdpi.com", "nature.com", "wikihow.com",
    # Marketplaces and shopping portals
    "etsy.com", "jumia.com.ng", "konga.com", "flipkart.com", "ebay.com.au", "ebay.co.uk", "walmart.com", "target.com",
    "noon.com", "temu.com", "shein.com", "tradewheel.com", "ec21.com", "exportbureau.com", "dhgate.com",
}


# Brands whose sites are never a buyer, under any country ending (google.co.in, edu.google.co.in, amazon.com.au...).
PORTAL_BRANDS = {"google", "googleusercontent", "bing", "yahoo", "msn", "microsoft", "duckduckgo", "yandex",
                 "baidu", "naver", "wikipedia", "wikimedia", "amazon", "ebay", "facebook", "linkedin", "youtube",
                 "alibaba", "aliexpress", "indiamart", "pinterest", "instagram", "tiktok", "apple", "bbc", "yelp"}
# Education and government endings: .edu, .gov, .edu.au, .gov.ng, .ac.uk, .gob.mx, .gouv.fr, .go.jp ...
PUBLIC_SECTOR = {"edu", "gov", "mil", "ac", "gob", "gouv", "govt", "go", "nic", "int", "sch", "school"}
PUBLIC_TOP = {"edu", "gov", "mil", "int"}
# Words in a web address that mean a university, not a company ("universit" covers university, université,
# universität, universidad...; "universal" does not contain it). Words like "school", "college" or "academy" are NOT
# used: companies use them too (coffeeacademy.com.au, oldschoolgrocer.com). Schools are caught by their endings.
PUBLIC_WORDS = ("universit", "polytechnic")


def host_matches(host: str | None, domains: set[str] | list[str]) -> bool:
    if not host:
        return False
    h = host.lower().rstrip(".")
    return any(h == d or h.endswith("." + d) for d in domains)


def is_junk_host(host: str | None) -> bool:
    """True for sites that are never a buyer's own website: the lists above, search and portal brands under any
    country ending, schools, universities and government."""
    if not host:
        return False
    h = host.lower().rstrip(".").removeprefix("www.")
    if host_matches(h, NOT_A_COMPANY):
        return True
    labels = h.split(".")
    if any(lab in PORTAL_BRANDS for lab in labels):
        return True
    # .edu/.gov anywhere; .edu.au, .gov.ng, .ac.uk, .go.jp... only under a 2-letter country ending
    if labels[-1] in PUBLIC_TOP or (len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in PUBLIC_SECTOR):
        return True
    return any(w in h for w in PUBLIC_WORDS)


_JUNK_TITLE = re.compile(r"(?i)\b(definition|meaning|recipe|recipes|how to|what is|calories|nutrition facts|salary|salaries|"
                         r"vacanc(?:y|ies)|jobs? in|job openings|careers? at|wikipedia|dictionary|thesaurus|review of|"
                         r"best \d+|top \d+)\b")


def is_junk_result(title: str | None) -> bool:
    """A search result whose title shows it is an article, recipe, job advert or dictionary entry."""
    return bool(title and _JUNK_TITLE.search(title))
