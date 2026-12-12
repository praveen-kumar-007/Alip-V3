import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Tests that need the real demo API (backend/scripts/devserver.py on port 8000). Run: npm run test:live
export default defineConfig({
  plugins: [react()],
  test: {
    globals: true,
    environment: "jsdom",
    setupFiles: ["src/test/setup.ts"],
    include: ["src/**/*.live.test.{ts,tsx}"],
    testTimeout: 240000,
    hookTimeout: 240000,
    fileParallelism: false,
    sequence: { concurrent: false },
  },
});
