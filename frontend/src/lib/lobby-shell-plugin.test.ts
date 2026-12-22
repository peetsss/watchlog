import { describe, expect, it } from "vitest";
import { buildLobbyHtml, lobbyShellPlugin } from "../../vite-plugin-lobby-shell.js";

const INDEX_HTML = `<!doctype html>
<html lang="en">
  <head>
    <link
      rel="preload"
      as="font"
      type="font/woff2"
      href="/fonts/baloo-2-latin-wght-normal.woff2"
      crossorigin
    />
    <link
      as="font"
      href="/fonts/inter-latin-wght-normal.woff2"
      rel="preload"
      type="font/woff2"
      crossorigin
    />
    <link rel="canonical" href="https://watchlog.org/" />
    <meta name="robots" content="index" />
    <link rel="stylesheet" href="/assets/frontend.css">
  </head>
  <body><div id="root"></div></body>
</html>`;

type EmittedAsset = { type: string; fileName: string; source: string };

function parseHtml(source: string) {
  return new DOMParser().parseFromString(source, "text/html");
}

describe("lobby shell build plugin", () => {
  it("strips font preloads and adds the boot-shell fallback style", () => {
    const lobby = buildLobbyHtml(INDEX_HTML);

    expect(lobby).not.toMatch(
      /<link\b(?=[^>]*\srel=["']preload["'])(?=[^>]*\sas=["']font["'])[^>]*>/i,
    );
    expect(lobby).not.toContain("/fonts/baloo-2-latin-wght-normal.woff2");
    expect(lobby).not.toContain("/fonts/inter-latin-wght-normal.woff2");
    expect(lobby).toMatch(/font-family:\s*[^;}]*system-ui/);
    expect(lobby).toContain("sans-serif");
    expect(lobby).toContain("</head>");
  });

  it("preloads the lobby route chunk only in the emitted lobby.html shell", () => {
    const emitted: EmittedAsset[] = [];
    const plugin = lobbyShellPlugin();
    const generateBundle = plugin.generateBundle;
    if (typeof generateBundle !== "function") throw new Error("generateBundle hook is missing");
    const bundle = {
      "index.html": { type: "asset", fileName: "index.html", source: INDEX_HTML },
      "assets/LobbyPage-abc123.js": { type: "chunk", fileName: "assets/LobbyPage-abc123.js" },
      "assets/LobbyPage-abc123.css": {
        type: "asset",
        fileName: "assets/LobbyPage-abc123.css",
        source: "",
      },
    };

    generateBundle.call(
      {
        emitFile: (asset: EmittedAsset) => {
          emitted.push(asset);
          return "lobby.html";
        },
      } as never,
      {} as never,
      bundle as never,
      false,
    );

    const index = parseHtml(String(bundle["index.html"].source));
    expect(
      index.querySelector('link[rel="modulepreload"][href="/assets/LobbyPage-abc123.js"]'),
    ).toBeNull();
    expect(
      index.querySelector('link[rel="preload"][as="style"][href="/assets/LobbyPage-abc123.css"]'),
    ).toBeNull();
    expect(String(bundle["index.html"].source)).not.toContain("LobbyPage-abc123");
    expect(index.querySelector('link[rel="preload"][as="font"]')).not.toBeNull();

    expect(emitted).toHaveLength(1);
    expect(emitted[0].type).toBe("asset");
    expect(emitted[0].fileName).toBe("lobby.html");
    const lobbySource = String(emitted[0].source);
    const lobby = parseHtml(lobbySource);
    expect(lobby.querySelector('link[rel="preload"][as="font"]')).toBeNull();
    expect(
      lobby.querySelector('link[rel="modulepreload"][href="/assets/LobbyPage-abc123.js"]'),
    ).not.toBeNull();
    expect(
      lobby.querySelector('link[rel="preload"][as="style"][href="/assets/LobbyPage-abc123.css"]'),
    ).not.toBeNull();
    expect(lobbySource).toMatch(/font-family:\s*[^;}]*system-ui/);
    expect(lobbySource).toContain("sans-serif");
    expect(lobby.querySelector('link[rel="canonical"]')).toBeNull();
    const robots = lobby.querySelectorAll('meta[name="robots"]');
    expect(robots).toHaveLength(1);
    expect(robots[0]?.getAttribute("content")).toBe("noindex");
  });
});
