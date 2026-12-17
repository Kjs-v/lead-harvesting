"""Version 0.3: departments of emails, named people with job titles, purchasing contacts first."""
import respx

from kjs_agent.config import AgentConfig
from kjs_agent.connectors.base import Finding
from kjs_agent.fetch import Fetcher
from kjs_agent.pipeline.contacts import best_first, department_of_email, department_of_title, find_people
from kjs_agent.pipeline.extract import parse_html, pick_subpages
from kjs_agent.pipeline.run import enrich
from tests.test_agent import Ctx, _allow


def test_department_of_email():
    assert department_of_email("purchase@acme.ae") == "purchasing"
    assert department_of_email("procurement.team@acme.ae") == "purchasing"
    assert department_of_email("einkauf@acme.de") == "purchasing"
    assert department_of_email("import2@acme.ng") == "purchasing"
    assert department_of_email("md@acme.ae") == "management"
    assert department_of_email("ceo@acme.ae") == "management"
    assert department_of_email("sales.export@acme.ae") == "sales"
    assert department_of_email("info@acme.ae") == "general"
    assert department_of_email("john.smith@acme.ae") is None  # a person, not a department
    assert department_of_email("mdavies@acme.ae") is None      # "md" only as a whole word


def test_department_of_title():
    assert department_of_title("Purchase Manager") == "purchasing"
    assert department_of_title("Head of Procurement") == "purchasing"
    assert department_of_title("Purchase Director") == "purchasing"  # purchasing beats director
    assert department_of_title("Einkaufsleiter") == "purchasing"
    assert department_of_title("Responsable Achats") == "purchasing"
    assert department_of_title("Jefe de Compras") == "purchasing"
    assert department_of_title("Export Director") == "sales"          # sales beats director
    assert department_of_title("Key Account Manager") == "sales"
    assert department_of_title("Managing Director") == "management"
    assert department_of_title("General Manager") == "management"
    assert department_of_title("Geschäftsführer") == "management"
    assert department_of_title("Genel Müdür") == "management"
    assert department_of_title("Warehouse") is None


TEAM = """Our Team
John Smith
Purchase Manager
john.smith@acme.ae
+971 4 321 7788
Fatima Al Hashimi – Managing Director
Contact: info@acme.ae
Einkaufsleiter: Hans Müller
Sales Director: Maria Lopez
m.lopez@acme.ae
Dubai Office
Key Account Manager
About Us
Welcome to Acme Foods Trading LLC"""


def test_find_people_on_a_team_page():
    people = {p.name: p for p in find_people(TEAM, "AE")}
    assert set(people) == {"John Smith", "Fatima Al Hashimi", "Hans Müller", "Maria Lopez"}
    john = people["John Smith"]
    assert (john.role, john.department, john.email, john.phone) == (
        "Purchase Manager", "purchasing", "john.smith@acme.ae", "+97143217788")
    fatima = people["Fatima Al Hashimi"]
    # The phone printed in John's card is not Fatima's, and info@ is the company's, not hers.
    assert (fatima.department, fatima.email, fatima.phone) == ("management", None, None)
    assert people["Hans Müller"].department == "purchasing"
    assert people["Maria Lopez"].email == "m.lopez@acme.ae"


def test_find_people_ignores_headings_and_company_names():
    text = "Sales Manager\nAcme Foods Trading\nContact Us\nManaging Director\nRead More\nKey Account Manager\nDubai Office"
    assert find_people(text) == []


def test_two_emails_near_a_person_link_only_their_own():
    text = "Ade Bello, Purchase Manager\nade.bello@bello.ng · orders@bello.ng"
    (p,) = find_people(text)
    assert p.email == "ade.bello@bello.ng"


def test_best_first_puts_purchasing_and_named_people_first():
    contacts = [{"email": "info@a.com", "department": "general"}, {"email": "md@a.com", "department": "management"},
                {"phone": "+1"}, {"email": "buy@a.com", "department": "purchasing"},
                {"name": "Ann Lee", "email": "ann@a.com", "department": "purchasing"},
                {"email": "info@guess.com", "email_badge": "guessed", "department": "general"}]
    assert [c.get("email") or c.get("phone") for c in best_first(contacts)] == [
        "ann@a.com", "buy@a.com", "md@a.com", "info@a.com", "+1", "info@guess.com"]


def test_leadership_and_impressum_pages_are_read():
    html = ('<a href="/blog">Blog</a><a href="/leadership">Leadership</a><a href="/impressum">Impressum</a>'
            '<a href="/einkauf">Einkauf</a><a href="/careers">Careers</a>')
    picked = pick_subpages(parse_html(html, "https://acme.de/"), 5)
    assert set(picked) == {"https://acme.de/leadership", "https://acme.de/impressum", "https://acme.de/einkauf"}


HOME = """<html><head><title>Acme Foods | Importers</title><meta property="og:site_name" content="Acme Foods">
</head><body><a href="/team">Our team</a><p>We import instant coffee and wafers into the UAE.</p>
<p>info@acmefoods.ae</p></body></html>"""
TEAM_PAGE = """<html><body><h1>Our team</h1>
<div><h3>Rahul Mehta</h3><p>Head of Procurement</p><p>rahul.mehta@acmefoods.ae</p><p>+971 50 123 9876</p></div>
<div><h3>Sara Khan</h3><p>Managing Director</p></div>
<p>Purchasing: purchase@acmefoods.ae</p></body></html>"""


@respx.mock
async def test_enrich_sends_departments_and_people():
    respx.get("https://acmefoods.ae/robots.txt").respond(404)
    respx.get("https://acmefoods.ae/").respond(200, html=HOME)
    respx.get("https://acmefoods.ae/team").respond(200, html=TEAM_PAGE)
    ctx = Ctx(Fetcher(AgentConfig(per_domain_delay=0), guard=_allow))
    task = {"id": 1, "products": ["coffee"], "countries": ["AE"]}
    f = Finding(source="web_search", external_id="acmefoods.ae", name="Acme", website="https://acmefoods.ae/")
    lead = await enrich(f, task, ctx)
    contacts = lead["contacts"]
    # Purchasing first: the named buyer, then the purchasing mailbox; info@ comes after management.
    assert contacts[0]["email"] == "rahul.mehta@acmefoods.ae"
    assert (contacts[0]["name"], contacts[0]["role"], contacts[0]["department"]) == (
        "Rahul Mehta", "Head of Procurement", "purchasing")
    by_email = {c["email"]: c for c in contacts if c.get("email")}
    assert by_email["purchase@acmefoods.ae"]["department"] == "purchasing"
    assert by_email["info@acmefoods.ae"]["department"] == "general"
    phone = next(c for c in contacts if c.get("phone"))
    assert phone["phone"] == "+971501239876" and phone["name"] == "Rahul Mehta"
    # The MD has no email or phone of her own, but her name and title are still sent.
    sara = next(c for c in contacts if c.get("name") == "Sara Khan")
    assert sara["department"] == "management" and "email" not in sara and "phone" not in sara
    order = [c.get("department") for c in contacts]
    assert order.index("management") < order.index("general")
    await ctx.fetcher.close()


# ---- Review fixes: headings, places and products are not people; emails match whole name parts ----

import pytest  # noqa: E402

from kjs_agent.pipeline.contacts import _matches_name  # noqa: E402


@pytest.mark.parametrize("text", [
    "Sales Office: New York\nTel: +1 212 555 0101",
    "Hong Kong - Export Department",
    "Dubai Branch\nSales & Marketing\n+971 4 555 1234",
    "Jebel Ali\nPurchase Department",
    "Premium Basmati Rice\nExport Quality\nIndian Spices\nSales Director",
    "Supply Chain Solutions\nGreen Logistics Partner",
    "Green Valley\nSales",
])
def test_headings_places_and_products_are_not_people(text):
    assert find_people(text, "AE") == []


@pytest.mark.parametrize("email,name,mine", [
    ("marketing@acme.com", "Mark Johnson", False),
    ("jordan.lee@acme.com", "Dan Smith", False),
    ("j.smith@acme.com", "John Smith", True),
    ("jsmith@acme.com", "John Smith", True),
    ("johnsmith@acme.com", "John Smith", True),
    ("hans.mueller@acme.de", "Hans Müller", True),
])
def test_email_matches_whole_name_parts_only(email, name, mine):
    assert _matches_name(email, name) is mine


def test_shared_mailbox_is_never_one_persons():
    mark = find_people("Mark Johnson - Purchase Manager\nmarketing@acme.com")[0]
    assert mark.email is None and mark.department == "purchasing"
    assert find_people("Ali Hassan – CEO\nquality@acme.com")[0].email is None
    assert find_people("Ali Hassan – CEO\na.hassan@acme.com")[0].email == "a.hassan@acme.com"
