import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { lobbyToView } from "../../lib/adapters";
import { finalistRef, lobbyState, movieSummary, watchAvailability } from "../../test/fixtures";
import { renderWithProviders } from "../../test/render";
import { FinalRoom } from "./FinalRoom";

type LobbyOverrides = Parameters<typeof lobbyState>[0];

const twoFinalists = [
  finalistRef({ movie: movieSummary({ id: 1, title: "Inception" }) }),
  finalistRef({ movie: movieSummary({ id: 2, title: "Dune" }) }),
];

const canFinalizeCapabilities = {
  ...lobbyState().capabilities,
  can_finalize: true,
};

function finalLobby(overrides: LobbyOverrides = {}) {
  return lobbyToView(
    lobbyState({
      status: "final_round",
      finalists: [finalistRef({ watch: watchAvailability() })],
      viewer_picks: [],
      picks_revealed: false,
      ...overrides,
    }),
  );
}

function renderFinal(overrides: LobbyOverrides = {}, pendingAction: string | null = null) {
  const send = vi.fn().mockResolvedValue(true);
  const props = {
    send,
    pendingAction,
    onOpenFilm: vi.fn(),
    onLeave: vi.fn(),
  };
  const view = renderWithProviders(<FinalRoom lobby={finalLobby(overrides)} {...props} />);
  return {
    send,
    rerender: (nextOverrides: LobbyOverrides) => {
      view.rerender(<FinalRoom lobby={finalLobby(nextOverrides)} {...props} />);
    },
  };
}

describe("FinalRoom", () => {
  it.each([
    {
      finalists: [finalistRef({ movie: movieSummary({ id: 1, title: "Inception" }) })],
      copy: "One movie made it through. Pick it if you'd watch it — a movie needs everyone's pick to win.",
    },
    {
      finalists: twoFinalists,
      copy: "2 movies made it through. Pick every movie you'd watch — a movie needs everyone's pick to win.",
    },
  ])("explains the unanimous rule for $finalists.length finalists", ({ finalists, copy }) => {
    renderFinal({ finalists });

    expect(screen.getByText(copy)).toBeInTheDocument();
  });

  it("renders About before the watch row", () => {
    renderFinal();

    const about = screen.getByRole("button", { name: "About Inception" });
    const watch = screen.getByText("Where to watch").closest(".premiere-watch");

    expect(watch).not.toBeNull();
    if (!watch) throw new Error("watch row not found");
    expect(about.compareDocumentPosition(watch) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(about.parentElement).toBe(watch.parentElement);
    expect(about.parentElement).toHaveClass("premiere-actions");
    expect(screen.getByText("Netflix")).toBeInTheDocument();
  });

  it("toggles multiple finalists and sends the whole selection in finalist order", async () => {
    const user = userEvent.setup();
    const { send } = renderFinal({ finalists: twoFinalists });
    const inception = screen.getByRole("button", { name: "Select Inception" });
    const dune = screen.getByRole("button", { name: "Select Dune" });

    expect(screen.getByRole("button", { name: "Lock in 0 movies" })).toBeDisabled();
    expect(screen.getByRole("status")).toHaveTextContent("Pick at least one movie to lock in.");

    await user.click(dune);
    await user.click(inception);

    expect(inception).toHaveAttribute("aria-pressed", "true");
    expect(dune).toHaveAttribute("aria-pressed", "true");
    expect(inception.closest(".premiere-card")).toHaveClass("is-selected");
    expect(inception.closest(".premiere-card")?.querySelector(".premiere-check")).not.toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("2 selected. Lock in when you're ready.");

    const lockIn = screen.getByRole("button", { name: "Lock in 2 movies" });
    expect(lockIn).toBeEnabled();
    await user.click(lockIn);

    expect(send).toHaveBeenCalledWith("pick", { movie_ids: [1, 2] });
  });

  it("deselects a finalist and disables lock-in when nothing is selected", async () => {
    const user = userEvent.setup();
    renderFinal({ finalists: twoFinalists });
    const inception = screen.getByRole("button", { name: "Select Inception" });

    await user.click(inception);
    expect(inception).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Lock in 1 movie" })).toBeEnabled();

    await user.click(inception);

    expect(inception).toHaveAttribute("aria-pressed", "false");
    expect(inception.closest(".premiere-card")?.querySelector(".premiere-check")).toBeNull();
    expect(screen.getByRole("button", { name: "Lock in 0 movies" })).toBeDisabled();
    expect(screen.getByRole("status")).toHaveTextContent("Pick at least one movie to lock in.");
  });

  it("syncs with server picks and keeps local selection across unrelated updates", async () => {
    const user = userEvent.setup();
    const { rerender } = renderFinal({ finalists: twoFinalists });
    const inception = screen.getByRole("button", { name: "Select Inception" });

    await user.click(inception);
    rerender({ finalists: twoFinalists, submitted_count: 2 });
    expect(screen.getByRole("button", { name: "Select Inception" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    rerender({ finalists: twoFinalists, viewer_picks: [2], submitted_count: 1 });
    expect(screen.getByRole("button", { name: "Select Inception" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    expect(screen.getByRole("button", { name: "Select Dune" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("disables cards once locked and shows the waiting status", () => {
    renderFinal({
      finalists: twoFinalists,
      viewer_picks: [2],
      submitted_count: 1,
      player_count: 2,
    });

    const inception = screen.getByRole("button", { name: "Select Inception" });
    const dune = screen.getByRole("button", { name: "Select Dune" });

    expect(inception).toBeDisabled();
    expect(dune).toBeDisabled();
    expect(dune).toHaveAttribute("aria-pressed", "true");
    expect(dune.closest(".premiere-card")).toHaveClass("is-locked");
    expect(screen.getByRole("status")).toHaveTextContent(
      "Locked in. 1 of 2 picks are in — you can roll when you're ready.",
    );
  });

  it("lets the host roll early with submitted picks", async () => {
    const user = userEvent.setup();
    const { send } = renderFinal({
      finalists: twoFinalists,
      viewer_picks: [1],
      submitted_count: 1,
      player_count: 2,
      capabilities: canFinalizeCapabilities,
    });

    const roll = screen.getByRole("button", { name: "Roll with 1 of 2 picks" });
    expect(roll).toBeEnabled();
    await user.click(roll);

    expect(send).toHaveBeenCalledWith("finalize");
  });

  it("shows revealed pick counts and allows rolling the pick", async () => {
    const user = userEvent.setup();
    const { send } = renderFinal({
      finalists: [
        finalistRef({ movie: movieSummary({ id: 1, title: "Inception" }), pick_count: 2 }),
        finalistRef({ movie: movieSummary({ id: 2, title: "Dune" }), pick_count: 1 }),
      ],
      viewer_picks: [1],
      picks_revealed: true,
      capabilities: canFinalizeCapabilities,
    });

    expect(screen.getByText("2 picks")).toBeInTheDocument();
    expect(screen.getByText("1 pick")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Everyone has picked. Roll the premiere.");

    const roll = screen.getByRole("button", { name: "Roll the pick" });
    await user.click(roll);

    expect(send).toHaveBeenCalledWith("finalize");
  });

  it("disables cards and lock-in while a pick is pending", () => {
    renderFinal({ finalists: twoFinalists }, "pick");

    expect(screen.getByRole("button", { name: "Select Inception" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Select Dune" })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Locking in/ })).toBeDisabled();
  });
});
