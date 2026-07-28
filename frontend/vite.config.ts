import { fileURLToPath } from "node:url";

import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  root: fileURLToPath(new URL(".", import.meta.url)),
  test: {
    environment: "jsdom",
    setupFiles: "./tests/helpers.tsx",
    exclude: ["node_modules", "dist", "e2e", "playwright.config.ts"],
  },
});
