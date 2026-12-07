import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev server proxies the API to the standalone FastAPI backend (override with LEADS_API=http://host:port).
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": process.env.LEADS_API || "http://localhost:8000" } },
});
