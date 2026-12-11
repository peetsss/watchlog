import type { LobbyView } from "./adapters";
import { ApiError } from "./api";
import type { LobbyCloseReason } from "./lobby-socket";

export type RoomClosedReason = "removed" | "forbidden" | "not_found";

export type RoomGate =
  | { kind: "loading" }
  | { kind: "open"; lobby: LobbyView }
  | { kind: "closed"; reason: RoomClosedReason }
  | { kind: "error"; error: Error };

type RoomState = {
  lobby: LobbyView | null;
  error: Error | null;
  closed: LobbyCloseReason | null;
};

export const CLOSED_ROOM_COPY: Record<RoomClosedReason, { title: string; body: string }> = {
  removed: {
    title: "You're out of the room.",
    body: "Everyone who wasn't ready was removed when the host started. The next one is still yours.",
  },
  forbidden: {
    title: "This room is private.",
    body: "Group rooms are only open to their members. Ask the host for a group invite.",
  },
  not_found: {
    title: "This room has closed.",
    body: "The link may have expired, or the night already ended. The next one is never far away.",
  },
};

function closedReason(reason: LobbyCloseReason | null): RoomClosedReason | null {
  if (reason === "removed" || reason === "forbidden" || reason === "not_found") return reason;
  return null;
}

export function roomGate({ lobby, error, closed }: RoomState): RoomGate {
  if (lobby) {
    const reason = closedReason(closed);
    return reason ? { kind: "closed", reason } : { kind: "open", lobby };
  }
  const reason = closedReason(closed);
  if (reason) return { kind: "closed", reason };
  if (error instanceof ApiError && error.status === 403) {
    return { kind: "closed", reason: "forbidden" };
  }
  if (error instanceof ApiError && error.status === 404) {
    return { kind: "closed", reason: "not_found" };
  }
  if (error) return { kind: "error", error };
  return { kind: "loading" };
}
