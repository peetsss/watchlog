import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { bootConfigPlugin } from "./vite-plugin-boot-config.js";
import { lobbyShellPlugin } from "./vite-plugin-lobby-shell.js";
import { spaDevStatus } from "./vite-plugin-spa-dev.js";

export default defineConfig({
  plugins: [react(), bootConfigPlugin(), spaDevStatus(), lobbyShellPlugin()],
  build: {
    rolldownOptions: {
      preserveEntrySignatures: false,
      output: {
        codeSplitting: {
          groups: [
            {
              name: "vendor",
              test: /node_modules[\\/](react|react-dom|react-router|react-router-dom|scheduler|@tanstack|openapi-fetch|sonner|lucide-react)[\\/]/,
              includeDependenciesRecursively: false,
            },
          ],
          experimentalInlineCommonChunks: {
            maxSize: 64 * 1024,
          },
        },
      },
    },
  },
  server: {
    port: 5173,
    host: "127.0.0.1",
    proxy: {
      "/api": "http://localhost:8001",
      "/health": "http://localhost:8001",
      "/ws": {
        target: "ws://localhost:8001",
        ws: true,
      },
    },
  },
});
