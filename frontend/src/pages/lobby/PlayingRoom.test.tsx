import { act, fireEvent, screen, within } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const prefetchDetail = vi.hoisted(() => vi.fn());

vi.mock("../../lib/api-movies", () => ({
  useMovieDetail: () => ({ data: null }),
}));
vi.mock("../../lib/movie-detail-loader", () => ({
  prefetchMovieDetailSheet: prefetchDetail,
}));

import { lobbyToView } from "../../lib/adapters";
import type { LobbyAction, LobbyActionPayload } from "../../lib/api-lobby";
import { lobbyState, movieSummary } from "../../test/fixtures";
import { renderWithProviders } from "../../test/render";
import { PlayingRoom } from "./PlayingRoom";

type Send = (action: LobbyAction, payload?: LobbyActionPayload) => Promise<boolean>;

function renderRoom({
  revealed,
  remainingCount = 2,
  send = vi.fn<Send>().mockResolvedValue(true),
  strict = false,
  pendingAction = null,
  movie,
}: {
  revealed: boolean;
  remainingCount?: number;
  send?: ReturnType<typeof vi.fn<Send>>;
  strict?: boolean;
  pendingAction?: string | null;
  movie?: ReturnType<typeof movieSummary>;
}) {
  const room = (
    <PlayingRoom
      lobby={lobbyToView(
        lobbyState({
          revealed,
          shortlisted: revealed,
          remaining_count: remainingCount,
          viewer_vote: "interested",
          ...(movie ? { current_movie: movie } : {}),
        }),
      )}
      send={send}
      pendingAction={pendingAction}
      onOpenFilm={vi.fn()}
    />
  );
  renderWithProviders(strict ? <StrictMode>{room}</StrictMode> : room);
  return send;
}

describe("PlayingRoom accessible status", () => {
  it("keeps the vote stamp outside the poster button", () => {
    renderRoom({ revealed: false });
    const poster = screen.getByRole("button", { name: "Open details for Inception" });
    expect(within(poster).queryByText(/Vote in/)).not.toBeInTheDocument();
    const stamp = screen.getByText("Vote in — change anytime");
    expect(poster.contains(stamp)).toBe(false);
    expect(stamp.closest(".reel-copy")).not.toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent(/You chose/);
  });

  it("prefetches the detail sheet from the poster control", () => {
    prefetchDetail.mockClear();
    renderRoom({ revealed: false });

    const poster = screen.getByRole("button", { name: "Open details for Inception" });
    fireEvent.pointerEnter(poster);
    fireEvent.focus(poster);

    expect(prefetchDetail).toHaveBeenCalledTimes(2);
  });

  it("keeps the reveal stamp outside the poster button", () => {
    renderRoom({ revealed: true });
    const poster = screen.getByRole("button", { name: "Open details for Inception" });
    const stamp = screen.getByText("On the shortlist", { selector: ".reel-stamp" });
    expect(poster.contains(stamp)).toBe(false);
    expect(stamp.closest(".reel-copy")).not.toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("Everyone was in.");
  });
});

describe("PlayingRoom image delivery", () => {
  it("loads a bounded poster eagerly at high priority and a lazy/low backdrop", () => {
    renderRoom({ revealed: false });

    const poster = screen.getByAltText("Inception poster");
    expect(poster).toHaveAttribute("loading", "eager");
    expect(poster).toHaveAttribute("fetchpriority", "high");
    expect(poster).toHaveAttribute("src", "https://image.tmdb.org/t/p/w500/inception.jpg");
    const backdrop = document.querySelector("img.reel-bg");
    expect(backdrop).toHaveAttribute("loading", "lazy");
    expect(backdrop).toHaveAttribute("fetchpriority", "low");
    expect(backdrop?.getAttribute("src")).toBe("https://image.tmdb.org/t/p/w1280/inception.jpg");
    expect(backdrop?.getAttribute("srcset")).toContain(
      "https://image.tmdb.org/t/p/w780/inception.jpg 780w",
    );
    expect(backdrop).not.toHaveClass("is-active");

    if (backdrop) fireEvent.load(backdrop);

    expect(backdrop).toHaveClass("is-active");
  });

  it("activates the backdrop when it fails independently of the poster", () => {
    renderRoom({ revealed: false });

    const poster = screen.getByAltText("Inception poster");
    const backdrop = document.querySelector("img.reel-bg");
    fireEvent.error(poster);
    expect(backdrop).not.toHaveClass("is-active");

    if (backdrop) fireEvent.error(backdrop);

    expect(backdrop).toHaveClass("is-active");
    expect(backdrop).toHaveAttribute("loading", "lazy");
    expect(backdrop).toHaveAttribute("fetchpriority", "low");
  });

  it("activates the backdrop only after its own load when the movie has no poster", () => {
    renderRoom({
      revealed: false,
      movie: movieSummary({ poster_path: null }),
    });

    expect(screen.queryByAltText("Inception poster")).not.toBeInTheDocument();
    const backdrop = document.querySelector("img.reel-bg");
    expect(backdrop).not.toHaveClass("is-active");
    expect(backdrop).toHaveAttribute("loading", "lazy");
    expect(backdrop).toHaveAttribute("fetchpriority", "low");

    if (backdrop) fireEvent.load(backdrop);

    expect(backdrop).toHaveClass("is-active");
  });
});

describe("PlayingRoom auto-advance", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("advances two seconds after the reveal", () => {
    const send = renderRoom({ revealed: true });

    act(() => {
      vi.advanceTimersByTime(1999);
    });
    expect(send).not.toHaveBeenCalled();

    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(send).toHaveBeenCalledTimes(1);
    expect(send).toHaveBeenCalledWith("next-round");
  });

  it("keeps the timer through StrictMode's effect replay", () => {
    const send = renderRoom({ revealed: true, strict: true });

    act(() => {
      vi.advanceTimersByTime(2000);
    });

    expect(send).toHaveBeenCalledTimes(1);
  });

  it("does not advance before the reveal", () => {
    const send = renderRoom({ revealed: false });

    act(() => {
      vi.advanceTimersByTime(5000);
    });

    expect(send).not.toHaveBeenCalled();
  });

  it("renders the skip control disabled while a skip is in flight", () => {
    renderRoom({ revealed: false, pendingAction: "advance" });

    const skip = screen.getByRole("button", { name: "Skipping…" });
    expect(skip).toBeDisabled();
    expect(skip).toHaveClass("text-button", "subtle");
  });

  it("lets the manual next button move on without a second send", () => {
    const send = renderRoom({ revealed: true });

    fireEvent.click(screen.getByRole("button", { name: /Next movie/ }));
    expect(send).toHaveBeenCalledTimes(1);

    act(() => {
      vi.advanceTimersByTime(5000);
    });
    expect(send).toHaveBeenCalledTimes(1);
  });
});
