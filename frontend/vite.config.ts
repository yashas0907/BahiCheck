import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // In development the FastAPI backend runs separately on :8000.
    proxy: {
      "/api": "http://127.0.0.1:8000",
      "/welcome": { target: "http://127.0.0.1:8000", bypass: () => "/landing.html" }, // as the server does
    },
  },
  build: {
    outDir: "dist",
    sourcemap: false,
    // The app, and a separate landing page that the server shows at /welcome.
    rollupOptions: { input: ["index.html", "landing.html"] },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    pool: "forks",
    fileParallelism: false,
    css: false,
  },
});
