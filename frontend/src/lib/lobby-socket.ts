import { lobbySocketUrl } from "./api-lobby";
import type { components } from "./api-types";

export type LobbyConnection = "connecting" | "open" | "offline";
export type LobbyCloseReason = "unauthorized" | "removed" | "forbidden" | "not_found" | "left";

type LobbyState = components["schemas"]["LobbyState"];

export type LobbySocketEvent =
  | { type: "connection"; state: LobbyConnection }
  | { type: "state"; lobby: LobbyState }
  | { type: "error"; message: string }
  | { type: "removed" }
  | { type: "left" }
  | { type: "restarted"; newLobbyId: string }
  | { type: "closed"; reason: LobbyCloseReason };

type SocketFactory = (url: string) => WebSocket;
type Timer = (handler: () => void, delay: number) => number;

export type LobbySocketOptions = {
  createSocket?: SocketFactory;
  random?: () => number;
  setTimeout?: Timer;
  clearTimeout?: (timer: number) => void;
};

export class LobbySocket {
  private socket: WebSocket | null = null;
  private stopped = false;
  private attempts = 0;
  private retryTimer: number | undefined;
  private restarted = false;
  private readonly createSocket: SocketFactory;
  private readonly random: () => number;
  private readonly schedule: Timer;
  private readonly cancel: (timer: number) => void;

  constructor(
    private readonly lobbyId: string,
    private readonly onEvent: (event: LobbySocketEvent) => void,
    options: LobbySocketOptions = {},
  ) {
    this.createSocket = options.createSocket ?? ((url) => new WebSocket(url));
    this.random = options.random ?? Math.random;
    this.schedule = options.setTimeout ?? ((handler, delay) => window.setTimeout(handler, delay));
    this.cancel = options.clearTimeout ?? ((timer) => window.clearTimeout(timer));
  }

  get isOpen(): boolean {
    return this.socket?.readyState === WebSocket.OPEN;
  }

  connect(): void {
    if (this.stopped) return;
    this.onEvent({ type: "connection", state: "connecting" });
    const socket = this.createSocket(lobbySocketUrl(this.lobbyId));
    this.socket = socket;

    socket.onopen = () => {
      if (this.stopped) return;
      this.attempts = 0;
      this.onEvent({ type: "connection", state: "open" });
    };

    socket.onmessage = (event) => {
      if (this.stopped) return;
      let message: unknown;
      try {
        message = JSON.parse(String(event.data));
      } catch {
        return;
      }
      if (!message || typeof message !== "object") return;
      const payload = message as {
        type?: string;
        lobby?: LobbyState;
        message?: string;
        new_lobby_uuid?: string;
      };
      if (payload.type === "lobby.state" && payload.lobby) {
        this.onEvent({ type: "state", lobby: payload.lobby });
        return;
      }
      if (payload.type === "lobby.error") {
        this.onEvent({
          type: "error",
          message: payload.message ?? "The room rejected that action.",
        });
        return;
      }
      if (payload.type === "lobby.removed") {
        this.onEvent({ type: "removed" });
        return;
      }
      if (payload.type === "lobby.left") {
        this.onEvent({ type: "left" });
        return;
      }
      if (payload.type === "lobby.restarted" && payload.new_lobby_uuid) {
        this.restarted = true;
        this.onEvent({ type: "restarted", newLobbyId: payload.new_lobby_uuid });
      }
    };

    socket.onclose = (event) => {
      if (this.stopped) return;
      this.socket = null;
      this.onEvent({ type: "connection", state: "offline" });
      if (event.code === 4401) {
        this.onEvent({ type: "closed", reason: "unauthorized" });
        return;
      }
      if (event.code === 4403) {
        this.onEvent({ type: "closed", reason: "forbidden" });
        return;
      }
      if (event.code === 4404) {
        this.onEvent({ type: "closed", reason: "not_found" });
        return;
      }
      if (event.code === 4000) {
        this.onEvent({ type: "closed", reason: "left" });
        return;
      }
      if (event.code === 4001) {
        if (!this.restarted) this.onEvent({ type: "closed", reason: "not_found" });
        return;
      }
      this.attempts += 1;
      const delay = Math.min(10_000, 450 * 2 ** (this.attempts - 1)) + this.random() * 300;
      this.retryTimer = this.schedule(() => this.connect(), delay);
    };
  }

  send(action: string, payload: object = {}): boolean {
    if (!this.socket || !this.isOpen) return false;
    try {
      this.socket.send(JSON.stringify({ action, ...payload }));
      return true;
    } catch {
      return false;
    }
  }

  close(): void {
    this.stopped = true;
    if (this.retryTimer !== undefined) {
      this.cancel(this.retryTimer);
      this.retryTimer = undefined;
    }
    const socket = this.socket;
    this.socket = null;
    if (socket) {
      socket.onclose = null;
      socket.close(1000, "leaving");
    }
  }
}
