import { defineConfig } from "@playwright/test";
import os from "node:os";
import path from "node:path";

// The browser tests start their OWN backend (port 8099, fresh SQLite file) and Leads pages (port 5199),
// so they never touch the data of the copy you run with start.bat.
export const E2E = {
  token: "e2e-token",
  secret: "e2e0".repeat(16), // 64 chars, test only
  api: "http://127.0.0.1:8099",
  // E2E_WEB_PORT: another port when 5199 is taken by something else on this PC
  web: `http://localhost:${process.env.E2E_WEB_PORT || 5199}`,
};
const db = path.join(os.tmpdir(), `kjs_leads_e2e_${Date.now()}.db`).replace(/\\/g, "/");
const python = path.resolve(import.meta.dirname, "../.venv/Scripts/python.exe");

export default defineConfig({
  testDir: "./e2e",
  globalSetup: "./e2e/global-setup.ts",
  fullyParallel: false,
  workers: 1, // tests share one database
  timeout: 30_000,
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: E2E.web,
    channel: "chrome", // uses the installed Google Chrome, no browser download
    timezoneId: "Asia/Kolkata",
    locale: "en-IN",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  webServer: [
    {
      command: `"${python}" -m uvicorn app.main:app --host 127.0.0.1 --port 8099`,
      cwd: path.resolve(import.meta.dirname, "../backend"),
      url: `${E2E.api}/health`,
      reuseExistingServer: false,
      timeout: 60_000,
      env: {
        LEADS_DATABASE_URL: `sqlite:///${db}`,
        LEADS_ADMIN_TOKEN: E2E.token,
        LEADS_AGENT_SECRET: E2E.secret,
        PYTHONUTF8: "1",
      },
    },
    {
      command: `npx vite --port ${process.env.E2E_WEB_PORT || 5199} --strictPort`,
      url: E2E.web,
      reuseExistingServer: false,
      timeout: 60_000,
      env: { LEADS_API: E2E.api },
    },
  ],
});
