(() => {
  const markDone = () => {
    window.__watchlogBootDone = true;
  };
  if (window.__watchlogBootSuperseded) {
    markDone();
    return;
  }
  const locationPath = () => {
    try {
      return decodeURIComponent(window.location.pathname)
        .replace(/^\//, "")
        .replace(/\/+$/, "");
    } catch {
      return null;
    }
  };
  const path = locationPath();
  if (path === null) {
    markDone();
    return;
  }
  const match = /^lobby\/([^/]+)$/.exec(path);
  if (!match) {
    markDone();
    return;
  }
  const lobbyId = match[1];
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
      if (lobby && locationPath() === path) preloadLobbyImages(lobby);
      return lobby;
    });
  });

  boot.ready = Promise.all([sessionReady, lobbyReady]).then(() => boot);

  const TMDB_IMAGE_URL = /^(https?:\/\/image\.tmdb\.org\/t\/p\/)([^/]+)(\/.+)$/;

  function sizedImage(url, size) {
    if (!url) return null;
    const imageMatch = TMDB_IMAGE_URL.exec(url);
    if (!imageMatch) return url;
    return `${imageMatch[1]}${size}${imageMatch[3]}`;
  }

  function srcSetFor(url, sizes) {
    if (!url || !/^https?:\/\/image\.tmdb\.org\/t\/p\//.test(url) || !sizes.length) return "";
    return sizes
      .map((size) => `${sizedImage(url, size)} ${Number(size.slice(1))}w`)
      .join(", ");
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
    addPreload(sizedImage(path, imageSizes[imageSizes.length - 1]), sizes, srcSetFor(path, imageSizes));
  }

  function preloadLobbyImages(lobby) {
    if (lobby.status === "final_round") {
      const movie =
        lobby.finalists && lobby.finalists[0] && lobby.finalists[0].movie
          ? lobby.finalists[0].movie
          : null;
      preloadImage(movie && movie.backdrop_path, "100vw", ["w780", "w1280"]);
      return;
    }
    if (lobby.status === "finished" && lobby.winner) {
      preloadImage(lobby.winner.backdrop_path, "100vw", ["w780", "w1280"]);
    }
  }

  markDone();
})();
