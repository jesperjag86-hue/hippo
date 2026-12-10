import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Dev server, like nginx does in Docker (frontend/nginx.conf):
//   /api/runs, /api/info, /api/accuracy -> the run service, `make dev-runs` (port 8021)
//   /api/*                              -> the pipeline API, `make dev-api` (port 8020; 8010 is HIRO's)
// Keep in sync with the Makefile (API_DEV_PORT) and backend/service/settings.py (port).
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      // The more specific paths first.
      "/api/runs": { target: "http://localhost:8021" },
      "/api/info": { target: "http://localhost:8021" },
      "/api/accuracy": { target: "http://localhost:8021" },
      "/api": {
        target: "http://localhost:8020",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test-setup.ts"],
  },
});
