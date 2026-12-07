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
# Specific phrases only: generic words like "purchase" appear on almost every shop page.
DEMAND_PHRASES = ["looking for supplier", "looking for suppliers", "we are looking for", "seeking supplier", "need supplier",
                  "rfq", "request for quotation", "buy request", "buying request", "want to buy", "wish to buy",
                  "recherche fournisseur", "buscamos proveedor", "necesitamos proveedor"]


@lru_cache(maxsize=512)
def _rx(words: tuple[str, ...]) -> re.Pattern:
    parts = []
    for w in words:
        esc = re.escape(w).replace(r"\ ", r"[\s-]+")
        # Latin words need word boundaries ("import" must not match "important"); allow simple plurals.
        parts.append(rf"(?<!\w){esc}(?:s|es)?(?!\w)" if re.match(r"[a-zà-ÿçğış]", w, re.I) else esc)
    return re.compile("|".join(parts), re.I)


def count(text: str, words: list[str]) -> int:
    return len(_rx(tuple(words)).findall(text)) if words else 0


def product_keys_for(task_products: list[str]) -> dict[str, list[str]]:
    """Map the task's free-text products to keyword lists (known vocabulary, else the word itself)."""
    out = {}
    for p in task_products:
        pl = p.lower().strip()
        hit = next((k for k, (_, kws) in PRODUCTS.items() if pl == k or pl.rstrip("s") == k.rstrip("s") or pl in kws), None)
        out[hit or pl] = PRODUCTS[hit][1] + [hit] if hit else [pl]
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
