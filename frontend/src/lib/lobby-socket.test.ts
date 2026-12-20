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

function socketHarness(random = () => 0) {
  const sockets: FakeSocket[] = [];
  const urls: string[] = [];
  const events: LobbySocketEvent[] = [];
  const scheduled: Array<{ handler: () => void; delay: number }> = [];
  const socket = new LobbySocket("lobby-1", (event) => events.push(event), {
    createSocket: (url) => {
      urls.push(url);
      const next = new FakeSocket();
      sockets.push(next);
      return next as unknown as WebSocket;
    },
    random,
    setTimeout: (handler, delay) => {
      scheduled.push({ handler, delay });
      return scheduled.length;
    },
    clearTimeout: () => undefined,
  });
  return {
    socket,
    sockets,
    urls,
    events,
    scheduled,
    current: () => sockets.at(-1) as FakeSocket,
  };
}

describe("LobbySocket", () => {
  it("opens, sends actions and reports connection state", () => {
    const { socket, events, current, urls } = socketHarness();

    socket.connect();
    current().open();

    expect(urls).toEqual(["ws://localhost:5173/ws/lobby/lobby-1/"]);
    expect(events).toEqual([
      { type: "connection", state: "connecting" },
      { type: "connection", state: "open" },
    ]);
    expect(socket.isOpen).toBe(true);
    expect(socket.send("ready")).toBe(true);
    expect(current().sent).toEqual([JSON.stringify({ action: "ready" })]);
  });

  it("merges an action payload into the frame", () => {
    const { socket, current } = socketHarness();
    socket.connect();
    current().open();

    expect(socket.send("vote", { movie_id: 7, choice: "interested" })).toBe(true);
    expect(current().sent).toEqual([
      JSON.stringify({ action: "vote", movie_id: 7, choice: "interested" }),
    ]);
  });

  it("carries taste switch flags in the action frame", () => {
    const { socket, current } = socketHarness();
    socket.connect();
    current().open();

    expect(socket.send("taste", { use_group_taste: false, use_member_taste: false })).toBe(true);
    expect(current().sent).toEqual([
      JSON.stringify({
        action: "taste",
        use_group_taste: false,
        use_member_taste: false,
      }),
    ]);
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
  ] as const)("maps close code %s to %s without reconnecting", (code, reason) => {
    const { socket, events, current, scheduled } = socketHarness();
    socket.connect();

    current().serverClose(code);

    expect(events).toEqual([
      { type: "connection", state: "connecting" },
      { type: "connection", state: "offline" },
      { type: "closed", reason },
    ]);
    expect(scheduled).toHaveLength(0);
  });

  it("treats a 4001 close as missing only when no restart message arrived", () => {
    const missing = socketHarness();
    missing.socket.connect();
    missing.current().serverClose(4001);
    expect(missing.events.at(-1)).toEqual({ type: "closed", reason: "not_found" });
    expect(missing.scheduled).toHaveLength(0);

    const restarted = socketHarness();
    restarted.socket.connect();
    restarted.current().message({ type: "lobby.restarted", new_lobby_uuid: "lobby-2" });
    restarted.current().serverClose(4001);
    expect(restarted.events).toContainEqual({
      type: "restarted",
      newLobbyId: "lobby-2",
    });
    expect(restarted.events.some((event) => event.type === "closed")).toBe(false);
    expect(restarted.scheduled).toHaveLength(0);
  });

  it("backs off exponentially with jitter and resets after opening", () => {
    const { socket, current, scheduled } = socketHarness();
    socket.connect();

    current().serverClose(1006);
    expect(scheduled[0]?.delay).toBe(450);
    scheduled[0]?.handler();
    current().serverClose(1006);
    expect(scheduled[1]?.delay).toBe(900);
    scheduled[1]?.handler();
    current().serverClose(1006);
    expect(scheduled[2]?.delay).toBe(1800);

    const jittered = socketHarness(() => 0.5);
    jittered.socket.connect();
    jittered.current().serverClose(1006);
    expect(jittered.scheduled[0]?.delay).toBe(600);

    const reset = socketHarness();
    reset.socket.connect();
    reset.current().serverClose(1006);
    expect(reset.scheduled[0]?.delay).toBe(450);
    reset.scheduled[0]?.handler();
    reset.current().open();
    reset.current().serverClose(1006);
    expect(reset.scheduled[1]?.delay).toBe(450);
  });

  it("cancels a pending retry when closed", () => {
    const { socket, sockets, events, current, scheduled } = socketHarness();
    socket.connect();
    current().serverClose(1006);
    const retry = scheduled[0]?.handler;

    socket.close();
    retry?.();

    expect(sockets).toHaveLength(1);
    expect(events).toEqual([
      { type: "connection", state: "connecting" },
      { type: "connection", state: "offline" },
    ]);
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
