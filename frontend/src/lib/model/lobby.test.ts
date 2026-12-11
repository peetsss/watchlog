import { describe, expect, it } from "vitest";
import { VOTE_FROM_API, VOTE_TO_API } from "./lobby";

describe("lobby vote mapping", () => {
  it("maps wire votes to view votes and back", () => {
    expect(VOTE_FROM_API.interested).toBe("in");
    expect(VOTE_FROM_API.watched).toBe("seen");
    expect(VOTE_FROM_API.not_interested).toBe("out");
    expect(VOTE_TO_API.in).toBe("interested");
    expect(VOTE_TO_API.seen).toBe("watched");
    expect(VOTE_TO_API.out).toBe("not_interested");
  });
});
