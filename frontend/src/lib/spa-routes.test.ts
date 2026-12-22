import { describe, expect, it } from "vitest";
import spaRouteCases from "./spa-route-cases.json";
import { isLobbyPath, isSpaRoute, lobbyIdFromPath, spaShellStatus } from "./spa-routes";

const SPA_ROUTES = spaRouteCases.known_routes.filter((path) => path !== "/");

describe("isSpaRoute", () => {
  it.each(SPA_ROUTES)("matches the backend allowlist for %s", (path) => {
    expect(isSpaRoute(path)).toBe(true);
    expect(isSpaRoute(path.replace(/^\/+/, ""))).toBe(true);
    expect(isSpaRoute(`/${path}`)).toBe(false);
    expect(isSpaRoute(`${path}/`)).toBe(true);
  });

  it.each(spaRouteCases.missing_routes)(
    "rejects paths outside the backend allowlist for %s",
    (path) => {
      expect(isSpaRoute(path)).toBe(false);
      expect(isSpaRoute(`/${path}`)).toBe(false);
    },
  );

  it.each(spaRouteCases.double_leading_slash_routes)(
    "rejects double-leading-slash path %s",
    (path) => {
      expect(isSpaRoute(path)).toBe(false);
      expect(isLobbyPath(path)).toBe(false);
      expect(lobbyIdFromPath(path)).toBeNull();
      expect(spaShellStatus(path)).toBe(404);
    },
  );

  it("keeps malformed percent paths matching a raw route segment", () => {
    expect(isSpaRoute("/lobby/%E0%A4%A")).toBe(true);
  });

  it("returns 200 only for the exact root or allowed SPA routes", () => {
    expect(spaShellStatus("/")).toBe(200);
    expect(spaShellStatus("/about")).toBe(200);
    expect(spaShellStatus("//")).toBe(404);
    expect(spaShellStatus("///")).toBe(404);
    expect(spaShellStatus("/not-a-page")).toBe(404);
  });
});
