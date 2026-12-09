// Seeds the test backend the same way the real agent does: signed calls to /internal/agent/*.
import { createHash, createHmac } from "node:crypto";
import { E2E } from "../playwright.config";

export async function agentPost(path: string, payload: unknown) {
  const body = JSON.stringify(payload);
  const ts = Math.floor(Date.now() / 1000);
  const msg = `${ts}.POST.${path}.${createHash("sha256").update(body).digest("hex")}`;
  const sig = createHmac("sha256", E2E.secret).update(msg).digest("hex");
  const r = await fetch(E2E.api + path, {
    method: "POST",
    body,
    headers: { "Content-Type": "application/json", "X-Agent-Timestamp": String(ts), "X-Agent-Signature": sig },
  });
  if (!r.ok) throw new Error(`${path} -> ${r.status} ${await r.text()}`);
  return r.json();
}

export default async function globalSetup() {
  await agentPost("/internal/agent/heartbeat", { version: "e2e", info: {} });
  const res = await agentPost("/internal/agent/leads", {
    leads: [
      {
        external_key: "e2e:lagos", source: "osm", kind: "prospect", name: "Lagos Foods Distribution Ltd",
        website: "https://lagosfoods-e2e.ng", country: "NG", city: "Lagos", buyer_type: "distributor",
        products: ["wafers", "biscuits"], units: ["unit2"], evidence_url: "https://lagosfoods-e2e.ng/contact",
        contacts: [
          { email: "sales@lagosfoods-e2e.ng", email_badge: "likely" },
          { phone: "+2348157794433", phone_type: "mobile", phone_badge: "likely", whatsapp: true },
        ],
      },
      {
        external_key: "e2e:accra", source: "web_search", kind: "active_demand", name: "Accra Sweets Importers",
        website: "https://accrasweets-e2e.com.gh", country: "GH", city: "Accra", buyer_type: "importer",
        products: ["chocolate"], units: ["unit2"], requirement: "Looking for a chocolate bar supplier, 2 containers a month",
        evidence_url: "https://accrasweets-e2e.com.gh/news", contacts: [{ email: "buy@accrasweets-e2e.com.gh", email_badge: "likely" }],
      },
      {
        external_key: "e2e:kumasi", source: "osm", kind: "prospect", name: "Kumasi Mart",
        country: "GH", city: "Kumasi", buyer_type: "retail_chain", products: ["biscuits"], units: ["unit2"], contacts: [],
      },
    ],
  });
  for (const [k, v] of Object.entries(res.results as Record<string, string>)) {
    if (v !== "added") throw new Error(`seed lead ${k} was ${v}`);
  }
}
