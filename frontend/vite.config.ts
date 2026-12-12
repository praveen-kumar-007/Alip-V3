/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The browser only ever talks to its own origin: /api is proxied to the API in development,
// and by nginx in production. No other host is contacted.
const API_TARGET = process.env.ALIP_API_TARGET ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, strictPort: true, proxy: { "/api": { target: API_TARGET, changeOrigin: false } } },
  preview: { port: 4173, proxy: { "/api": { target: API_TARGET, changeOrigin: false } } },
  build: { outDir: "dist", sourcemap: false },
  test: {
    globals: true,
    environment: "jsdom",
    setupFiles: ["src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    exclude: ["src/**/*.live.test.{ts,tsx}", "node_modules/**"],
  },
});
