import { fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

const prefetchDetail = vi.hoisted(() => vi.fn());

vi.mock("../../lib/movie-detail-loader", () => ({
  prefetchMovieDetailSheet: prefetchDetail,
}));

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
    container: view.container,
    send,
    rerender: (nextOverrides: LobbyOverrides) => {
      view.rerender(<FinalRoom lobby={finalLobby(nextOverrides)} {...props} />);
    },
  };
}

describe("FinalRoom", () => {
  const finalistButton = (title: string) =>
    screen.getByRole("button", { name: new RegExp(`Select ${title}$`) });

  it("names each finalist button with its visible card text and selection action", () => {
    const { container } = renderFinal({
      finalists: [
        finalistRef({ movie: movieSummary(), pick_count: 2, watch: watchAvailability() }),
        finalistRef({
          movie: movieSummary({
            id: 2,
            tmdb_id: 949,
            title: "Heat",
            release_date: "1995-12-15",
            runtime: 170,
            genres: "Crime, Drama",
          }),
          pick_count: 1,
          watch: watchAvailability(),
        }),
      ],
      picks_revealed: true,
    });

    const inception = screen.getByRole("button", {
      name: /01 Inception 2010 · 148 min · Action, Science Fiction 2 picks Select Inception/,
    });
    const heat = screen.getByRole("button", {
      name: /02 Heat 1995 · 170 min · Crime, Drama 1 pick Select Heat/,
    });
    expect(inception).toHaveAttribute("aria-pressed", "false");
    expect(heat).toHaveAttribute("aria-pressed", "false");

    const labelled = container.querySelectorAll(".premiere-select");
    expect(labelled).toHaveLength(2);
    const ids = Array.from(labelled).flatMap((button) =>
      (button.getAttribute("aria-labelledby") ?? "").split(" ").filter(Boolean),
    );
    expect(new Set(ids).size).toBe(ids.length);
    for (const id of ids) {
      expect(container.querySelector(`#${CSS.escape(id)}`)).not.toBeNull();
    }
  });

  it("prioritises the first three finalist posters and keeps later ones lazy/low", () => {
    const { container } = renderFinal({
      finalists: Array.from({ length: 4 }, (_, index) =>
        finalistRef({
          movie: movieSummary({
            id: index + 1,
            tmdb_id: 900 + index,
            title: `Film ${index + 1}`,
          }),
        }),
      ),
    });

    const backdrop = container.querySelector(".room-backdrop-image");
    expect(backdrop?.tagName).toBe("IMG");
    expect(backdrop).toHaveAttribute("fetchpriority", "high");
    expect(backdrop?.getAttribute("src")).toContain("/w1280/");
    expect(backdrop?.getAttribute("src")).not.toContain("/original/");

    const posters = screen.getAllByRole("img", { name: /poster$/ });
    expect(posters).toHaveLength(4);
    posters.forEach((poster, index) => {
      expect(poster).toHaveAttribute("loading", index < 3 ? "eager" : "lazy");
      expect(poster).toHaveAttribute("fetchpriority", index < 3 ? "high" : "low");
    });
  });

  it("prefetches the detail sheet from About buttons", () => {
    prefetchDetail.mockClear();
    renderFinal();

    const about = screen.getByRole("button", { name: "About Inception" });
    fireEvent.pointerEnter(about);
    fireEvent.focus(about);

    expect(prefetchDetail).toHaveBeenCalledTimes(2);
  });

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
    const inception = finalistButton("Inception");
    const dune = finalistButton("Dune");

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
    const inception = finalistButton("Inception");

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
    const inception = finalistButton("Inception");

    await user.click(inception);
    rerender({ finalists: twoFinalists, submitted_count: 2 });
    expect(finalistButton("Inception")).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    rerender({ finalists: twoFinalists, viewer_picks: [2], submitted_count: 1 });
    expect(finalistButton("Inception")).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    expect(finalistButton("Dune")).toHaveAttribute(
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

    const inception = finalistButton("Inception");
    const dune = finalistButton("Dune");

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

    expect(finalistButton("Inception")).toBeDisabled();
    expect(finalistButton("Dune")).toBeDisabled();
    expect(screen.getByRole("button", { name: /Locking in/ })).toBeDisabled();
  });
});
