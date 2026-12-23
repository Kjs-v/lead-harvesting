// "Start from a fair": a search task for the kind of buyers who visit a fair, in the countries around it.
// Fairs never publish their visitors (that is personal data). This finds the same KIND of companies (importers,
// distributors, wholesalers, supermarket chains) in the fair's main markets, from public company information.
// The country lists are OUR choice of each fair's home region, not the fair's visitor figures: edit them freely.
import type { Task } from "./types";

export type FairMarket = { id: string; label: string; when: string; countries: string[]; languages: string[] };

export const FAIR_MARKETS: FairMarket[] = [
  { id: "gulfood", label: "Gulfood, Dubai", when: "15–19 Mar 2027", countries: ["AE", "SA", "OM", "KW", "QA", "BH", "JO", "IQ", "EG", "LB"], languages: ["en", "ar"] },
  { id: "saudi", label: "Saudi Food Show / Saudi Food Expo", when: "Jun & Sep 2027", countries: ["SA", "AE", "KW", "BH", "QA", "OM", "JO"], languages: ["en", "ar"] },
  { id: "fha", label: "Food & Hospitality Asia, Singapore", when: "2027", countries: ["SG", "MY", "ID", "TH", "VN", "PH"], languages: ["en"] },
  { id: "foodex", label: "FOODEX Japan, Tokyo", when: "9–12 Mar 2027", countries: ["JP", "KR", "TW", "HK"], languages: ["en"] },
  { id: "anuga", label: "Anuga / ISM, Cologne", when: "ISM Feb 2027, Anuga Oct 2027", countries: ["DE", "NL", "BE", "AT", "PL", "CZ", "DK"], languages: ["en", "de"] },
  { id: "sial", label: "SIAL Paris", when: "Oct 2028", countries: ["FR", "BE", "ES", "IT", "GB", "IE"], languages: ["en", "fr"] },
  { id: "tuttofood", label: "TUTTOFOOD, Milan", when: "8–11 May 2028", countries: ["IT", "CH", "AT", "SI", "GR"], languages: ["en", "it"] },
  { id: "worldfood", label: "WorldFood Istanbul", when: "15–18 Dec 2027", countries: ["TR", "AZ", "GE", "KZ", "UZ", "IQ"], languages: ["en", "tr"] },
  { id: "fancyfood", label: "Summer Fancy Food, New York", when: "25–27 Jul 2027", countries: ["US", "CA"], languages: ["en"] },
  { id: "finefood", label: "Fine Food Australia, Sydney", when: "6–9 Sep 2027", countries: ["AU", "NZ"], languages: ["en"] },
  { id: "seoulcafe", label: "Seoul Cafe Show (coffee)", when: "2027", countries: ["KR"], languages: ["en"] },
];

/** The task fields a fair fills in; products, units and everything else stay as the user set them. */
export function fromFair(m: FairMarket): Partial<Task> {
  return {
    name: `Buyers around ${m.label.split(",")[0]}`,
    countries: m.countries,
    languages: m.languages,
    buyer_types: ["importer", "distributor", "wholesaler", "retail_chain"],
    sources: ["web_search", "wikidata", "osm"],
    keep_rule: "contact_only",
  };
}
