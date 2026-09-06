import { fileURLToPath } from "node:url";

import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

const frontendRoot = fileURLToPath(new URL(".", import.meta.url));

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, frontendRoot, "");
  const apiProxyTarget =
    env.VITE_DEV_API_PROXY_TARGET ?? "http://127.0.0.1:8000";

  return {
    plugins: [react()],
    root: frontendRoot,
    server: {
      proxy: {
        "/api": { target: apiProxyTarget, changeOrigin: true },
        "/metrics": { target: apiProxyTarget, changeOrigin: true }
      }
    },
    test: {
      environment: "jsdom",
      setupFiles: "./src/test/setup.ts"
    }
  };
});
