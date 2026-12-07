import { describe, expect, it } from "vitest";
import type { LobbyPreviewView } from "./adapters";
import type { HomeActiveLobbyView } from "./model/home";
import { activeNightCopy, joinStatusLabel, lobbyStatusLabel, nightAction } from "./night-view";

function preview(overrides: Partial<LobbyPreviewView> = {}): LobbyPreviewView {
  return {
    uuid: "lobby-1",
    type: "group",
    status: "ready",
    groupId: "group-1",
    groupName: "Friday Film Club",
    hostUsername: "alice",
    playerCount: 2,
    canJoin: true,
    isParticipant: false,
    isGroupMember: true,
    ...overrides,
  };
}

function active(overrides: Partial<HomeActiveLobbyView> = {}): HomeActiveLobbyView {
  return {
    uuid: "lobby-1",
    type: "group",
    status: "ready",
    groupName: "Friday Film Club",
    hostUsername: "alice",
    playerCount: 2,
    currentMovieTitle: null,
    ...overrides,
  };
}

describe("nightAction", () => {
  it("starts when there is no active room", () => {
    expect(nightAction(null)).toEqual({ kind: "start", label: "Start a night", disabled: false });
  });

  it("reopens a room the viewer is in", () => {
    expect(nightAction(preview({ isParticipant: true }))).toEqual({
      kind: "reopen",
      label: "Reopen the night",
      disabled: false,
    });
  });

  it("joins a room the viewer can join", () => {
    expect(nightAction(preview({ canJoin: true }))).toEqual({
      kind: "join",
      label: "Join the night",
      disabled: false,
    });
  });

  it("blocks a room that is already in progress", () => {
    expect(nightAction(preview({ canJoin: false }))).toEqual({
      kind: "blocked",
      label: "Night in progress",
      disabled: true,
    });
  });
});

describe("status labels", () => {
  it("labels the shell and join statuses", () => {
    expect(lobbyStatusLabel("ready")).toBe("Waiting room");
    expect(lobbyStatusLabel("playing")).toBe("Voting");
    expect(lobbyStatusLabel("final_round")).toBe("Final round");
    expect(lobbyStatusLabel("finished")).toBe("Finished");
    expect(joinStatusLabel("ready")).toBe("Waiting to start");
    expect(joinStatusLabel("playing")).toBe("In progress");
  });
});

describe("activeNightCopy", () => {
  it("describes a waiting room", () => {
    expect(activeNightCopy(active())).toEqual({
      headline: "The room is filling up.",
      body: "2 in the room. Ready up and the host can start.",
      stage: "Waiting room",
    });
  });

  it("describes the current movie", () => {
    expect(activeNightCopy(active({ status: "playing", currentMovieTitle: "Dune" }))).toEqual({
      headline: "Dune is on the table.",
      body: "2 in the room. Everyone votes before the reveal.",
      stage: "Voting",
    });
    expect(activeNightCopy(active({ status: "playing" })).headline).toBe(
      "One movie is on the table.",
    );
  });

  it("describes the final round", () => {
    expect(activeNightCopy(active({ status: "final_round" })).stage).toBe("Final round");
  });
});
