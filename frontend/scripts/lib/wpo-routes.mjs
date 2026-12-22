export function buildWpoRoutes(fixtures) {
  return [
    { key: "verify-email", path: "/verify-email", selector: ".auth-page" },
    { key: "account", path: "/account", selector: ".account-page" },
    { key: "auth", path: "/auth", selector: ".auth-page", anonymous: true },
    { key: "about", path: "/about", selector: ".legal-page", anonymous: true },
    {
      key: "lobby-playing",
      path: `/lobby/${fixtures.playingId}`,
      selector: ".reel-poster",
    },
    { key: "lobby-final", path: `/lobby/${fixtures.finalId}`, selector: ".premiere-final" },
    {
      key: "lobby-winner",
      path: `/lobby/${fixtures.winnerId}`,
      selector: ".premiere-winner",
    },
    {
      key: "lobby-waiting",
      path: `/lobby/${fixtures.waitingId}`,
      selector: ".waiting-room",
      fps: true,
    },
    { key: "home", path: "/", selector: ".hub-page", fps: true },
    { key: "group", path: `/groups/${fixtures.groupId}`, selector: ".group-page" },
  ];
}

export function desktopWpoRoutes(routes) {
  return routes.filter((route) => ["home", "group", "lobby-waiting"].includes(route.key));
}
