import { type ComponentType, type LazyExoticComponent, lazy } from "react";
import { loadAppShell, loadHubPage } from "./prefetch";

export const ROUTE_LOADERS = {
  AppShell: loadAppShell,
  HubPage: loadHubPage,
  LandingPage: () => import("../pages/LandingPage"),
  GroupsPage: () => import("../pages/GroupsPage"),
  GroupPage: () => import("../pages/group/GroupPage"),
  ListPage: () => import("../pages/ListPage"),
  SearchPage: () => import("../pages/SearchPage"),
  AccountPage: () => import("../pages/AccountPage"),
  LobbyPage: () => import("../pages/lobby/LobbyPage"),
  GroupJoinPage: () => import("../pages/GroupJoinPage"),
  JoinPage: () => import("../pages/JoinPage"),
  AuthPage: () => import("../pages/AuthPage"),
  GuestStartPage: () => import("../pages/GuestStartPage"),
  LegalPage: () => import("../pages/LegalPage"),
  EmailAuthPages: () => import("../pages/EmailAuthPages"),
} as const;

export type RouteChunk = keyof typeof ROUTE_LOADERS;

type RouteModule<Chunk extends RouteChunk> = Awaited<ReturnType<(typeof ROUTE_LOADERS)[Chunk]>>;
type ComponentExportName<Chunk extends RouteChunk> = {
  [Name in keyof RouteModule<Chunk>]: RouteModule<Chunk>[Name] extends ComponentType<infer _Props>
    ? Name
    : never;
}[keyof RouteModule<Chunk>];
type ComponentExport<Chunk extends RouteChunk, Name extends keyof RouteModule<Chunk>> =
  RouteModule<Chunk>[Name] extends ComponentType<infer Props> ? ComponentType<Props> : never;

function lazyRoute<Chunk extends RouteChunk, Name extends ComponentExportName<Chunk>>(
  chunk: Chunk,
  exportName: Name,
): LazyExoticComponent<ComponentExport<Chunk, Name>> {
  return lazy(() =>
    ROUTE_LOADERS[chunk]().then((loaded) => {
      const module = loaded as RouteModule<Chunk>;
      return {
        default: module[exportName as keyof RouteModule<Chunk>] as ComponentExport<Chunk, Name>,
      };
    }),
  ) as LazyExoticComponent<ComponentExport<Chunk, Name>>;
}

export const ROUTE_COMPONENTS = {
  AppShell: lazyRoute("AppShell", "AppShell"),
  HubPage: lazyRoute("HubPage", "HubPage"),
  LandingPage: lazyRoute("LandingPage", "LandingPage"),
  GroupsPage: lazyRoute("GroupsPage", "GroupsPage"),
  GroupPage: lazyRoute("GroupPage", "GroupPage"),
  ListPage: lazyRoute("ListPage", "ListPage"),
  SearchPage: lazyRoute("SearchPage", "SearchPage"),
  AccountPage: lazyRoute("AccountPage", "AccountPage"),
  LobbyPage: lazyRoute("LobbyPage", "LobbyPage"),
  GroupJoinPage: lazyRoute("GroupJoinPage", "GroupJoinPage"),
  JoinPage: lazyRoute("JoinPage", "JoinPage"),
  AuthPage: lazyRoute("AuthPage", "AuthPage"),
  GuestStartPage: lazyRoute("GuestStartPage", "GuestStartPage"),
  AboutPage: lazyRoute("LegalPage", "AboutPage"),
  PrivacyPage: lazyRoute("LegalPage", "PrivacyPage"),
  TermsPage: lazyRoute("LegalPage", "TermsPage"),
  ForgotPasswordPage: lazyRoute("EmailAuthPages", "ForgotPasswordPage"),
  ResetPasswordPage: lazyRoute("EmailAuthPages", "ResetPasswordPage"),
  VerifyEmailPage: lazyRoute("EmailAuthPages", "VerifyEmailPage"),
} as const;
