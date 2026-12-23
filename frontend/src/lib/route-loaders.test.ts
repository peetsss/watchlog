import { describe, expect, it } from "vitest";
import { homeChunksForSession, routeChunksFor } from "./app-routes";
import { ROUTE_COMPONENTS, ROUTE_LOADERS, type RouteChunk } from "./route-loaders";
import spaRouteCases from "./spa-route-cases.json";

const COMPONENT_EXPORTS = {
  AppShell: ["AppShell"],
  HubPage: ["HubPage"],
  LandingPage: ["LandingPage"],
  GroupsPage: ["GroupsPage"],
  GroupPage: ["GroupPage"],
  ListPage: ["ListPage"],
  SearchPage: ["SearchPage"],
  AccountPage: ["AccountPage"],
  LobbyPage: ["LobbyPage"],
  GroupJoinPage: ["GroupJoinPage"],
  JoinPage: ["JoinPage"],
  AuthPage: ["AuthPage"],
  GuestStartPage: ["GuestStartPage"],
  LegalPage: ["AboutPage", "PrivacyPage", "TermsPage"],
  EmailAuthPages: ["ForgotPasswordPage", "ResetPasswordPage", "VerifyEmailPage"],
} as const satisfies Record<RouteChunk, readonly string[]>;

describe("route loaders", () => {
  it("provides a shared loader for every chunk referenced by the route table", () => {
    const chunks = new Set([
      ...spaRouteCases.known_routes.flatMap((path) => routeChunksFor(path)),
      ...homeChunksForSession("member"),
      ...homeChunksForSession("anonymous"),
    ]);
    expect(chunks.size).toBeGreaterThan(0);
    for (const chunk of chunks) {
      expect(ROUTE_LOADERS[chunk], chunk).toBeTypeOf("function");
    }
  });

  it("creates every lazy route component from its chunk loader export", async () => {
    const expectedComponents = Object.values(COMPONENT_EXPORTS).flat();
    expect(Object.keys(ROUTE_COMPONENTS).sort()).toEqual([...expectedComponents].sort());

    for (const [chunk, exportNames] of Object.entries(COMPONENT_EXPORTS)) {
      const module = await ROUTE_LOADERS[chunk as RouteChunk]();
      for (const exportName of exportNames) {
        expect(module[exportName as keyof typeof module], `${chunk}.${exportName}`).toBeTypeOf(
          "function",
        );
        expect(
          ROUTE_COMPONENTS[exportName as keyof typeof ROUTE_COMPONENTS],
          exportName,
        ).toBeDefined();
      }
    }
  });
});
