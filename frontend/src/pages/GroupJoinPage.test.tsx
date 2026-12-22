import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../lib/api-groups", () => ({
  useGroupInvitePreview: vi.fn(),
  useJoinGroupInvite: vi.fn(),
}));

import { ApiError } from "../lib/api";
import { useGroupInvitePreview, useJoinGroupInvite } from "../lib/api-groups";
import {
  canonicalHref,
  metaContent,
  OLD_DEFAULT_DESCRIPTION,
  resetPageMetadata,
} from "../test/metadata";
import { renderWithProviders } from "../test/render";
import { GroupJoinPage } from "./GroupJoinPage";

const previewMock = vi.mocked(useGroupInvitePreview);
const joinGroupMock = vi.mocked(useJoinGroupInvite);
const joinGroup = vi.fn();

function groupPreview(overrides: Record<string, unknown> = {}) {
  return {
    id: "group-1",
    name: "Friday Film Club",
    description: "A weekly film club.",
    memberCount: 2,
    filmCount: 3,
    isMember: false,
    ...overrides,
  };
}

function renderJoin() {
  return renderWithProviders(
    <Routes>
      <Route path="/join/group/:token" element={<GroupJoinPage />} />
      <Route path="/groups/:id" element={<div>group page</div>} />
      <Route path="/" element={<div>home page</div>} />
    </Routes>,
    { route: "/join/group/opaque-token" },
  );
}

function respondWithPreview(data: ReturnType<typeof groupPreview>) {
  previewMock.mockReturnValue({
    data,
    isPending: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  } as never);
}

function respondWithError(error: ApiError) {
  previewMock.mockReturnValue({
    data: null,
    isPending: false,
    isError: true,
    error,
    refetch: vi.fn(),
  } as never);
}

describe("GroupJoinPage", () => {
  beforeEach(() => {
    resetPageMetadata("/join/group/opaque-token");
    previewMock.mockReset();
    joinGroup.mockReset();
    joinGroupMock.mockReturnValue({ mutateAsync: joinGroup, isPending: false } as never);
  });

  it("shows the expired message for 404/422", async () => {
    respondWithError(new ApiError("missing", "not_found", 404));
    renderJoin();
    expect(await screen.findByText("This invite has expired.")).toBeInTheDocument();
    expect(screen.getByRole("contentinfo")).toHaveTextContent("watchlog");
  });

  it("shows the expired message for a 422", async () => {
    respondWithError(new ApiError("invalid", "unprocessable", 422));
    renderJoin();
    expect(await screen.findByText("This invite has expired.")).toBeInTheDocument();
  });

  it("shows the generic error with retry", async () => {
    respondWithError(new ApiError("API is down", "server_error", 500));
    renderJoin();

    expect(await screen.findByText("The invite didn't load.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("shows the invite heading and footer while the preview is pending", () => {
    previewMock.mockReturnValue({
      data: null,
      isPending: true,
      isError: false,
      error: null,
      refetch: vi.fn(),
    } as never);

    renderJoin();

    const heading = screen.getByRole("heading", { level: 1, name: "You're invited." });
    expect(screen.getByRole("main")).toContainElement(heading);
    expect(screen.getByRole("contentinfo")).toHaveTextContent("watchlog");
  });

  it("titles the invite and keeps the skip link outside main", () => {
    respondWithPreview(groupPreview());

    renderJoin();

    expect(document.title).toBe("Join Friday Film Club · watchlog");
    expect(metaContent("name", "description")).toBeTruthy();
    expect(metaContent("name", "description")).not.toBe(OLD_DEFAULT_DESCRIPTION);
    expect(metaContent("name", "robots")).toBe("noindex");
    expect(metaContent("property", "og:url")).toBeNull();
    expect(canonicalHref()).toBeNull();
    expect(document.body).not.toHaveTextContent("watchlog.app");
    expect(screen.getByRole("contentinfo")).toHaveTextContent("watchlog");
    const main = screen.getByRole("main");
    expect(main).toHaveAttribute("id", "main-content");
    expect(main).not.toContainElement(screen.getByRole("link", { name: "Skip to content" }));
  });

  it("joins the group and opens it", async () => {
    joinGroup.mockResolvedValue({});
    respondWithPreview(groupPreview());
    renderJoin();

    await userEvent.click(screen.getByRole("button", { name: "Join Friday Film Club" }));

    expect(await screen.findByText("group page")).toBeInTheDocument();
    expect(joinGroup).toHaveBeenCalledWith("opaque-token");
  });

  it("opens an existing membership without joining", async () => {
    respondWithPreview(groupPreview({ isMember: true }));
    renderJoin();

    await userEvent.click(screen.getByRole("button", { name: "Open the group" }));

    expect(await screen.findByText("group page")).toBeInTheDocument();
    expect(joinGroup).not.toHaveBeenCalled();
  });
});
