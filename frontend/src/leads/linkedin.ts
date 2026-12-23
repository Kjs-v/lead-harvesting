/**
 * "Find on LinkedIn": links that open a LinkedIn people search in the salesperson's own browser, signed in with
 * their own account. The agent never opens LinkedIn (its terms forbid automated access): these are only links.
 */

/** Legal endings that make a LinkedIn search miss ("Acme Foods Trading LLC" is listed as "Acme Foods"). */
const LEGAL_ENDINGS = /[\s,.]+(?:l\.?l\.?c|ltd|limited|inc|corp(?:oration)?|co|company|gmbh|ag|kg|sarl|sas|s\.?a|srl|s\.?r\.?l|spa|s\.?p\.?a|bv|b\.?v|nv|plc|pty|pvt|private|fze|fzco|fzc|fz-llc|est|establishment|wll|w\.l\.l|jsc|ooo|sdn\.? bhd|bhd|tbk|kft|ltda|aps|oy|ab|general trading|trading)\.?$/i;

export function searchName(company: string): string {
  let name = company.replace(/\s+/g, " ").replace(/[“”"]/g, "").trim();
  for (let i = 0; i < 4; i++) {
    const shorter = name.replace(LEGAL_ENDINGS, "").replace(/[\s,.&-]+$/, "").trim();
    if (shorter === name || shorter.length < 3) break; // keep at least a real name
    name = shorter;
  }
  return name;
}

export interface LinkedInRole {
  label: string;
  words: string;
}

/** The people sales asks for first: purchasing, then management, then key accounts. */
export const LINKEDIN_ROLES: LinkedInRole[] = [
  { label: "Purchasing", words: "purchase OR purchasing OR procurement OR buyer OR sourcing" },
  { label: "Import", words: "import OR category manager" },
  { label: "MD / GM", words: "managing director OR general manager OR CEO OR owner" },
  { label: "Key account", words: "key account manager" },
  { label: "Everyone", words: "" },
];

export function countryName(code: string | null): string {
  if (!code) return "";
  if (code.length !== 2) return code;
  try {
    return new Intl.DisplayNames(["en"], { type: "region" }).of(code.toUpperCase()) || code;
  } catch {
    return code;
  }
}

export function linkedInPeopleUrl(company: string, role: LinkedInRole): string {
  const keywords = [`"${searchName(company)}"`, role.words].filter(Boolean).join(" ");
  return `https://www.linkedin.com/search/results/people/?keywords=${encodeURIComponent(keywords)}&origin=GLOBAL_SEARCH_HEADER`;
}

export function linkedInCompanyUrl(company: string, country: string | null): string {
  const keywords = [searchName(company), countryName(country)].filter(Boolean).join(" ");
  return `https://www.linkedin.com/search/results/companies/?keywords=${encodeURIComponent(keywords)}`;
}
