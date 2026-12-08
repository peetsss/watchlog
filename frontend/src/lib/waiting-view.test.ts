import { describe, expect, it } from "vitest";

import type { LobbyView } from "./adapters";
import { listNames, waitingSentence, waitingView } from "./waiting-view";

function lobby(overrides: Partial<LobbyView> = {}): LobbyView {
  return {
    uuid: "lobby-1",
    type: "group",
    status: "ready",
    stage: "waiting",
    version: 1,
    hostId: "host",
    groupId: "group-1",
    groupName: "Friday Film Club",
    viewerId: "viewer",
    viewerIsHost: false,
    viewerReady: false,
    players: [
      {
        id: "host",
        name: "Alice",
        short: "AL",
        color: "#111111",
        isHost: true,
        isGuest: false,
        isReady: true,
      },
      {
        id: "viewer",
        name: "Bob",
        short: "BO",
        color: "#222222",
        isHost: false,
        isGuest: false,
        isReady: false,
      },
    ],
    playerCount: 2,
    readyCount: 1,
    ...overrides,
  } as LobbyView;
}

describe("waitingSentence", () => {
  it("names one waiting player", () => {
    expect(waitingSentence(["alice"])).toBe("alice is still deciding.");
  });

  it("handles the viewer among several names", () => {
    expect(waitingSentence(["you", "alice", "carol"])).toBe(
      "You, alice and carol are still deciding.",
    );
  });

  it("celebrates everyone being in", () => {
    expect(waitingSentence([])).toBe("Everyone is in. The night can start.");
  });
});

describe("listNames", () => {
  it("joins two and three names", () => {
    expect(listNames([])).toBe("");
    expect(listNames(["alice"])).toBe("alice");
    expect(listNames(["alice", "bob"])).toBe("alice and bob");
    expect(listNames(["alice", "bob", "carol"])).toBe("alice, bob and carol");
  });
});

describe("waitingView", () => {
  it("offers the host a start action with the ready count", () => {
    const view = waitingView(lobby({ viewerIsHost: true, viewerId: "host" }));

    expect(view.primaryKind).toBe("start");
    expect(view.primaryLabel).toBe("Start with 1 ready");
  });

  it("prompts a non-host who is not ready", () => {
    expect(waitingView(lobby()).primaryKind).toBe("ready");
  });

  it("waits on the other players once the viewer is ready", () => {
    const view = waitingView(
      lobby({
        viewerReady: true,
        readyCount: 1,
        players: lobby().players.map((player) => ({ ...player, isReady: player.id === "viewer" })),
      }),
    );

    expect(view.primaryKind).toBe("waiting");
    expect(view.waitingOn).toBe("Alice");
  });

  it("shows the host starting once everyone is ready", () => {
    const view = waitingView(
      lobby({
        viewerReady: true,
        readyCount: 2,
        players: lobby().players.map((p) => ({ ...p, isReady: true })),
      }),
    );

    expect(view.primaryKind).toBe("starting");
    expect(view.hostName).toBe("Alice");
  });
});
