import { describe, expect, it } from "vitest";
import { lobbyState } from "../test/fixtures";
import { lobbyToView } from "./adapters";
import { ApiError } from "./api";
import { roomGate } from "./lobby-session";

const lobby = lobbyToView(lobbyState());

describe("roomGate", () => {
  it("opens when the lobby is loaded", () => {
    expect(roomGate({ lobby, error: null, closed: null })).toEqual({ kind: "open", lobby });
  });

  it.each(["removed", "forbidden", "not_found"] as const)(
    "closes a loaded lobby with reason %s",
    (reason) => {
      expect(roomGate({ lobby, error: null, closed: reason })).toEqual({
        kind: "closed",
        reason,
      });
    },
  );

  it.each([
    [403, "forbidden"],
    [404, "not_found"],
  ] as const)("maps a %s load error to closed/%s", (status, reason) => {
    expect(
      roomGate({ lobby: null, error: new ApiError("failed", "failed", status), closed: null }),
    ).toEqual({
      kind: "closed",
      reason,
    });
  });

  it("keeps a non-HTTP load error as an error gate", () => {
    const error = new Error("network down");

    expect(roomGate({ lobby: null, error, closed: null })).toEqual({ kind: "error", error });
  });

  it.each(["unauthorized", "left"] as const)(
    "shows loading while the %s close reason navigates",
    (reason) => {
      expect(roomGate({ lobby: null, error: null, closed: reason })).toEqual({ kind: "loading" });
    },
  );

  it("shows loading before the first result", () => {
    expect(roomGate({ lobby: null, error: null, closed: null })).toEqual({ kind: "loading" });
  });

  it("keeps a loaded lobby open even if a refetch failed", () => {
    expect(roomGate({ lobby, error: new Error("refetch failed"), closed: null })).toEqual({
      kind: "open",
      lobby,
    });
  });
});
