import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./api")>();
  return {
    ...actual,
    api: {
      GET: vi.fn(),
      POST: vi.fn(),
    },
  };
});

import { api } from "./api";
import { getGroupInviteLink } from "./api-groups";

const post = vi.mocked(api.POST);

describe("getGroupInviteLink", () => {
  beforeEach(() => {
    post.mockReset();
  });

  it("keeps the local path on the current origin and drops query/hash", async () => {
    post.mockResolvedValue({
      data: {
        invite_link: "https://api.example/join/group/opaque-token?from=email#top",
      },
      response: new Response(null, { status: 200 }),
    } as never);

    await expect(getGroupInviteLink("group-1")).resolves.toBe(
      "http://localhost:5173/join/group/opaque-token",
    );
    expect(post).toHaveBeenCalledWith("/api/groups/{group_id}/invite", {
      params: { path: { group_id: "group-1" } },
    });
  });
});
