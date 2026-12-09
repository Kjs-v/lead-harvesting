// Priority 1 end-to-end tests (E2E_TEST_PLAN.md section 2), with the instant-coffee test data.
// Each test name starts with its plan ID. Leads come in the same way the real agent sends them: signed agent API calls.
import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { E2E } from "../playwright.config";
import { COMPETITOR, DUPLICATE, LEADS, PHONES, TASKS, type SeedLead } from "./coffee-data";
import { agentPost } from "./global-setup";

async function login(page: Page) {
  await page.goto("/");
  await page.getByLabel("Admin token").fill(E2E.token);
  await page.getByRole("button", { name: "Open" }).click();
  await expect(page.getByRole("heading", { name: "Leads", exact: true })).toBeVisible();
}
const row = (page: Page, name: string) => page.locator(".ld-table tbody tr", { hasText: name });
const drawer = (page: Page) => page.getByRole("dialog", { name: "Lead details" });
const send = (leads: SeedLead[]) => agentPost("/internal/agent/leads", { leads }) as Promise<{ results: Record<string, string> }>;
const tab = (page: Page, name: RegExp | string) => page.getByRole("tab", { name }).click();

function fakeNotifications(page: Page) {
  return page.addInitScript(() => {
    const shown: { title: string; body?: string }[] = [];
    (window as unknown as { __shown: typeof shown }).__shown = shown;
    class FakeNotification {
      static permission = "granted";
      static async requestPermission() { return "granted"; }
      onclick: (() => void) | null = null;
      constructor(title: string, opts?: { body?: string }) { shown.push({ title, body: opts?.body }); }
      close() {}
    }
    Object.defineProperty(window, "Notification", { value: FakeNotification });
  });
}
const shown = (page: Page) => page.evaluate(() => (window as unknown as { __shown: { title: string; body: string }[] }).__shown);

// Tests run in file order on one worker (playwright.config.ts); later tests use the leads earlier ones bring in.

test.describe("P1 · instant coffee", () => {
  test("P1-06 / P1-07 · create tasks C1–C6 in the UI; agent gets each once; Run now hands one out again", async ({ page }) => {
    await login(page);
    await tab(page, "Search tasks");
    for (const t of TASKS) {
      await page.getByRole("button", { name: "New task" }).click();
      await page.getByLabel("Name").fill(t.name);
      for (const [label, value] of [["Products (comma separated)", t.products], ["Countries (2-letter codes)", t.countries],
                                    ["Cities for map search", t.cities], ["Search languages", t.languages]]) {
        const box = page.getByLabel(label);
        await box.fill(""); // some boxes start with a default (languages = "en")
        for (const [i, part] of value.split("\n").entries()) { // a new line in the Cities box = Enter
          if (i) await box.press("Enter");
          await box.pressSequentially(part);
        }
        await expect(box).toHaveValue(value);
      }
      await page.getByRole("checkbox", { name: /Unit 1/ }).check();
      await page.getByLabel("Max companies per run").fill("50");
      await page.getByLabel("Review below score").fill("40");
      await page.getByRole("button", { name: "Save" }).click();
      await expect(page.locator(".ld-card", { hasText: t.name })).toContainText(`${t.products} · ${t.countries}`);
    }

    // The agent claims due tasks (at most 5 per call): all six must come out, each exactly once.
    const claimed: { name: string; products: string[]; countries: string[]; languages: string[]; locations: string[] }[] = [];
    for (let i = 0; i < 4; i++) {
      const r = await agentPost("/internal/agent/claim-tasks", {}) as { tasks: typeof claimed };
      claimed.push(...r.tasks.filter((x) => x.name.startsWith("E2E C")));
    }
    expect(claimed.map((c) => c.name).sort()).toEqual(TASKS.map((t) => t.name).sort());
    const c5 = claimed.find((c) => c.name.includes("C5"))!;
    expect(c5).toMatchObject({ products: ["Spray-Dried Instant Coffee"], countries: ["MA", "TR"], languages: ["fr", "ar", "tr"] });

    // K3: "City, Country" is ONE place for the map search; cities are separated by new lines.
    expect(c5.locations).toEqual(["Casablanca, Morocco"]);
    expect(claimed.find((c) => c.name.includes("C1"))!.locations).toEqual(["Dubai, UAE", "Riyadh, Saudi Arabia"]);

    // Run now on C4 makes it due again; only C4 comes out.
    await page.locator(".ld-card", { hasText: TASKS[3].name }).getByRole("button", { name: "Run now" }).click();
    await expect.poll(async () => ((await agentPost("/internal/agent/claim-tasks", {})) as { tasks: { name: string }[] })
      .tasks.map((t) => t.name)).toEqual([TASKS[3].name]);
  });

  test("P1-13 · coffee leads land in the right list", async ({ page }) => {
    const r = await send(LEADS);
    expect(r.results).toEqual(Object.fromEntries(LEADS.map((l) => [l.external_key, "added"])));
    await login(page);
    await expect(row(page, "Lagos Instant Coffee Buyers")).toBeVisible(); // Active demand tab
    await tab(page, /Prospects/);
    for (const name of ["Gulf Soluble Coffee Trading LLC", "Thames Beverage Imports Ltd", "Hamburg Kaffee Import GmbH",
                        "Casablanca Distribution Café", "İstanbul Hazır Kahve İthalat", "Distribuidora Café México SA"]) {
      await expect(row(page, name)).toBeVisible();
    }
    await expect(row(page, "Cairo Food Stuff Co.")).toHaveCount(0);
    await tab(page, /Needs contact/);
    await expect(row(page, "Cairo Food Stuff Co.")).toBeVisible();
  });

  test("P1-10 · country filter shows only that country", async ({ page }) => {
    await login(page);
    await tab(page, /Prospects/);
    await page.getByLabel("Country").fill("DE");
    await expect(row(page, "Hamburg Kaffee Import GmbH")).toBeVisible();
    await expect(page.locator(".ld-table tbody tr")).toHaveCount(1);
    await page.getByLabel("Country").fill("TR");
    await expect(row(page, "İstanbul Hazır Kahve İthalat")).toBeVisible();
    await expect(page.locator(".ld-table tbody tr")).toHaveCount(1);
  });

  test("P1-12 · phone numbers are stored in +country format for 8 countries", async ({ page }) => {
    await login(page);
    for (const [name, phone] of Object.entries(PHONES)) {
      await tab(page, name === "Lagos Instant Coffee Buyers" ? /Active demand/ : /Prospects/);
      // Search by an ASCII word: the local test database (SQLite) can't lower-case "İ" (see K4 in the plan).
      await page.getByLabel("Search").fill(name.split(" ").find((w) => /^[A-Za-z]+$/.test(w) && w.length > 3)!);
      await row(page, name).click();
      await expect(drawer(page), `${name}`).toContainText(phone);
      await drawer(page).getByRole("button", { name: "Close" }).click();
      await page.getByLabel("Search").fill("");
    }
  });

  test("P1-15 · same company from a second source is merged, not added twice", async ({ page }) => {
    expect((await send([DUPLICATE])).results).toEqual({ "t:dup": "merged" });
    await login(page);
    await tab(page, /Prospects/);
    await page.getByLabel("Search").fill("Gulf Soluble");
    await expect(page.locator(".ld-table tbody tr")).toHaveCount(1);
    await row(page, "Gulf Soluble Coffee Trading").click();
    await expect(drawer(page).locator(".ld-evidence li")).toHaveCount(2);
  });

  test("P1-16 · a competitor on the Block list never comes in", async ({ page }) => {
    await login(page);
    await tab(page, "Block list");
    await page.locator("select").first().selectOption("competitor");
    await page.getByPlaceholder("Company name or website").fill("Melbourne Coffee Roasters");
    await page.getByRole("button", { name: "Add", exact: true }).click();
    await expect(page.locator("tr", { hasText: "Melbourne Coffee Roasters" })).toContainText("Competitor");

    const claim = await agentPost("/internal/agent/claim-tasks", {}) as { blocked_names: string[] };
    expect(claim.blocked_names).toContain("melbourne coffee roasters"); // the agent is told to skip it
    expect((await send([COMPETITOR])).results).toEqual({ "t:au2": "blocked" }); // and the website refuses it anyway
    await tab(page, /Prospects/);
    await page.getByLabel("Search").fill("Melbourne");
    await expect(page.getByText("No leads here yet")).toBeVisible();
  });

  test("P1-17 · a lead sent during a run shows up on an open page without reloading", async ({ page }) => {
    await page.clock.install();
    await login(page);
    await tab(page, /Prospects/);
    await expect(row(page, "Gulf Soluble Coffee Trading LLC")).toBeVisible();
    await send([{ external_key: "t:cl1", source: "web_search", kind: "prospect", name: "Santiago Café Soluble Ltda",
      website: "https://santiagocafe.example", country: "CL", city: "Santiago", buyer_type: "importer",
      products: ["Spray-Dried Instant Coffee"], units: ["unit1"],
      contacts: [{ email: "compras@santiagocafe.example", email_badge: "likely" }] }]);
    await expect(row(page, "Santiago Café Soluble Ltda")).toHaveCount(0); // not yet: no reload, no refresh tick
    await page.clock.runFor(61_000);
    await expect(row(page, "Santiago Café Soluble Ltda")).toBeVisible();
  });

  test("P1-19 · a new coffee buyer request pops up; existing leads don't", async ({ page }) => {
    await fakeNotifications(page);
    await page.clock.install();
    await login(page);
    await page.getByRole("button", { name: /Turn on alerts|Alerts on/ }).click();
    await expect(page.getByRole("button", { name: "🔔 Alerts on" })).toBeVisible();
    await page.clock.runFor(31_000);
    expect(await shown(page)).toEqual([]);
    await send([{ external_key: "t:sa2", source: "web_search", kind: "active_demand", name: "Jeddah Hotel Supplies Est.",
      website: "https://jeddahsupplies.example", country: "SA", buyer_type: "distributor", products: ["Agglomerated Instant Coffee"],
      units: ["unit1"], requirement: "RFQ: agglomerated instant coffee 100 g jars, 1 x 40ft container",
      contacts: [{ email: "rfq@jeddahsupplies.example", email_badge: "likely" }] }]);
    await page.clock.runFor(31_000);
    await expect.poll(() => shown(page)).toEqual([
      { title: "🔥 New buyer request", body: "Jeddah Hotel Supplies Est. · SA · agglomerated instant coffee" }]); // products are stored lower-case
  });

  test("P1-21 · date filter: coffee leads are under Today, not Yesterday; Date found shows today", async ({ page }) => {
    await login(page);
    await tab(page, /Prospects/);
    await page.getByLabel("Product").fill("instant coffee");
    await page.getByLabel("Date found").selectOption("today");
    await expect(row(page, "Thames Beverage Imports Ltd")).toBeVisible();
    const today = new Date().toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" });
    await expect(row(page, "Thames Beverage Imports Ltd").locator("td").last()).toContainText(today);
    await page.getByLabel("Date found").selectOption("yesterday");
    await expect(page.getByText("No leads here yet")).toBeVisible();
    await page.getByLabel("Date found").selectOption("custom");
    const ymd = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
    await page.getByLabel("From", { exact: true }).fill(ymd);
    await page.getByLabel("To", { exact: true }).fill(ymd);
    await expect(row(page, "Thames Beverage Imports Ltd")).toBeVisible();
  });

  test("P1-22 · CSV export of coffee leads: only coffee, with Date found, formulas escaped", async ({ page }) => {
    await send([{ external_key: "t:inj", source: "web_search", kind: "prospect", name: "=HYPERLINK(\"http://x.example\")",
      website: "https://inj-coffee.example", country: "GB", buyer_type: "importer", products: ["instant coffee"], units: ["unit1"],
      contacts: [{ email: "a@inj-coffee.example", email_badge: "likely" }] }]);
    await login(page);
    await tab(page, /Prospects/);
    await page.getByLabel("Product").fill("instant coffee");
    await expect(row(page, "Thames Beverage Imports Ltd")).toBeVisible();
    const [dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Export to Excel (CSV)" }).click()]);
    const csv = readFileSync((await dl.path())!, "utf-8");
    expect(csv).toContain("Date found (UTC)");
    for (const n of ["Gulf Soluble Coffee Trading LLC", "Hamburg Kaffee Import GmbH", "Distribuidora Café México SA"]) expect(csv).toContain(n);
    expect(csv).not.toContain("Lagos Foods Distribution Ltd"); // a wafer lead
    expect(csv).toContain("'=HYPERLINK");
  });
});
