"""Rule-based sorting (multi-language keywords). The optional AI step refines this; rules always run."""
import re
from dataclasses import dataclass, field
from functools import lru_cache

# product -> (unit, keywords in several languages)
PRODUCTS: dict[str, tuple[str | None, list[str]]] = {
    "wafers": ("unit2", ["wafer", "gaufrette", "oblea", "barquillo", "waffel", "gofret", "ويفر"]),
    "biscuits": ("unit2", ["biscuit", "cookie", "cracker", "galleta", "biscoito", "bolacha", "keks", "kekse", "bisküvi", "بسكويت"]),
    "chocolate": ("unit2", ["chocolate", "chocolat", "schokolade", "çikolata", "cocoa", "cacao", "شوكولات", "شوكولاتة"]),
    "confectionery": ("unit2", ["confectionery", "confiserie", "sweets", "candy", "candies", "bonbon", "dulces", "golosinas",
                                "şekerleme", "süßwaren", "حلويات"]),
    "marshmallow": ("unit2", ["marshmallow", "guimauve", "malvavisco"]),
    "cakes": ("unit2", ["cake", "cupcake", "gâteau", "gateau", "pastel", "kek", "كيك"]),
    "snacks": ("unit2", ["snack", "snacks", "aperitivo"]),
    "coffee": ("unit1", ["coffee", "café", "kaffee", "kahve", "قهوة", "3 in 1", "3-in-1", "instant coffee"]),
    "instant coffee": ("unit1", [
        "instant coffee", "soluble coffee", "café soluble", "café instantané", "café instantáneo", "café solúvel",
        "löslicher kaffee", "löslichen kaffee", "instantkaffee", "hazır kahve", "çözünebilir kahve", "çözünür kahve",
        "قهوة سريعة الذوبان", "قهوة فورية", "قهوة سريعة التحضير"]),
    "agglomerated instant coffee": ("unit1", [
        "agglomerated coffee", "agglomerated instant coffee", "granulated instant coffee", "granulated coffee",
        "café aggloméré", "café soluble aggloméré", "café aglomerado", "café soluble aglomerado", "agglomerierter kaffee",
        "aglomere kahve"]),
    "spray-dried instant coffee": ("unit1", [
        "spray dried coffee", "spray dried instant coffee", "spray dried soluble coffee", "café atomisé",
        "séché par atomisation", "secado por aspersión", "secado por atomización", "sprühgetrockneter kaffee",
        "sprühgetrocknet", "sprey kurutulmuş"]),
    "beverages": ("unit1", ["beverage", "drink", "boisson", "bebida", "getränk", "içecek", "مشروبات", "powdered drink"]),
    "malt drinks": ("unit1", ["malt drink", "malted", "malt beverage", "milo", "ovaltine", "horlicks"]),
    "stick packs": ("unit1", ["stick pack", "sachet"]),
    "fmcg": (None, ["fmcg", "food products", "foodstuff", "foodstuffs", "produits alimentaires", "alimentos", "gıda",
                    "مواد غذائية", "grocery", "groceries", "consumer goods"]),
}

BUYERS: dict[str, list[str]] = {
    "importer": ["importer", "importers", "importing", "import", "imports", "importateur", "importation", "importador",
                 "importadora", "importeur", "ithalat", "ithalatçı", "مستورد", "استيراد"],
    "distributor": ["distributor", "distributors", "distribution", "distributeur", "distribuidor", "distribuidora",
                    "vertrieb", "distribütör", "موزع", "توزيع"],
    "wholesaler": ["wholesale", "wholesaler", "wholesalers", "grossiste", "mayorista", "atacadista", "atacado",
                   "großhandel", "toptan", "جملة"],
    "retail_chain": ["supermarket", "supermarkets", "hypermarket", "supermarché", "supermercado", "süpermarket",
                     "سوبرماركت", "retail chain", "grocery chain"],
    "horeca": ["horeca", "catering", "hotel supplies", "foodservice", "food service"],
    "manufacturer": ["manufacturer", "manufacturing", "factory", "fabricant", "fabricante", "hersteller", "üretici",
                     "مصنع", "production plant"],
}
# A specific product also accepts pages that only use the general words for it (e.g. "instant coffee"),
# because most buyer websites don't name the production method.
FALLBACK: dict[str, str] = {"agglomerated instant coffee": "instant coffee", "spray-dried instant coffee": "instant coffee"}

# Specific phrases only: generic words like "purchase" appear on almost every shop page.
DEMAND_PHRASES = ["looking for supplier", "looking for suppliers", "we are looking for", "seeking supplier", "need supplier",
                  "rfq", "request for quotation", "buy request", "buying request", "want to buy", "wish to buy",
                  "recherche fournisseur", "buscamos proveedor", "necesitamos proveedor"]


@lru_cache(maxsize=512)
def _rx(words: tuple[str, ...]) -> re.Pattern:
    parts = []
    for w in words:
        # A space and a hyphen are the same: "spray-dried" also matches "spray dried".
        esc = re.sub(r"(?:\\ |\\-|-)+", lambda _: r"[\s-]+", re.escape(w))
        # Latin words need word boundaries ("import" must not match "important"); allow simple plurals.
        parts.append(rf"(?<!\w){esc}(?:s|es)?(?!\w)" if re.match(r"[a-zà-ÿçğış]", w, re.I) else esc)
    return re.compile("|".join(parts), re.I)


def count(text: str, words: list[str]) -> int:
    return len(_rx(tuple(words)).findall(text)) if words else 0


def _norm(s: str) -> str:
    return re.sub(r"[\s-]+", " ", s.lower()).strip()


def _known_product(pl: str) -> str | None:
    """The known product for a typed name: exact name or keyword first, else the longest known name or keyword
    inside it ("instant coffee powder" -> "instant coffee")."""
    for k, (_, kws) in PRODUCTS.items():
        nk = _norm(k)
        if pl == nk or pl.rstrip("s") == nk.rstrip("s") or pl in {_norm(w) for w in kws}:
            return k
    best, best_rank = None, (0, False)
    for k, (_, kws) in PRODUCTS.items():
        for w in (k, *kws):
            nw = _norm(w)
            rank = (len(nw), w == k)  # longest match wins; on a tie, a product's own name beats another's keyword
            if rank > best_rank and re.search(rf"(?<!\w){re.escape(nw)}(?!\w)", pl):
                best, best_rank = k, rank
    return best


def product_keys_for(task_products: list[str]) -> dict[str, list[str]]:
    """Map the task's free-text products to keyword lists: known vocabulary (plus its general fallback words),
    else the typed words themselves."""
    out: dict[str, list[str]] = {}
    for p in task_products:
        pl = _norm(p)
        hit = _known_product(pl)
        if not hit:
            out[pl] = [pl]
            continue
        kws = PRODUCTS[hit][1] + [hit] + ([pl] if pl != _norm(hit) else [])
        if hit in FALLBACK:
            kws += PRODUCTS[FALLBACK[hit]][1]
        out[hit] = out.get(hit, []) + kws
    return out


@dataclass
class Classification:
    buyer_type: str | None = None
    products: list[str] = field(default_factory=list)
    units: list[str] = field(default_factory=list)
    matches: bool = False
    demand: bool = False
    reasons: list[str] = field(default_factory=list)


def classify(text: str, task: dict) -> Classification:
    c = Classification()
    low = text[:200_000]
    if any(count(low, [w]) for w in task.get("exclude_keywords") or []):
        c.reasons.append("excluded keyword")
        return c
    all_products = {k: v[1] + [k] for k, v in PRODUCTS.items()}
    for key, kws in all_products.items():
        if count(low, kws):
            c.products.append(key)
            unit = PRODUCTS[key][0]
            if unit and unit not in c.units:
                c.units.append(unit)
    wanted = product_keys_for(task.get("products") or [])
    hits = [k for k, kws in wanted.items() if count(low, kws)]
    for k in hits:
        # Name the specific product only if the page does; a page that just says "instant coffee" is labelled that.
        if k in FALLBACK and not count(low, PRODUCTS[k][1] + [k]):
            k = FALLBACK[k]
        if k not in c.products:
            c.products.append(k)
    kw_hit = any(count(low, [w]) for w in task.get("keywords") or [])
    c.matches = bool(hits or kw_hit) if (wanted or task.get("keywords")) else True

    best, best_n = None, 0
    for bt, kws in BUYERS.items():
        n = count(low, kws)
        if n > best_n:
            best, best_n = bt, n
    c.buyer_type = best
    c.demand = count(low, DEMAND_PHRASES) > 0
    return c
