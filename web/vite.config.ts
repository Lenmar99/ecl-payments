import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const apiTarget = process.env.VITE_API_URL ?? "http://localhost:8000";
// API routes proxied in development; the UI itself uses hash routes (#/...).
// Must cover every top-level API path (tests/test_api.py checks it against the FastAPI app).
export const apiPaths = [
  "/api", "/audit", "/bases", "/capital", "/counterparties", "/docs", "/health", "/me", "/merchants",
  "/monitoring", "/overlays", "/parameters", "/portfolio", "/receivables", "/replay", "/reports",
  "/runs", "/scenarios", "/stress", "/users",
];

export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: Number(process.env.WEB_PORT ?? 5173),
    proxy: Object.fromEntries(apiPaths.map((p) => [p, apiTarget])),
  },
});
