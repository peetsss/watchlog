import type { Location } from "react-router-dom";

import { authPath } from "./redirect";

export type SessionStatus = "loading" | "member" | "guest" | "anonymous" | "error";

export type SessionGateVariant = "entry" | "member" | "player";

export type SessionGateDecision =
  | { kind: "loading"; label?: string }
  | { kind: "error" }
  | { kind: "landing" }
  | { kind: "redirect"; to: string }
  | { kind: "content" };

type GateLocation = Pick<Location, "pathname" | "search">;

export function sessionGate(
  status: SessionStatus,
  signingOut: boolean,
  location: GateLocation,
  variant: SessionGateVariant,
): SessionGateDecision {
  if (status === "loading") return { kind: "loading" };
  if (status === "error") return { kind: "error" };

  if (variant === "entry") {
    if (location.pathname === "/" && signingOut) {
      return { kind: "loading", label: "Signing out…" };
    }
    if (status === "member") return { kind: "content" };
    if (location.pathname === "/") return { kind: "landing" };
  }

  if (variant !== "player" && status === "guest") {
    return { kind: "redirect", to: "/start" };
  }

  if (status === "anonymous") {
    return {
      kind: "redirect",
      to: authPath(location.pathname, location.search, signingOut),
    };
  }

  return { kind: "content" };
}
