const FONT_PRELOAD_PATTERN =
  /<link\b(?=[^>]*\srel=["']preload["'])(?=[^>]*\sas=["']font["'])[^>]*>\s*/gi;
const CANONICAL_PATTERN = /<link\b(?=[^>]*\srel=["']canonical["'])[^>]*>\s*/gi;
const ROBOTS_PATTERN = /<meta\b(?=[^>]*\sname=["']robots["'])[^>]*>\s*/gi;

export const LOBBY_FONT_OVERRIDE =
  "<style>" +
  '.boot-shell,.boot-shell *{font-family:system-ui,-apple-system,"Segoe UI",sans-serif!important}' +
  'body:has(#root > .boot-shell){font-family:system-ui,-apple-system,"Segoe UI",sans-serif!important}' +
  "</style>";

export const LOBBY_ROBOTS_META = '<meta name="robots" content="noindex" />';

export function buildLobbyHtml(html) {
  return html
    .replace(FONT_PRELOAD_PATTERN, "")
    .replace(CANONICAL_PATTERN, "")
    .replace(ROBOTS_PATTERN, "")
    .replace("</head>", `${LOBBY_FONT_OVERRIDE}${LOBBY_ROBOTS_META}</head>`);
}

function lobbyPreloadTags(bundle) {
  return Object.keys(bundle)
    .filter((file) => /^assets\/LobbyPage-[^/]+\.(js|css)$/.test(file))
    .map((file) =>
      file.endsWith(".css")
        ? `<link rel="preload" as="style" href="/${file}">`
        : `<link rel="modulepreload" crossorigin href="/${file}">`,
    )
    .join("");
}

export function lobbyShellPlugin() {
  return {
    name: "lobby-shell",
    apply: "build",
    enforce: "post",
    generateBundle(_options, bundle) {
      const index = bundle["index.html"];
      if (index?.type !== "asset" || index.source == null) return;
      const indexSource = String(index.source);
      const tags = lobbyPreloadTags(bundle);
      const lobbySource = tags ? indexSource.replace("</head>", `${tags}</head>`) : indexSource;
      this.emitFile({
        type: "asset",
        fileName: "lobby.html",
        source: buildLobbyHtml(lobbySource),
      });
    },
  };
}
