(() => {
  const markDone = () => {
    window.__watchlogBootDone = true;
  };
  if (window.__watchlogBootSuperseded) {
    markDone();
    return;
  }
  const script = document.currentScript;
  const rawConfig = script && script.dataset ? script.dataset.watchlogBootConfig : null;
  let config = null;
  try {
    config = rawConfig ? JSON.parse(rawConfig) : null;
  } catch {
    config = null;
  }
  const validConfig =
    config &&
    typeof config === "object" &&
    typeof config.lobbyShellPrefix === "string" &&
    Array.isArray(config.spaPatterns) &&
    config.spaPatterns.every((pattern) => typeof pattern === "string") &&
    typeof config.tmdbImagePattern === "string" &&
    typeof config.tmdbImageFlags === "string" &&
    Array.isArray(config.backdropSizes) &&
    config.backdropSizes.length > 0 &&
    config.backdropSizes.every((size) => typeof size === "string" && /^w\d+$/.test(size));
  if (!validConfig) {
    markDone();
    return;
  }
  let routePatterns;
  let TMDB_IMAGE_URL;
  try {
    routePatterns = config.spaPatterns.map((pattern) => new RegExp(`^(?:${pattern})$`));
    TMDB_IMAGE_URL = new RegExp(config.tmdbImagePattern, config.tmdbImageFlags);
  } catch {
    markDone();
    return;
  }
  const lobbyIdFromPath = (pathname) => {
    let decoded = null;
    try {
      decoded = decodeURIComponent(pathname);
    } catch {
      return null;
    }
    const normalized = decoded.replace(/^\//, "").replace(/\/+$/, "");
    if (!normalized.startsWith(config.lobbyShellPrefix)) return null;
    const candidate = normalized.slice(config.lobbyShellPrefix.length);
    if (!candidate || candidate.includes("/")) return null;
    return routePatterns.some((pattern) => pattern.test(normalized)) ? candidate : null;
  };
  const lobbyId = lobbyIdFromPath(window.location.pathname);
  if (!lobbyId) {
    markDone();
    return;
  }
  const boot = { lobbyId, lobby: null, session: null, ready: null };
  window.__watchlogBoot = boot;

  const READ_TIMEOUT_MS = 4500;
  const readJson = (url) => {
    const controller = new AbortController();
    let timer = 0;
    const timeout = new Promise((resolve) => {
      timer = window.setTimeout(() => {
        controller.abort();
        resolve(null);
      }, READ_TIMEOUT_MS);
    });
    const request = Promise.resolve()
      .then(() =>
        fetch(url, {
          credentials: "same-origin",
          headers: { Accept: "application/json" },
          signal: controller.signal,
        }),
      )
      .then(async (response) => {
        const payload = await response.json().catch(() => null);
        return response.ok ? payload : null;
      })
      .catch(() => null);
    return Promise.race([request, timeout]).finally(() => {
      window.clearTimeout(timer);
    });
  };

  const sessionReady = readJson("/api/auth/session").then((session) => {
    if (window.__watchlogBootSuperseded) return null;
    boot.session = session;
    return session;
  });

  const lobbyReady = sessionReady.then((session) => {
    if (window.__watchlogBootSuperseded) return null;
    if (!session || (session.mode !== "member" && session.mode !== "guest")) return null;
    return readJson(`/api/lobby/${encodeURIComponent(lobbyId)}/`).then((envelope) => {
      if (window.__watchlogBootSuperseded) return null;
      const lobby = envelope && envelope.lobby ? envelope.lobby : null;
      boot.lobby = lobby;
      if (lobby && lobbyIdFromPath(window.location.pathname) === lobbyId) preloadLobbyImages(lobby);
      return lobby;
    });
  });

  boot.ready = Promise.all([sessionReady, lobbyReady]).then(() => boot);

  const backdropSizes = config.backdropSizes;

  function sizedImage(url, size) {
    if (!url) return null;
    const imageMatch = TMDB_IMAGE_URL.exec(url);
    if (!imageMatch) return url;
    return `${imageMatch[1]}${size}${imageMatch[3]}`;
  }

  function srcSetFor(url, sizes) {
    if (!url || !TMDB_IMAGE_URL.test(url) || !sizes.length) return "";
    return sizes.map((size) => `${sizedImage(url, size)} ${Number(size.slice(1))}w`).join(", ");
  }

  function addPreload(url, sizes, srcSet) {
    if (!url) return;
    for (const existing of document.head.querySelectorAll('link[rel="preload"][as="image"]')) {
      if (
        existing.getAttribute("href") === url &&
        (existing.getAttribute("imagesrcset") || "") === srcSet &&
        (existing.getAttribute("imagesizes") || "") === (srcSet ? sizes : "")
      ) {
        return;
      }
    }
    const link = document.createElement("link");
    link.setAttribute("rel", "preload");
    link.setAttribute("as", "image");
    link.setAttribute("href", url);
    link.setAttribute("data-preload-owner", "lobby");
    if (srcSet) {
      link.setAttribute("imagesrcset", srcSet);
      link.setAttribute("imagesizes", sizes);
    }
    document.head.appendChild(link);
  }

  function preloadImage(path, sizes, imageSizes) {
    if (!path) return;
    addPreload(
      sizedImage(path, imageSizes[imageSizes.length - 1]),
      sizes,
      srcSetFor(path, imageSizes),
    );
  }

  function preloadLobbyImages(lobby) {
    if (lobby.status === "final_round") {
      const movie =
        lobby.finalists && lobby.finalists[0] && lobby.finalists[0].movie
          ? lobby.finalists[0].movie
          : null;
      preloadImage(movie && movie.backdrop_path, "100vw", backdropSizes);
      return;
    }
    if (
      lobby.status === "finished" &&
      Array.isArray(lobby.winners) &&
      lobby.winners.length === 1
    ) {
      const movie = lobby.winners[0] && lobby.winners[0].movie ? lobby.winners[0].movie : null;
      preloadImage(movie && movie.backdrop_path, "100vw", backdropSizes);
    }
  }

  markDone();
})();
