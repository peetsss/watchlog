import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

function preloadAppChunks() {
  return {
    name: "preload-app-chunks",
    apply: "build" as const,
    enforce: "post" as const,
    generateBundle(
      _options: unknown,
      bundle: Record<string, { type: string; source?: string | Uint8Array }>,
    ) {
      const html = bundle["index.html"];
      if (html?.type !== "asset" || html.source == null) return;
      const appAssets = Object.keys(bundle).filter((file) =>
        /^assets\/(AppShell|HubPage|GroupsPage|GroupPage|GroupJoinPage|SearchPage|AccountPage|LobbyPage|JoinDialog|StartNightDialog|MovieDetailSheet)-[^/]+\.(js|css)$/.test(
          file,
        ),
      );
      if (!appAssets.length) return;
      const tags = appAssets
        .map((file) =>
          file.endsWith(".css")
            ? `<link rel="preload" as="style" href="/${file}">`
            : `<link rel="modulepreload" crossorigin href="/${file}">`,
        )
        .join("");
      html.source = String(html.source).replace("</head>", `${tags}</head>`);
    },
  };
}

export default defineConfig({
  plugins: [react(), preloadAppChunks()],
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
