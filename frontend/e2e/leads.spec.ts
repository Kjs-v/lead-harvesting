import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { E2E } from "../playwright.config";
import { agentPost } from "./global-setup";

async function login(page: Page, token = E2E.token) {
  await page.goto("/");
  await page.getByLabel("Admin token").fill(token);
  await page.getByRole("button", { name: "Open" }).click();
}
const row = (page: Page, name: string) => page.locator(".ld-table tbody tr", { hasText: name });
const drawer = (page: Page) => page.getByRole("dialog", { name: "Lead details" });

test.describe("login", () => {
  test("wrong token goes back to login with a message; right token opens Leads", async ({ page }) => {
    await login(page, "wrong-token");
    await expect(page.getByText("That token was not accepted")).toBeVisible();
    await expect(page.getByLabel("Admin token")).toBeVisible();

    await page.getByLabel("Admin token").fill(E2E.token);
    await page.getByRole("button", { name: "Open" }).click();
    await expect(page.getByRole("heading", { name: "Leads", exact: true })).toBeVisible();
    await expect(page.getByText("That token was not accepted")).toHaveCount(0);
  });

  test("sign out returns to the login screen", async ({ page }) => {
    await login(page);
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page.getByLabel("Admin token")).toBeVisible();
  });

  test("page does not go blank when browser storage is blocked", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.addInitScript(() => {
      Object.defineProperty(window, "sessionStorage", { get() { throw new DOMException("blocked", "SecurityError"); } });
    });
    await login(page);
    await expect(page.getByRole("heading", { name: "KJS Leads", exact: true })).toBeVisible();
    expect(errors).toEqual([]);
  });
});

test.describe("lead lists", () => {
  test("agent shows online and each list holds the right leads", async ({ page }) => {
    await login(page);
    await expect(page.getByText("Agent online")).toBeVisible();

    await expect(row(page, "Accra Sweets Importers")).toBeVisible(); // Active demand is the first tab
    await page.getByRole("tab", { name: /Prospects/ }).click();
    await expect(row(page, "Lagos Foods Distribution Ltd")).toBeVisible();
    await expect(row(page, "Kumasi Mart")).toHaveCount(0);
    await page.getByRole("tab", { name: /Needs contact/ }).click();
    await expect(row(page, "Kumasi Mart")).toBeVisible();
    await page.getByRole("tab", { name: "Review queue" }).click();
    await expect(page.getByRole("heading", { name: "Review queue" })).toBeVisible();
  });

  test("search shows only the newest search, even when an older answer arrives late", async ({ page }) => {
    await login(page);
    await page.getByRole("tab", { name: /Prospects/ }).click();
    await expect(row(page, "Lagos Foods Distribution Ltd")).toBeVisible();

    // Make the answer for "zzz" (no matches) slow, so it arrives after the answer for "Lagos".
    await page.route(/\/api\/leads\?.*q=zzz/, async (route) => {
      await new Promise((r) => setTimeout(r, 1500));
      await route.continue();
    });
    const search = page.getByPlaceholder("Company, email, product…");
    await search.fill("zzz");
    await page.waitForTimeout(400); // let the slow request start
    await search.fill("Lagos");
    await page.waitForTimeout(2000); // the slow "zzz" answer has now arrived
    await expect(row(page, "Lagos Foods Distribution Ltd")).toBeVisible();
    await expect(page.getByText("No leads here yet")).toHaveCount(0);
  });

  test("CSV export downloads a file with the leads", async ({ page }) => {
    await login(page);
    await page.getByRole("tab", { name: /Prospects/ }).click();
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Export to Excel (CSV)" }).click(),
    ]);
    expect(download.suggestedFilename()).toMatch(/^kjs-leads-\d{4}-\d\d-\d\d\.csv$/);
    expect(readFileSync(await download.path(), "utf-8")).toContain("Lagos Foods Distribution Ltd");
  });

  test("simple filters: extra ones under More filters, Clear all resets everything", async ({ page }) => {
    await login(page);
    await page.getByRole("tab", { name: /Prospects/ }).click();
    const lagos = page.locator(".ld-table tbody tr", { hasText: "Lagos Foods Distribution Ltd" });
    await expect(lagos).toBeVisible();
    await expect(page.getByLabel("Score at least")).toBeHidden();       // hidden until asked for
    await page.getByRole("button", { name: /More filters/ }).click();
    await page.getByLabel("Score at least").fill("100");
    await expect(page.getByText("No leads here yet")).toBeVisible();
    await page.getByRole("button", { name: /Fewer filters/ }).click();
    await expect(page.getByRole("button", { name: "More filters (1) ▾" })).toBeVisible(); // a hidden filter is still shown as in use
    await page.getByLabel("Search").fill("Lagos");
    await page.getByRole("button", { name: "Clear all" }).click();
    await expect(page.getByLabel("Search")).toHaveValue("");
    await expect(page.getByRole("button", { name: "More filters ▾" })).toBeVisible();
    await expect(lagos).toBeVisible();
  });

  test("custom date + time range limits the list and the CSV download", async ({ page }) => {
    await login(page);
    await page.getByRole("tab", { name: /Prospects/ }).click();
    // Today and the next whole minute, in the browser's own time zone (the leads were all found before it).
    const { day, next, minutesLeft } = await page.evaluate(() => {
      const d = new Date(Date.now() + 60_000);
      const pad = (n: number) => String(n).padStart(2, "0");
      const day = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
      return { day, next: `${pad(d.getHours())}:${pad(d.getMinutes())}`, minutesLeft: 24 * 60 - (d.getHours() * 60 + d.getMinutes()) };
    });
    test.skip(minutesLeft < 3, "too close to midnight for a same-day time range");
    await page.getByLabel("Date found").selectOption("custom");
    await page.getByLabel("From", { exact: true }).fill(day);
    await page.getByLabel("To", { exact: true }).fill(day);
    await page.getByLabel("From time").fill("00:00");
    await page.getByLabel("To time").fill("23:59");
    await expect(page.locator(".ld-table tbody tr", { hasText: "Lagos Foods Distribution Ltd" })).toBeVisible();
    await expect(page.locator(".ld-range-text")).toContainText("→");

    await page.getByLabel("From time").fill(next); // from a minute from now: nothing found yet
    await expect(page.getByText("No leads here yet")).toBeVisible();
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Export to Excel (CSV)" }).click(),
    ]);
    expect(readFileSync(await download.path(), "utf-8")).not.toContain("Lagos Foods Distribution Ltd");
  });
});

test.describe("lead details", () => {
  test("contacts, WhatsApp link, and notes", async ({ page }) => {
    await login(page);
    await page.getByRole("tab", { name: /Prospects/ }).click();
    await row(page, "Lagos Foods Distribution Ltd").click();
    const d = drawer(page);
    await expect(d.getByRole("heading", { name: "Lagos Foods Distribution Ltd" })).toBeVisible();
    await expect(d.getByRole("link", { name: "sales@lagosfoods-e2e.ng" })).toBeVisible();
    await expect(d.getByRole("link", { name: "WhatsApp" })).toHaveAttribute("href", /^https:\/\/wa\.me\/2348157794433\?text=/);

    await d.getByPlaceholder(/Add a note/).fill("Called, asked for price list");
    await d.getByRole("button", { name: "Add", exact: true }).click();
    await expect(d.getByText("Called, asked for price list")).toBeVisible();
    await expect(d.getByPlaceholder(/Add a note/)).toHaveValue("");

    await page.keyboard.press("Escape");
    await expect(d).toHaveCount(0);
  });

  test("Find on LinkedIn opens LinkedIn searches in a new tab; the agent never calls LinkedIn", async ({ page }) => {
    const linkedinCalls: string[] = [];
    page.on("request", (r) => r.url().includes("linkedin.com") && linkedinCalls.push(r.url()));
    await login(page);
    await page.getByRole("tab", { name: /Prospects/ }).click();
    await row(page, "Lagos Foods Distribution Ltd").click();
    const li = drawer(page).getByRole("region", { name: "Find on LinkedIn" });
    const purchasing = li.getByRole("link", { name: "Purchasing" });
    const href = await purchasing.getAttribute("href");
    expect(href).toMatch(/^https:\/\/www\.linkedin\.com\/search\/results\/people\/\?keywords=/);
    const words = new URL(href!).searchParams.get("keywords");
    expect(words).toBe('"Lagos Foods Distribution" purchase OR purchasing OR procurement OR buyer OR sourcing'); // "Ltd" left out
    await expect(purchasing).toHaveAttribute("target", "_blank");
    await expect(li.getByRole("link", { name: "MD / GM" })).toBeVisible();
    const company = await li.getByRole("link", { name: "Company page" }).getAttribute("href");
    expect(new URL(company!).searchParams.get("keywords")).toBe("Lagos Foods Distribution Nigeria");
    expect(linkedinCalls).toEqual([]); // links only: nothing is loaded from LinkedIn
  });

  test("a note that fails to save is kept in the box", async ({ page }) => {
    await login(page);
    await page.getByRole("tab", { name: /Prospects/ }).click();
    await row(page, "Lagos Foods Distribution Ltd").click();
    const d = drawer(page);
    await page.route(/\/activities$/, (route) => route.fulfill({ status: 500, contentType: "application/json", body: "null" }));
    await d.getByPlaceholder(/Add a note/).fill("Important call notes");
    await d.getByRole("button", { name: "Add", exact: true }).click();
    await expect(d.getByText("Request failed (500)")).toBeVisible();
    await expect(d.getByPlaceholder(/Add a note/)).toHaveValue("Important call notes");
  });

  test("follow-up date keeps its time (India time zone)", async ({ page }) => {
    await login(page);
    await page.getByRole("tab", { name: /Prospects/ }).click();
    await row(page, "Lagos Foods Distribution Ltd").click();
    const field = drawer(page).getByLabel("Follow-up");
    await field.fill("2026-12-10T15:30");
    const saved = page.waitForResponse((r) => r.request().method() === "PATCH" && r.ok());
    await field.blur();
    await saved;

    // Click in and out again several times: nothing should change or be saved.
    let patches = 0;
    page.on("request", (r) => { if (r.method() === "PATCH") patches++; });
    for (let i = 0; i < 3; i++) { await field.focus(); await field.blur(); }
    await expect(field).toHaveValue("2026-12-10T15:30");

    await page.keyboard.press("Escape");
    await row(page, "Lagos Foods Distribution Ltd").click();
    await expect(drawer(page).getByLabel("Follow-up")).toHaveValue("2026-12-10T15:30");
    expect(patches).toBe(0);
  });
});

test.describe("search tasks", () => {
  test("lists can hold several items; editing switches tasks; delete works", async ({ page }) => {
    await login(page);
    await page.getByRole("tab", { name: "Search tasks" }).click();

    await page.getByRole("button", { name: "New task" }).click();
    await page.getByLabel("Name").fill("E2E wafer buyers");
    const products = page.getByLabel("Products (comma separated)");
    await products.pressSequentially("wafers, biscuits, chocolate");
    await expect(products).toHaveValue("wafers, biscuits, chocolate");
    await page.getByLabel("Countries (2-letter codes)").pressSequentially("ng, gh");
    await page.getByLabel("Enabled").uncheck(); // so the agent never runs it
    await page.getByRole("button", { name: "Save" }).click();

    const card = page.locator(".ld-card", { hasText: "E2E wafer buyers" });
    await expect(card).toContainText("wafers, biscuits, chocolate · NG, GH");
    await expect(card).toContainText("Paused");

    // Edit, then switch to New task: the form must be empty, not still showing the first task.
    await card.getByRole("button", { name: "Edit" }).click();
    await expect(page.getByLabel("Name")).toHaveValue("E2E wafer buyers");
    await page.getByRole("button", { name: "New task" }).click();
    await expect(page.getByLabel("Name")).toHaveValue("");
    await expect(page.getByRole("heading", { name: "New search task" })).toBeVisible();
    await page.getByRole("button", { name: "Cancel" }).click();

    await card.getByRole("button", { name: "Delete" }).click();
    await expect(card).toHaveCount(0);
  });

  test("directory URLs box accepts several lines", async ({ page }) => {
    await login(page);
    await page.getByRole("tab", { name: "Search tasks" }).click();
    await page.getByRole("button", { name: "New task" }).click();
    await page.getByRole("checkbox", { name: /Directory pages/ }).check();
    const urls = page.getByLabel("Directory page URLs (one per line)");
    await urls.pressSequentially("https://a.example/list.pdf");
    await urls.press("Enter");
    await urls.pressSequentially("https://b.example/members");
    await expect(urls).toHaveValue("https://a.example/list.pdf\nhttps://b.example/members");
  });

  test("trade fairs: tick fairs, save, and they are still ticked when the task is opened again", async ({ page }) => {
    await login(page);
    await page.getByRole("tab", { name: "Search tasks" }).click();
    await page.getByRole("button", { name: "New task" }).click();
    await page.getByLabel("Name").fill("Fair check e2e");
    await page.getByLabel("Products (comma separated)").fill("wafers");
    await expect(page.getByRole("checkbox", { name: /^Anuga/ })).toHaveCount(0); // only shown with the source ticked
    await page.getByRole("checkbox", { name: /Trade fair exhibitors/ }).check();
    await page.getByRole("checkbox", { name: /^ISM/ }).check();
    await page.getByRole("checkbox", { name: /^SIAL Paris/ }).check();
    const saved = page.waitForResponse((r) => r.request().method() === "POST" && r.url().endsWith("/tasks"));
    await page.getByRole("button", { name: /Save|Create/ }).click();
    const body = (await saved).request().postDataJSON();
    expect(body.fairs).toEqual(["ism", "sial"]);
    expect(body.sources).toContain("trade_fairs");
    await page.locator(".ld-card", { hasText: "Fair check e2e" }).getByRole("button", { name: "Edit" }).click();
    await expect(page.getByRole("checkbox", { name: /^ISM/ })).toBeChecked();
    await expect(page.getByRole("checkbox", { name: /^Anuga/ })).not.toBeChecked();
  });
});

test.describe("block list and reports", () => {
  test("add and remove a competitor", async ({ page }) => {
    await login(page);
    await page.getByRole("tab", { name: "Block list" }).click();
    await page.locator("select").first().selectOption("competitor");
    await page.getByPlaceholder("Company name or website").fill("E2E Competitor Foods");
    await page.getByRole("button", { name: "Add", exact: true }).click();
    const r = page.locator("tr", { hasText: "E2E Competitor Foods" });
    await expect(r).toContainText("Competitor");
    await r.getByRole("button", { name: "Remove" }).click();
    await expect(r).toHaveCount(0);
  });

  test("reports count the leads", async ({ page }) => {
    await login(page);
    await page.getByRole("tab", { name: "Reports" }).click();
    await expect(page.locator(".ld-stat", { hasText: "New leads" })).toContainText("3");
    await expect(page.locator(".ld-card", { hasText: "By country" })).toContainText("GH");
  });
});

test.describe("alerts", () => {
  test("a new buyer request pops up a browser notification; old leads do not", async ({ page }) => {
    await page.addInitScript(() => {
      const shown: { title: string; body?: string }[] = [];
      (window as unknown as { __shown: typeof shown }).__shown = shown;
      class FakeNotification {
        static permission = "default";
        static async requestPermission() { FakeNotification.permission = "granted"; return "granted"; }
        onclick: (() => void) | null = null;
        constructor(title: string, opts?: { body?: string }) { shown.push({ title, body: opts?.body }); }
        close() {}
      }
      Object.defineProperty(window, "Notification", { value: FakeNotification });
    });
    await page.clock.install();
    await login(page);
    await page.getByRole("button", { name: "🔕 Turn on alerts" }).click();
    await expect(page.getByRole("button", { name: "🔔 Alerts on" })).toBeVisible();
    await page.clock.runFor(31_000);
    expect(await page.evaluate(() => (window as unknown as { __shown: unknown[] }).__shown)).toEqual([]); // seeded leads are old

    await agentPost("/internal/agent/leads", { leads: [{
      external_key: "e2e:dubai", source: "web_search", kind: "active_demand", name: "Dubai Coffee Buyers LLC",
      website: "https://dubaicoffee-e2e.ae", country: "AE", buyer_type: "importer", products: ["instant coffee"], units: ["unit1"],
      requirement: "Need instant coffee powder, 1 container", contacts: [{ email: "buy@dubaicoffee-e2e.ae", email_badge: "likely" }],
    }] });
    await page.clock.runFor(31_000);
    await expect.poll(() => page.evaluate(() => (window as unknown as { __shown: { title: string; body: string }[] }).__shown))
      .toEqual([{ title: "🔥 New buyer request", body: "Dubai Coffee Buyers LLC · AE · instant coffee" }]);
  });
});

test.describe("v0.3 alerts", () => {
  test("a new buyer request from a company already in the list pops up", async ({ page }) => {
    await page.addInitScript(() => {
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
    // A plain prospect saved before the page is opened
    await agentPost("/internal/agent/leads", { leads: [{
      external_key: "e2e:lisbon-1", source: "osm", kind: "prospect", name: "Lisbon Snack Distribution",
      website: "https://lisbonsnack-e2e.pt", country: "PT", buyer_type: "distributor", products: [], units: [],
      contacts: [{ email: "info@lisbonsnack-e2e.pt", email_badge: "unconfirmed" }],
    }] });
    await page.clock.install();
    await login(page);
    await page.getByRole("button", { name: /Turn on alerts|Alerts on/ }).click();
    await expect(page.getByRole("button", { name: "🔔 Alerts on" })).toBeVisible();
    await page.clock.runFor(31_000);
    await page.evaluate(() => { (window as unknown as { __shown: unknown[] }).__shown.length = 0; });

    // The same company (same website) now asks to buy: merged into the old lead, and still a pop-up.
    await agentPost("/internal/agent/leads", { leads: [{
      external_key: "e2e:lisbon-rfq", source: "news_feeds", kind: "active_demand", name: "Lisbon Snack Distribution",
      website: "https://lisbonsnack-e2e.pt", country: "PT", products: ["wafers"], units: ["unit2"],
      requirement: "Looking for suppliers of wafers", contacts: [],
    }] });
    await page.clock.runFor(31_000);
    await expect.poll(() => page.evaluate(() => (window as unknown as { __shown: { title: string; body: string }[] }).__shown))
      .toEqual([{ title: "🔥 New buyer request", body: "Lisbon Snack Distribution · PT · wafers" }]);
  });
});

test.describe("review fixes", () => {
  test("a buyer request still pops up when 300 other leads arrive right after it", async ({ page }) => {
    await page.addInitScript(() => {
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
    await page.clock.install();
    await login(page);
    await page.getByRole("button", { name: /Turn on alerts|Alerts on/ }).click();
    await expect(page.getByRole("button", { name: "🔔 Alerts on" })).toBeVisible();
    await page.clock.runFor(31_000);
    await page.evaluate(() => { (window as unknown as { __shown: unknown[] }).__shown.length = 0; });

    await agentPost("/internal/agent/leads", { leads: [{
      external_key: "e2e:cairo", source: "web_search", kind: "active_demand", name: "Cairo Wafer Importers",
      website: "https://cairowafer-e2e.eg", country: "EG", buyer_type: "importer", products: ["wafers"], units: ["unit2"],
      requirement: "Need cream wafers, 2 containers", contacts: [{ email: "buy@cairowafer-e2e.eg", email_badge: "likely" }],
    }] });
    const word = (i: number) => Array.from({ length: 3 }, (_, k) => "bcdfghjklmnpqrstvwxz"[(i * 7 + k * 13 + i * k) % 20]).join("");
    for (let batch = 0; batch < 2; batch++) {
      await agentPost("/internal/agent/leads", { leads: Array.from({ length: 150 }, (_, j) => {
        const i = batch * 150 + j;
        return { external_key: `e2e:bulk${i}`, source: "osm", kind: "prospect", name: `${word(i)}${i} ${word(i + 99)} ${i * 37}`,
          country: "GH", buyer_type: "retailer", products: [], units: [], contacts: [] };
      }) });
    }
    await page.clock.runFor(31_000);
    await expect.poll(() => page.evaluate(() => (window as unknown as { __shown: { title: string; body: string }[] }).__shown))
      .toEqual([{ title: "🔥 New buyer request", body: "Cairo Wafer Importers · EG · wafers" }]);
  });

  test("'Today' moves to the new day after midnight while the tab stays open", async ({ page }) => {
    await page.clock.install({ time: new Date("2026-12-09T23:58:30+05:30") });
    await login(page);
    await page.getByLabel("Date found").selectOption("today");
    const today = page.waitForRequest((r) => r.url().includes("/api/leads?") && r.url().includes("found_from=2026-12-08T18%3A30%3A00.000Z"));
    await today;
    const nextDay = page.waitForRequest((r) => r.url().includes("/api/leads?") && r.url().includes("found_from=2026-12-09T18%3A30%3A00.000Z"));
    await page.clock.runFor(150_000); // past midnight India time; the minute refresh fires
    await nextDay;
  });
});

test.describe("0.2.1 run reports", () => {
  test("agent badge shows the version; Runs say why companies were dropped; long errors wrap", async ({ page }) => {
    const auth = { Authorization: `Bearer ${E2E.token}`, "Content-Type": "application/json" };
    const task = await (await fetch(`${E2E.api}/api/leads/tasks`, {
      method: "POST", headers: auth,
      body: JSON.stringify({ name: "E2E why runs", products: ["instant coffee"], countries: ["AU"], sources: ["osm", "web_search", "wikidata"], enabled: false }),
    })).json();
    const base = { task_id: task.id, started_at: "2026-12-10T06:15:00+00:00", finished_at: "2026-12-10T06:17:00+00:00" };
    await agentPost("/internal/agent/runs", { ...base, source: "osm", status: "ok", found: 0, new_leads: 0,
      details: { notes: ["Map search skipped: this task has no cities. Add cities (one per line) in Edit to use it"] } });
    await agentPost("/internal/agent/runs", { ...base, source: "web_search", status: "ok", found: 67, new_leads: 3,
      details: { notes: ["Searches 13–24 of 74 for this task (the next run continues from there)"],
                 dropped: { already_checked: 62, junk_site: 3 }, sent: { added: 2, review: 1 } } });
    await agentPost("/internal/agent/runs", { ...base, source: "wikidata", status: "failed", found: 0, new_leads: 0,
      error: "RuntimeError: " + "Wikidata was too busy to answer for US. ".repeat(12) });
    await agentPost("/internal/agent/heartbeat", { version: "0.2.1", info: {} });

    await login(page);
    await expect(page.getByText("Agent online · v0.2.1")).toBeVisible();
    await page.getByRole("tab", { name: "Search tasks" }).click();
    const card = page.locator(".ld-card", { hasText: "E2E why runs" });
    await card.getByRole("button", { name: "Runs" }).click();
    const runs = card.locator(".ld-runs");
    await expect(runs).toContainText("this task has no cities");
    await expect(runs).toContainText("Sent: 2 new in the lists · 1 new, in the Review queue");
    await expect(runs).toContainText("Dropped: 62 already checked in the last 30 days · 3 not a company site");
    await expect(runs).toContainText("Searches 13–24 of 74");
    // The long error wraps inside the card instead of making the page scroll sideways
    const width = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(width).toBeLessThanOrEqual(1);
  });
});

test.describe("send to portal", () => {
  test("ticked leads are queued for the portal; the row and the lead page show it", async ({ page }) => {
    await login(page);
    await page.getByRole("tab", { name: /Prospects/ }).click();
    await expect(row(page, "Lagos Foods Distribution Ltd")).toBeVisible();
    await page.getByRole("checkbox", { name: "Tick Lagos Foods Distribution Ltd" }).check();
    await expect(page.getByText("1 ticked")).toBeVisible();
    await expect(drawer(page)).toHaveCount(0); // ticking never opens the lead
    await page.getByRole("button", { name: "Send to portal" }).click();
    // The e2e server has no portal set up: the lead waits and goes once it is
    await expect(page.getByRole("status").filter({ hasText: "not set up yet" })).toBeVisible();
    await expect(row(page, "Lagos Foods Distribution Ltd").getByText("Waiting to go to the portal")).toBeVisible();
    await row(page, "Lagos Foods Distribution Ltd").click();
    await expect(drawer(page).getByLabel("KJS portal")).toContainText("Waiting to go to the portal");
  });
});

test.describe("fair contacts and fair markets", () => {
  test("a badge-scan CSV becomes leads; a row without consent is refused", async ({ page }) => {
    await login(page);
    await page.getByRole("tab", { name: /Fair contacts/ }).click();
    await page.getByLabel("Fair and year").fill("Gulfood 2027");
    await page.getByLabel("CSV file").setInputFiles({
      name: "scans.csv", mimeType: "text/csv",
      buffer: Buffer.from("Company,Name,Job title,Email,Country,Consent\n" +
        "Doha Snacks Trading,Ahmed Saleh,Purchasing manager,ahmed@dohasnacks-e2e.qa,Qatar,yes\n" +
        "Said No Ltd,Lina,Buyer,lina@saidno-e2e.example,Qatar,no\n"),
    });
    await page.getByRole("button", { name: "Import" }).click();
    await expect(page.getByRole("status")).toContainText("1 new lead");
    await expect(page.getByRole("status")).toContainText("Row 3: no consent to be contacted");
    await page.getByRole("tab", { name: /Prospects/ }).click();
    await row(page, "Doha Snacks Trading").click();
    await expect(drawer(page)).toContainText("met at a trade fair: Gulfood 2027");
    await expect(drawer(page)).toContainText("Consent to be contacted: given at Gulfood 2027");
  });

  test("starting a task from a fair fills in its markets and buyer types", async ({ page }) => {
    await login(page);
    await page.getByRole("tab", { name: /Search tasks/ }).click();
    await page.getByRole("button", { name: "New task" }).click();
    await page.getByLabel("Start from a fair (optional)").selectOption("gulfood");
    await expect(page.getByLabel("Name")).toHaveValue("Buyers around Gulfood");
    await expect(page.getByLabel("Countries (2-letter codes)")).toHaveValue(/AE, SA, OM/);
    await expect(page.getByRole("checkbox", { name: "importer" })).toBeChecked();
    await expect(page.getByRole("checkbox", { name: "retail chain" })).toBeChecked();
  });
});
