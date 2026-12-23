export type Badge = "verified" | "likely" | "unconfirmed" | "guessed" | "dead";
export type Category = "active_demand" | "prospect" | "needs_contact";
export const STATUSES = ["new", "contacted", "sample", "negotiation", "won", "lost", "opted_out"] as const;
export type Status = (typeof STATUSES)[number];
export const BUYER_TYPES = ["importer", "distributor", "wholesaler", "retail_chain", "retailer", "brand", "manufacturer", "horeca", "other"] as const;
export const SOURCES = [
  { id: "osm", label: "OpenStreetMap (businesses by city)" },
  { id: "wikidata", label: "Wikidata (companies by country)" },
  { id: "web_search", label: "Web search (SearXNG)" },
  { id: "directory_pages", label: "Directory pages (embassy lists, fair exhibitors…)" },
  { id: "news_feeds", label: "News and buy-request feeds (tender portals, buy-lead sites…)" },
  { id: "trade_fairs", label: "Trade fair exhibitors (Anuga, ISM, SIAL Paris)" },
] as const;

/** Fairs the agent can read (agent connectors/fairs.py). */
export const FAIRS = [
  { id: "anuga", label: "Anuga, Cologne (all food; next: Oct 2027)" },
  { id: "ism", label: "ISM, Cologne (sweets, biscuits, snacks; next: 31 Jan – 3 Feb 2027)" },
  { id: "sial", label: "SIAL Paris (all food; 2026 exhibitors)" },
] as const;

export type Department = "purchasing" | "management" | "sales" | "general";

export interface Contact {
  id: number;
  name: string | null;
  role: string | null;
  department: Department | null;
  email: string | null;
  email_badge: Badge | null;
  phone_e164: string | null;
  phone_type: string | null;
  phone_badge: Badge | null;
  whatsapp: boolean;
  dead_reason: string | null;
}

export interface Evidence {
  id: number;
  task_id: number | null;
  source: string;
  kind: string;
  url: string | null;
  snippet: string | null;
  requirement: string | null;
  found_at: string;
}

export interface Activity {
  id: number;
  contact_id: number | null;
  user_id: string | null;
  type: string;
  body: string | null;
  created_at: string;
}

export interface Company {
  id: number;
  name: string;
  domain: string | null;
  website: string | null;
  country: string | null;
  city: string | null;
  address: string | null;
  buyer_type: string | null;
  products: string[];
  units: string[];
  category: Category;
  score: number;
  score_reasons: string[];
  status: Status;
  assigned_to: string | null;
  in_review: boolean;
  possible_duplicate_of: number | null;
  nurture_until: string | null;
  feedback: "good" | "bad" | null;
  follow_up_at: string | null;
  contact_form_url: string | null;
  social_links: Record<string, string>;
  created_at: string;
  updated_at: string;
  alert_at?: string | null;
  contacts: Contact[];
}

/** Send to portal (kjs-global-site buyer records). */
export type PortalStatus = "waiting" | "sent" | "duplicate" | "refused" | "failed" | "not_sent";
export interface PortalState {
  status: PortalStatus;
  reason: string;
  sent_at?: string | null;
  tries?: number;
}

export interface CompanyDetail extends Company {
  description: string | null;
  evidence: Evidence[];
  activities: Activity[];
  portal: PortalState | null; // null = never sent
}

export interface Task {
  id?: number;
  name: string;
  products: string[];
  units: ("unit1" | "unit2")[];
  locations: string[];
  countries: string[];
  buyer_types: string[];
  languages: string[];
  keywords: string[];
  exclude_keywords: string[];
  sources: string[];
  directory_urls: string[];
  feed_urls: string[];
  fairs?: string[];
  schedule_minutes: number;
  keep_rule: "all" | "contact_only" | "min_score";
  keep_min_score: number;
  min_score: number;
  max_companies_per_run: number;
  enabled: boolean;
  next_run_at?: string;
  last_run_at?: string | null;
}

export interface Run {
  id: number;
  source: string;
  started_at: string;
  finished_at: string | null;
  status: string;
  found: number;
  new_leads: number;
  error: string | null;
  /** Notes from the source, companies dropped (reason -> count), what happened to the leads sent. */
  details?: { notes?: string[]; dropped?: Record<string, number>; sent?: Record<string, number> } | null;
}

export interface BlockEntry {
  id: number;
  type: "customer" | "competitor" | "manufacturer" | "domain" | "keyword";
  value: string;
  note: string | null;
}
