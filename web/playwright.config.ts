import { defineConfig } from "@playwright/test";

// Runs against a live stack (`make run` after `make seed` and `make close`).
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:5173",
    channel: process.env.E2E_CHANNEL ?? "chrome", // the installed Chrome; no browser download
    headless: true,
  },
  reporter: [["list"]],
});
