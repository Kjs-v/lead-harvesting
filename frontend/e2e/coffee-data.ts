// Test data from E2E_TEST_PLAN.md section 1: instant coffee (agglomerated and spray-dried) in different countries.
// Websites are made up (.example) and are never contacted. Phone numbers are fictional but valid for their country.

export const AIC = "Agglomerated Instant Coffee";
export const SDC = "Spray-Dried Instant Coffee";

/** Search tasks C1–C6, as a salesperson would type them on the Search tasks page. */
export const TASKS = [
  { id: "C1", name: "E2E C1 Agglomerated Coffee – UAE & Saudi", products: AIC, countries: "AE, SA", cities: "Dubai, UAE\nRiyadh, Saudi Arabia", languages: "en, ar" },
  { id: "C2", name: "E2E C2 Agglomerated Coffee – UK & Germany", products: AIC, countries: "GB, DE", cities: "London, UK", languages: "en, de" },
  { id: "C3", name: "E2E C3 Agglomerated Coffee – Nigeria & Egypt", products: AIC, countries: "NG, EG", cities: "Lagos, Nigeria", languages: "en, ar" },
  { id: "C4", name: "E2E C4 Spray-Dried Coffee – Australia", products: SDC, countries: "AU", cities: "Sydney, Australia", languages: "en" },
  { id: "C5", name: "E2E C5 Spray-Dried Coffee – Morocco & Turkey", products: SDC, countries: "MA, TR", cities: "Casablanca, Morocco", languages: "fr, ar, tr" },
  { id: "C6", name: "E2E C6 Spray-Dried Coffee – Mexico & Chile", products: SDC, countries: "MX, CL", cities: "Mexico City, Mexico", languages: "es" },
] as const;

type Contact = { email?: string; email_badge?: string; phone?: string; phone_type?: string; phone_badge?: string; whatsapp?: boolean };
export type SeedLead = {
  external_key: string; source: string; kind: "prospect" | "active_demand"; name: string; website?: string;
  country: string; city?: string; buyer_type?: string; products: string[]; units: string[]; requirement?: string;
  evidence_url?: string; contacts: Contact[];
};

const lead = (l: Omit<SeedLead, "source" | "units"> & Partial<Pick<SeedLead, "source" | "units">>): SeedLead =>
  ({ source: "web_search", units: ["unit1"], ...l });

/** Fake leads t:ae1 … t:mx1. Phones are given in local format: the website must store them as +country. */
export const LEADS: SeedLead[] = [
  lead({ external_key: "t:ae1", kind: "prospect", name: "Gulf Soluble Coffee Trading LLC", website: "https://gulfsoluble.example",
    country: "AE", city: "Dubai", buyer_type: "importer", products: [AIC], evidence_url: "https://gulfsoluble.example/about",
    contacts: [{ email: "buying@gulfsoluble.example", email_badge: "likely" }, { phone: "04 391 2345", phone_badge: "likely" }] }),
  lead({ external_key: "t:sa1", kind: "prospect", name: "Riyadh Coffee Distribution Co.", website: "https://riyadhcoffee.example",
    country: "SA", city: "Riyadh", buyer_type: "distributor", products: [AIC],
    contacts: [{ email: "info@riyadhcoffee.example", email_badge: "likely" }, { phone: "011 465 7788", phone_badge: "unconfirmed" }] }),
  lead({ external_key: "t:gb1", kind: "prospect", name: "Thames Beverage Imports Ltd", website: "https://thamesbev.example",
    country: "GB", city: "London", buyer_type: "wholesaler", products: [SDC],
    contacts: [{ email: "purchasing@thamesbev.example", email_badge: "likely" }, { phone: "020 7946 0321", phone_badge: "likely" }] }),
  lead({ external_key: "t:de1", kind: "prospect", name: "Hamburg Kaffee Import GmbH", website: "https://hamburgkaffee.example",
    country: "DE", city: "Hamburg", buyer_type: "wholesaler", products: [AIC],
    contacts: [{ email: "einkauf@hamburgkaffee.example", email_badge: "likely" }, { phone: "040 3009 1234", phone_badge: "unconfirmed" }] }),
  lead({ external_key: "t:ng1", kind: "active_demand", name: "Lagos Instant Coffee Buyers", website: "https://lagoscoffeebuyers.example",
    country: "NG", city: "Lagos", buyer_type: "importer", products: [AIC],
    requirement: "We are looking for a supplier of agglomerated instant coffee, 2 containers monthly",
    contacts: [{ email: "buy@lagoscoffeebuyers.example", email_badge: "likely" },
               { phone: "0803 555 0199", phone_type: "mobile", phone_badge: "likely", whatsapp: true }] }),
  lead({ external_key: "t:eg1", kind: "prospect", name: "Cairo Food Stuff Co.", website: "https://cairofoodstuff.example",
    country: "EG", city: "Cairo", buyer_type: "wholesaler", products: [AIC], contacts: [] }),
  lead({ external_key: "t:ma1", kind: "prospect", name: "Casablanca Distribution Café", website: "https://casadistcafe.example",
    country: "MA", city: "Casablanca", buyer_type: "distributor", products: [SDC],
    contacts: [{ email: "achats@casadistcafe.example", email_badge: "likely" }, { phone: "0522 48 75 10", phone_badge: "unconfirmed" }] }),
  lead({ external_key: "t:tr1", kind: "prospect", name: "İstanbul Hazır Kahve İthalat", website: "https://istanbulkahve.example",
    country: "TR", city: "Istanbul", buyer_type: "importer", products: [SDC],
    contacts: [{ email: "satinalma@istanbulkahve.example", email_badge: "likely" }, { phone: "0212 555 66 77", phone_badge: "unconfirmed" }] }),
  lead({ external_key: "t:mx1", kind: "prospect", name: "Distribuidora Café México SA", website: "https://cafemexico.example",
    country: "MX", city: "Mexico City", buyer_type: "distributor", products: [SDC],
    contacts: [{ email: "compras@cafemexico.example", email_badge: "likely" }, { phone: "55 5281 4400", phone_badge: "unconfirmed" }] }),
];

/** Expected phone numbers after the website stores them in +country format (P1-12). */
export const PHONES: Record<string, string> = {
  "Gulf Soluble Coffee Trading LLC": "+97143912345",
  "Riyadh Coffee Distribution Co.": "+966114657788",
  "Thames Beverage Imports Ltd": "+442079460321",
  "Hamburg Kaffee Import GmbH": "+494030091234",
  "Lagos Instant Coffee Buyers": "+2348035550199",
  "Casablanca Distribution Café": "+212522487510",
  "İstanbul Hazır Kahve İthalat": "+902125556677",
  "Distribuidora Café México SA": "+525552814400",
};

/** Same website as t:ae1, found by a second source: must merge, not make a second lead (P1-15). */
export const DUPLICATE: SeedLead = lead({
  external_key: "t:dup", source: "osm", kind: "prospect", name: "Gulf Soluble Coffee Trading", website: "http://www.gulfsoluble.example/",
  country: "AE", city: "Dubai", buyer_type: "importer", products: [AIC], evidence_url: "https://www.openstreetmap.org/node/1",
  contacts: [],
});

/** A competitor that makes instant coffee; once on the Block list it must never come in (P1-16). */
export const COMPETITOR: SeedLead = lead({
  external_key: "t:au2", kind: "prospect", name: "Melbourne Coffee Roasters", website: "https://melbournecoffee.example",
  country: "AU", city: "Melbourne", buyer_type: "manufacturer", products: [SDC],
  contacts: [{ email: "sales@melbournecoffee.example", email_badge: "likely" }],
});
