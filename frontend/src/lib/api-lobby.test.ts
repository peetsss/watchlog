import { afterEach, describe, expect, it, vi } from "vitest";

import { lobbySocketUrl } from "./api-lobby";

describe("lobbySocketUrl", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("builds a ws URL from the current host", () => {
    expect(lobbySocketUrl("lobby-1")).toBe("ws://localhost:5173/ws/lobby/lobby-1/");
  });

  it("uses an explicit websocket base and trims the trailing slash", () => {
    vi.stubEnv("VITE_WS_URL", "wss://ws.example/");

    expect(lobbySocketUrl("lobby-1")).toBe("wss://ws.example/ws/lobby/lobby-1/");
  });
});
