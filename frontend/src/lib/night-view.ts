import type { LobbyPreviewView } from "./adapters";
import type { HomeActiveLobbyView } from "./model/home";

export type NightActionKind = "start" | "reopen" | "join" | "blocked";

export type NightAction = {
  kind: NightActionKind;
  label: string;
  disabled: boolean;
};

export function nightAction(active: LobbyPreviewView | null): NightAction {
  if (!active) return { kind: "start", label: "Start a night", disabled: false };
  if (active.isParticipant) return { kind: "reopen", label: "Reopen the night", disabled: false };
  if (active.canJoin) return { kind: "join", label: "Join the night", disabled: false };
  return { kind: "blocked", label: "Night in progress", disabled: true };
}

export function lobbyStatusLabel(status: string): string {
  if (status === "ready") return "Waiting room";
  if (status === "playing") return "Voting";
  if (status === "final_round") return "Final round";
  return "Finished";
}

export function joinStatusLabel(status: string): string {
  if (status === "ready") return "Waiting to start";
  if (status === "playing") return "In progress";
  if (status === "final_round") return "Final round";
  return "Finished";
}

export function activeNightCopy(active: HomeActiveLobbyView): {
  headline: string;
  body: string;
  stage: string;
} {
  if (active.status === "ready") {
    return {
      headline: "The room is filling up.",
      body: `${active.playerCount} in the room. Ready up and the host can start.`,
      stage: "Waiting room",
    };
  }
  if (active.status === "playing") {
    return {
      headline: active.currentMovieTitle
        ? `${active.currentMovieTitle} is on the table.`
        : "One movie is on the table.",
      body: `${active.playerCount} in the room. Everyone votes before the reveal.`,
      stage: "Voting",
    };
  }
  return {
    headline: "The shortlist is ready.",
    body: `${active.playerCount} in the room. One pick each; picks stay hidden.`,
    stage: "Final round",
  };
}
