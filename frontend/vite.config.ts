import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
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
