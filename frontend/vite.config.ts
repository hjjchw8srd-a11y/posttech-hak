import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig, searchForWorkspaceRoot } from "vite";

const frontendHost = process.env.VITE_FRONTEND_HOST ?? "127.0.0.1";
const frontendPort = Number(process.env.VITE_FRONTEND_PORT ?? "5173");
const backendTarget = process.env.VITE_BACKEND_TARGET ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: frontendHost,
    port: frontendPort,
    strictPort: true,
    fs: {
      allow: [
        searchForWorkspaceRoot(fileURLToPath(new URL(".", import.meta.url))),
        fileURLToPath(new URL("../output/pdf", import.meta.url)),
      ],
    },
    proxy: {
      "/api": {
        target: backendTarget,
        changeOrigin: false,
      },
    },
  },
  preview: {
    host: frontendHost,
    port: frontendPort,
    strictPort: true,
  },
});
