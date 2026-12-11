import type { LobbyView } from "./adapters";

export type WaitingPrimaryKind = "start" | "ready" | "waiting" | "starting";

export type WaitingView = {
  isHost: boolean;
  meReady: boolean;
  allReady: boolean;
  readyCount: number;
  playerCount: number;
  waitingNames: string[];
  waitingOn: string;
  waitingSentence: string;
  hostName: string;
  primaryKind: WaitingPrimaryKind;
  primaryLabel: string;
};

export function listNames(names: string[]): string {
  if (names.length <= 1) return names[0] ?? "";
  if (names.length === 2) return `${names[0]} and ${names[1]}`;
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

export function waitingSentence(names: string[]): string {
  if (!names.length) return "Everyone is in. The night can start.";
  if (names.length === 1) {
    return names[0] === "you" ? "You're still deciding." : `${names[0]} is still deciding.`;
  }
  if (names.includes("you")) {
    const others = names.filter((name) => name !== "you");
    return `You, ${listNames(others)} are still deciding.`;
  }
  return `${listNames(names)} are still deciding.`;
}

export function waitingView(lobby: LobbyView): WaitingView {
  const isHost = lobby.viewerIsHost;
  const meReady = lobby.viewerReady;
  const allReady = lobby.readyCount === lobby.playerCount;
  const waitingNames = lobby.players
    .filter((player) => !player.isReady)
    .map((player) => (player.id === lobby.viewerId ? "you" : player.name.split(" ")[0]));
  const hostName = lobby.players.find((player) => player.isHost)?.name.split(" ")[0] ?? "The host";
  const primaryKind: WaitingPrimaryKind = isHost
    ? "start"
    : !meReady
      ? "ready"
      : !allReady
        ? "waiting"
        : "starting";
  const primaryLabel =
    primaryKind === "start"
      ? allReady
        ? "Start the night"
        : `Start with ${Math.max(1, lobby.readyCount)} ready`
      : "";

  return {
    isHost,
    meReady,
    allReady,
    readyCount: lobby.readyCount,
    playerCount: lobby.playerCount,
    waitingNames,
    waitingOn: listNames(waitingNames),
    waitingSentence: waitingSentence(waitingNames),
    hostName,
    primaryKind,
    primaryLabel,
  };
}
