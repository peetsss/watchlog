import { describe, expect, it } from "vitest";
import { LobbySocket, type LobbySocketEvent } from "./lobby-socket";

type CloseEventLike = { code: number };

class FakeSocket {
  readyState = 0;
  sent: string[] = [];
  closed: { code?: number; reason?: string } | null = null;
  onopen: (() => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onclose: ((event: CloseEventLike) => void) | null = null;

  open(): void {
    this.readyState = 1;
    this.onopen?.();
  }

  send(data: string): void {
    this.sent.push(data);
  }

  close(code?: number, reason?: string): void {
    this.readyState = 3;
    this.closed = { code, reason };
  }

  message(payload: unknown): void {
    this.onmessage?.({ data: JSON.stringify(payload) } as MessageEvent);
  }

  rawMessage(data: string): void {
    this.onmessage?.({ data } as MessageEvent);
  }

  serverClose(code: number): void {
    this.readyState = 3;
    this.onclose?.({ code });
  }
}

function socketHarness() {
  const sockets: FakeSocket[] = [];
  const events: LobbySocketEvent[] = [];
  let scheduled: { handler: () => void; delay: number } | null = null;
  const socket = new LobbySocket("lobby-1", (event) => events.push(event), {
    createSocket: () => {
      const next = new FakeSocket();
      sockets.push(next);
      return next as unknown as WebSocket;
    },
    random: () => 0,
    setTimeout: (handler, delay) => {
      scheduled = { handler, delay };
      return 1;
    },
    clearTimeout: () => {
      scheduled = null;
    },
  });
  return {
    socket,
    sockets,
    events,
    current: () => sockets.at(-1) as FakeSocket,
    scheduled: () => scheduled,
  };
}

describe("LobbySocket", () => {
  it("opens, sends actions and reports connection state", () => {
    const { socket, events, current } = socketHarness();

    socket.connect();
    current().open();

    expect(events).toEqual([
      { type: "connection", state: "connecting" },
      { type: "connection", state: "open" },
    ]);
    expect(socket.isOpen).toBe(true);
    expect(socket.send("ready")).toBe(true);
    expect(current().sent).toEqual([JSON.stringify({ action: "ready" })]);
  });

  it("parses state, error, removal, leave and restart messages", () => {
    const { socket, events, current } = socketHarness();
    socket.connect();

    current().message({ type: "lobby.state", lobby: { uuid: "lobby-1" } });
    current().message({ type: "lobby.error", message: "Nope" });
    current().message({ type: "lobby.removed" });
    current().message({ type: "lobby.left" });
    current().message({ type: "lobby.restarted", new_lobby_uuid: "lobby-2" });
    current().rawMessage("not json");

    expect(events).toEqual([
      { type: "connection", state: "connecting" },
      { type: "state", lobby: { uuid: "lobby-1" } },
      { type: "error", message: "Nope" },
      { type: "removed" },
      { type: "left" },
      { type: "restarted", newLobbyId: "lobby-2" },
    ]);
  });

  it.each([
    [4401, "unauthorized"],
    [4403, "forbidden"],
    [4404, "not_found"],
    [4000, "left"],
  ] as const)("maps close code %s to %s", (code, reason) => {
    const { socket, events, current } = socketHarness();
    socket.connect();

    current().serverClose(code);

    expect(events.at(-1)).toEqual({ type: "closed", reason });
  });

  it("treats a 4001 close as missing only when no restart message arrived", () => {
    const missing = socketHarness();
    missing.socket.connect();
    missing.current().serverClose(4001);
    expect(missing.events.at(-1)).toEqual({ type: "closed", reason: "not_found" });

    const restarted = socketHarness();
    restarted.socket.connect();
    restarted.current().message({ type: "lobby.restarted", new_lobby_uuid: "lobby-2" });
    restarted.current().serverClose(4001);
    expect(restarted.events).toContainEqual({
      type: "restarted",
      newLobbyId: "lobby-2",
    });
    expect(restarted.events.some((event) => event.type === "closed")).toBe(false);
  });

  it("reconnects after an unknown close with backoff", () => {
    const { socket, sockets, scheduled, current } = socketHarness();
    socket.connect();
    current().serverClose(1006);

    expect(scheduled()?.delay).toBe(450);
    scheduled()?.handler();
    expect(sockets).toHaveLength(2);
  });

  it("closes without reporting an offline event", () => {
    const { socket, events, current } = socketHarness();
    socket.connect();

    socket.close();

    expect(events).toEqual([{ type: "connection", state: "connecting" }]);
    expect(current().closed).toEqual({ code: 1000, reason: "leaving" });
    expect(current().onclose).toBeNull();
  });

  it("returns false when sending before the socket opens", () => {
    const { socket } = socketHarness();
    socket.connect();

    expect(socket.isOpen).toBe(false);
    expect(socket.send("ready")).toBe(false);
  });
});
