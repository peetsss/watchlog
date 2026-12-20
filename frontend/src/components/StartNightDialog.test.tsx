import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../lib/api-groups", () => ({
  useGroupList: vi.fn(),
}));

vi.mock("../lib/api-lobby", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/api-lobby")>();
  return {
    ...actual,
    createLobby: vi.fn(),
    joinLobby: vi.fn(),
  };
});

import type { GroupSummaryView, LobbyPreviewView } from "../lib/adapters";
import { ApiError } from "../lib/api";
import { useGroupList } from "../lib/api-groups";
import { createLobby, joinLobby } from "../lib/api-lobby";
import { renderWithProviders } from "../test/render";
import { StartNightDialog } from "./StartNightDialog";

const useGroupListMock = vi.mocked(useGroupList);
const createLobbyMock = vi.mocked(createLobby);
const joinLobbyMock = vi.mocked(joinLobby);
const defaultSwitches = { use_group_taste: true, use_member_taste: true };

function activeLobby(overrides: Partial<LobbyPreviewView> = {}): LobbyPreviewView {
  return {
    uuid: "active-lobby",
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

function group(overrides: Partial<GroupSummaryView> = {}): GroupSummaryView {
  return {
    id: "group-1",
    name: "Friday Film Club",
    description: "",
    members: [],
    memberCount: 1,
    filmCount: 3,
    activeLobby: null,
    ...overrides,
  };
}

function respondWithGroups(groups: GroupSummaryView[]) {
  useGroupListMock.mockReturnValue({ data: groups } as never);
}

function renderDialog() {
  return renderWithProviders(
    <Routes>
      <Route path="/" element={<StartNightDialog open onOpenChange={vi.fn()} />} />
      <Route path="/lobby/:id" element={<div>lobby room</div>} />
    </Routes>,
  );
}

function GroupSwitchHarness() {
  const [open, setOpen] = useState(false);
  const [initialGroupId, setInitialGroupId] = useState("group-1");

  return (
    <>
      <button
        type="button"
        onClick={() => {
          setInitialGroupId("group-1");
          setOpen(true);
        }}
      >
        open first
      </button>
      <button
        type="button"
        onClick={() => {
          setInitialGroupId("group-2");
          setOpen(true);
        }}
      >
        open second
      </button>
      <StartNightDialog open={open} onOpenChange={setOpen} initialGroupId={initialGroupId} />
    </>
  );
}

describe("StartNightDialog", () => {
  beforeEach(() => {
    useGroupListMock.mockReset();
    createLobbyMock.mockReset();
    joinLobbyMock.mockReset();
  });

  it("starts a group room without a pool chooser", async () => {
    respondWithGroups([group()]);
    createLobbyMock.mockResolvedValue({ uuid: "new-lobby" } as never);
    renderDialog();

    expect(screen.queryByText(/How should we pick/)).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /Start a night/ }));

    expect(await screen.findByText("lobby room")).toBeInTheDocument();
    expect(createLobbyMock).toHaveBeenCalledWith("group-1", defaultSwitches);
  });

  it("sends edited group taste switches when creating a group room", async () => {
    respondWithGroups([group()]);
    createLobbyMock.mockResolvedValue({ uuid: "new-lobby" } as never);
    renderDialog();

    const groupTaste = screen.getByRole("switch", { name: "Group taste" });
    const memberTaste = screen.getByRole("switch", { name: "Member taste" });
    expect(groupTaste).toHaveAttribute("aria-checked", "true");
    expect(memberTaste).toHaveAttribute("aria-checked", "true");
    await userEvent.click(groupTaste);
    await userEvent.click(memberTaste);
    expect(groupTaste).toHaveAttribute("aria-checked", "false");
    expect(memberTaste).toHaveAttribute("aria-checked", "false");

    await userEvent.click(screen.getByRole("button", { name: /Start a night/ }));

    await waitFor(() =>
      expect(createLobbyMock).toHaveBeenCalledWith("group-1", {
        use_group_taste: false,
        use_member_taste: false,
      }),
    );
  });

  it("shows a single Players' taste switch for an open room", async () => {
    respondWithGroups([group()]);
    renderDialog();

    expect(screen.getByRole("switch", { name: "Group taste" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Open lobby/ }));

    expect(screen.queryByRole("switch", { name: "Group taste" })).not.toBeInTheDocument();
    expect(screen.queryByRole("switch", { name: "Member taste" })).not.toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Players' taste" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
  });

  it("sends the Players' taste switch when creating an open room", async () => {
    respondWithGroups([]);
    createLobbyMock.mockResolvedValue({ uuid: "new-lobby" } as never);
    renderDialog();

    const playersTaste = screen.getByRole("switch", { name: "Players' taste" });
    expect(playersTaste).toHaveAttribute("aria-checked", "true");
    await userEvent.click(playersTaste);
    expect(playersTaste).toHaveAttribute("aria-checked", "false");
    await userEvent.click(screen.getByRole("button", { name: /Start a night/ }));

    await waitFor(() =>
      expect(createLobbyMock).toHaveBeenCalledWith(undefined, {
        use_group_taste: false,
        use_member_taste: false,
      }),
    );
  });

  it("starts an open room when there are no groups", async () => {
    respondWithGroups([]);
    createLobbyMock.mockResolvedValue({ uuid: "new-lobby" } as never);
    renderDialog();

    await userEvent.click(screen.getByRole("button", { name: /Start a night/ }));

    expect(await screen.findByText("lobby room")).toBeInTheDocument();
    expect(createLobbyMock).toHaveBeenCalledWith(undefined, {
      use_group_taste: false,
      use_member_taste: true,
    });
  });

  it("reselects the requested group after closing and reopening", async () => {
    respondWithGroups([group(), group({ id: "group-2", name: "Second Club" })]);
    createLobbyMock.mockResolvedValue({ uuid: "new-lobby" } as never);
    renderWithProviders(<GroupSwitchHarness />);

    await userEvent.click(screen.getByRole("button", { name: "open first" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await userEvent.click(screen.getByRole("button", { name: "open second" }));
    await userEvent.click(screen.getByRole("button", { name: /Start a night/ }));

    await waitFor(() => expect(createLobbyMock).toHaveBeenCalledWith("group-2", defaultSwitches));
  });

  it("keeps a manual group selection through a group-list refetch", async () => {
    respondWithGroups([group(), group({ id: "group-2", name: "Second Club" })]);
    createLobbyMock.mockResolvedValue({ uuid: "new-lobby" } as never);
    const view = renderWithProviders(
      <StartNightDialog open onOpenChange={vi.fn()} initialGroupId="group-1" />,
    );

    await userEvent.click(screen.getByRole("button", { name: /Second Club/ }));
    respondWithGroups([
      group(),
      group({ id: "group-2", name: "Second Club" }),
      group({ id: "group-3", name: "Third Club" }),
    ]);
    view.rerender(<StartNightDialog open onOpenChange={vi.fn()} initialGroupId="group-1" />);

    expect(screen.getByRole("button", { name: /Second Club/ })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await userEvent.click(screen.getByRole("button", { name: /Start a night/ }));

    await waitFor(() => expect(createLobbyMock).toHaveBeenCalledWith("group-2", defaultSwitches));
  });

  it("falls back to the first group when initialGroupId is unknown", async () => {
    respondWithGroups([group(), group({ id: "group-2", name: "Second Club" })]);
    createLobbyMock.mockResolvedValue({ uuid: "new-lobby" } as never);
    renderWithProviders(
      <StartNightDialog open onOpenChange={vi.fn()} initialGroupId="deleted-group" />,
    );

    await userEvent.click(screen.getByRole("button", { name: /Start a night/ }));

    await waitFor(() => expect(createLobbyMock).toHaveBeenCalledWith("group-1", defaultSwitches));
  });

  it("selects initialGroupId when the group list loads after opening", async () => {
    useGroupListMock.mockReturnValue({ data: undefined } as never);
    createLobbyMock.mockResolvedValue({ uuid: "new-lobby" } as never);
    const view = renderWithProviders(
      <StartNightDialog open onOpenChange={vi.fn()} initialGroupId="group-2" />,
    );

    respondWithGroups([group(), group({ id: "group-2", name: "Second Club" })]);
    view.rerender(<StartNightDialog open onOpenChange={vi.fn()} initialGroupId="group-2" />);

    expect(screen.getByRole("button", { name: /Second Club/ })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await userEvent.click(screen.getByRole("button", { name: /Start a night/ }));

    await waitFor(() => expect(createLobbyMock).toHaveBeenCalledWith("group-2", defaultSwitches));
  });

  it("replaces a stale fallback when initialGroupId arrives later", async () => {
    respondWithGroups([group()]);
    createLobbyMock.mockResolvedValue({ uuid: "new-lobby" } as never);
    const view = renderWithProviders(
      <StartNightDialog open onOpenChange={vi.fn()} initialGroupId="group-2" />,
    );

    respondWithGroups([group(), group({ id: "group-2", name: "Second Club" })]);
    view.rerender(<StartNightDialog open onOpenChange={vi.fn()} initialGroupId="group-2" />);

    expect(screen.getByRole("button", { name: /Second Club/ })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await userEvent.click(screen.getByRole("button", { name: /Start a night/ }));

    await waitFor(() => expect(createLobbyMock).toHaveBeenCalledWith("group-2", defaultSwitches));
  });

  it("resets a manual selection when reopened with the same initial group", async () => {
    respondWithGroups([group(), group({ id: "group-2", name: "Second Club" })]);
    createLobbyMock.mockResolvedValue({ uuid: "new-lobby" } as never);
    renderWithProviders(<GroupSwitchHarness />);

    await userEvent.click(screen.getByRole("button", { name: "open first" }));
    await userEvent.click(screen.getByRole("button", { name: /Second Club/ }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await userEvent.click(screen.getByRole("button", { name: "open first" }));

    expect(screen.getByRole("button", { name: /Friday Film Club/ })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await userEvent.click(screen.getByRole("button", { name: /Start a night/ }));

    await waitFor(() => expect(createLobbyMock).toHaveBeenCalledWith("group-1", defaultSwitches));
  });

  it("reopens an active room the viewer is in", async () => {
    respondWithGroups([group({ activeLobby: activeLobby({ isParticipant: true }) })]);
    renderDialog();

    await userEvent.click(screen.getByRole("button", { name: /Reopen the night/ }));

    expect(await screen.findByText("lobby room")).toBeInTheDocument();
    expect(createLobbyMock).not.toHaveBeenCalled();
  });

  it("joins an active room the viewer can join", async () => {
    respondWithGroups([group({ activeLobby: activeLobby({ canJoin: true }) })]);
    joinLobbyMock.mockResolvedValue({ uuid: "active-lobby" } as never);
    renderDialog();

    await userEvent.click(screen.getByRole("button", { name: /Join the night/ }));

    expect(await screen.findByText("lobby room")).toBeInTheDocument();
    expect(joinLobbyMock).toHaveBeenCalledWith("active-lobby");
    expect(createLobbyMock).not.toHaveBeenCalled();
  });

  it("disables the primary action when the group cannot be joined", () => {
    respondWithGroups([
      group({ activeLobby: activeLobby({ canJoin: false, isParticipant: false }) }),
    ]);
    renderDialog();

    expect(screen.getByRole("button", { name: /Night in progress/ })).toBeDisabled();
  });

  it("explains a rate limit", async () => {
    respondWithGroups([group()]);
    createLobbyMock.mockRejectedValue(new ApiError("Too many", "rate_limited", 429, 120));
    renderDialog();

    await userEvent.click(screen.getByRole("button", { name: /Start a night/ }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Too many room attempts. Try again in 2 minutes.",
    );
  });

  it("submits only once while starting", async () => {
    respondWithGroups([group()]);
    let resolveCreate: (value: { uuid: string }) => void = () => {};
    createLobbyMock.mockReturnValue(
      new Promise((resolve) => {
        resolveCreate = resolve;
      }) as never,
    );
    renderDialog();

    const start = screen.getByRole("button", { name: /Start a night/ });
    await userEvent.click(start);
    await userEvent.click(start);

    expect(createLobbyMock).toHaveBeenCalledOnce();
    resolveCreate({ uuid: "new-lobby" });
  });
});
