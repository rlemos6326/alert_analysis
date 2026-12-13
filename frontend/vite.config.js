import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev server only: forwards API calls to the local platform. The production build is served by `serve` itself.
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    proxy: { "/api": "http://127.0.0.1:8765", "/reports": "http://127.0.0.1:8765" },
  },
  build: { outDir: "dist", sourcemap: false },
});
