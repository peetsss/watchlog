import { act, fireEvent, screen } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../lib/api-movies", () => ({
  useMovieDetail: () => ({ data: null }),
}));

import { lobbyToView } from "../../lib/adapters";
import type { LobbyAction, LobbyActionPayload } from "../../lib/api-lobby";
import { lobbyState } from "../../test/fixtures";
import { renderWithProviders } from "../../test/render";
import { PlayingRoom } from "./PlayingRoom";

type Send = (action: LobbyAction, payload?: LobbyActionPayload) => Promise<boolean>;

function renderRoom({
  revealed,
  remainingCount = 2,
  send = vi.fn<Send>().mockResolvedValue(true),
  strict = false,
}: {
  revealed: boolean;
  remainingCount?: number;
  send?: ReturnType<typeof vi.fn<Send>>;
  strict?: boolean;
}) {
  const room = (
    <PlayingRoom
      lobby={lobbyToView(
        lobbyState({
          revealed,
          shortlisted: revealed,
          remaining_count: remainingCount,
          viewer_vote: "interested",
        }),
      )}
      send={send}
      pendingAction={null}
      onOpenFilm={vi.fn()}
    />
  );
  renderWithProviders(strict ? <StrictMode>{room}</StrictMode> : room);
  return send;
}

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
