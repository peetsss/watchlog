import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { StrictMode, useCallback, useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const prefetchDetail = vi.hoisted(() => vi.fn());

vi.mock("../../lib/api-movies", () => ({
  useMovieDetail: () => ({ data: null }),
}));
vi.mock("../../lib/movie-detail-loader", () => ({
  prefetchMovieDetailSheet: prefetchDetail,
}));

const apiMocks = vi.hoisted(() => ({
  GET: vi.fn(),
  PUT: vi.fn(),
  DELETE: vi.fn(),
  POST: vi.fn(),
  PATCH: vi.fn(),
}));

vi.mock("../../lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../lib/api")>();
  return {
    ...actual,
    api: { ...actual.api, ...apiMocks },
  };
});

import { lobbyToView } from "../../lib/adapters";
import { ApiError } from "../../lib/api";
import type { LobbyAction, LobbyActionPayload } from "../../lib/api-lobby";
import { type PersonalEntryView, personalEntryToView } from "../../lib/model/personal";
import { movieKeys, personalKeys } from "../../lib/query-keys";
import { lobbyState, movieSummary, personalEntry, playerRef } from "../../test/fixtures";
import { createTestQueryClient, renderWithProviders } from "../../test/render";
import { PlayingRoom } from "./PlayingRoom";

type Send = (action: LobbyAction, payload?: LobbyActionPayload) => Promise<boolean>;
type LobbyState = ReturnType<typeof lobbyState>;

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
  const queryClient = createTestQueryClient();
  queryClient.setQueryData(personalKeys.list(), []);
  renderWithProviders(strict ? <StrictMode>{room}</StrictMode> : room, { queryClient });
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

function defaultReduce(
  state: LobbyState,
  action: LobbyAction,
  payload?: LobbyActionPayload,
): LobbyState {
  if (action === "vote" && payload?.choice) {
    return { ...state, version: state.version + 1, viewer_vote: payload.choice };
  }
  return state;
}

function InteractiveRoom({
  initial,
  reduce = defaultReduce,
  onSend,
  voteSucceeds = true,
}: {
  initial: LobbyState;
  reduce?: (state: LobbyState, action: LobbyAction, payload?: LobbyActionPayload) => LobbyState;
  onSend?: (action: LobbyAction, payload?: LobbyActionPayload) => void;
  voteSucceeds?: boolean;
}) {
  const [state, setState] = useState(initial);
  const [pendingAction, setPendingAction] = useState<string | null>(null);
  const send = useCallback<Send>(
    async (action, payload = {}) => {
      setPendingAction(action);
      await new Promise((resolve) => window.setTimeout(resolve, 0));
      onSend?.(action, payload);
      const succeeds = action !== "vote" || voteSucceeds;
      if (succeeds) setState((current) => reduce(current, action, payload));
      setPendingAction(null);
      return succeeds;
    },
    [onSend, reduce, voteSucceeds],
  );
  return (
    <PlayingRoom
      lobby={lobbyToView(state)}
      send={send}
      pendingAction={pendingAction}
      onOpenFilm={vi.fn()}
    />
  );
}

function ExternallyRevealedRoom({ initial }: { initial: LobbyState }) {
  const [state, setState] = useState(initial);
  const send = useCallback<Send>(async (action, payload = {}) => {
    if (action === "vote") setState((current) => defaultReduce(current, action, payload));
    return true;
  }, []);
  return (
    <>
      <button
        type="button"
        onClick={() =>
          setState((current) => ({
            ...current,
            version: current.version + 1,
            revealed: true,
            shortlisted: true,
            viewer_vote: "watched",
          }))
        }
      >
        External reveal
      </button>
      <PlayingRoom
        lobby={lobbyToView(state)}
        send={send}
        pendingAction={null}
        onOpenFilm={vi.fn()}
      />
    </>
  );
}

function renderInteractiveRoom({
  overrides = {},
  reduce,
  onSend,
  voteSucceeds = true,
  personalEntries = [],
  preloadPersonalList = true,
}: {
  overrides?: Partial<LobbyState>;
  reduce?: (state: LobbyState, action: LobbyAction, payload?: LobbyActionPayload) => LobbyState;
  onSend?: (action: LobbyAction, payload?: LobbyActionPayload) => void;
  voteSucceeds?: boolean;
  personalEntries?: PersonalEntryView[];
  preloadPersonalList?: boolean;
} = {}) {
  const queryClient = createTestQueryClient();
  if (preloadPersonalList) queryClient.setQueryData(personalKeys.list(), personalEntries);
  queryClient.setQueryData(movieKeys.detail(1), {});
  const initial = lobbyState({
    viewer_vote: null,
    revealed: false,
    current_movie: movieSummary({ id: 1, title: "Inception" }),
    players: [playerRef()],
    viewer_id: "player-1",
    ...overrides,
  });
  renderWithProviders(
    <InteractiveRoom
      initial={initial}
      reduce={reduce}
      onSend={onSend}
      voteSucceeds={voteSucceeds}
    />,
    {
      queryClient,
    },
  );
  return { queryClient };
}

function personalListResponse(entries: ReturnType<typeof personalEntry>[]) {
  return {
    data: { entries },
    response: new Response(null, { status: 200 }),
  } as never;
}

describe("PlayingRoom Seen it score strip", () => {
  beforeEach(() => {
    apiMocks.GET.mockReset();
    apiMocks.GET.mockResolvedValue(personalListResponse([]));
    apiMocks.PUT.mockReset();
  });

  it("shows the strip after a member Seen it vote and saves a watched score", async () => {
    apiMocks.PUT.mockResolvedValue({
      data: personalEntry({
        movie: movieSummary({ id: 1, title: "Inception" }),
        status: "watched",
        score: 8.5,
      }),
      response: new Response(null, { status: 200 }),
    } as never);
    const { queryClient } = renderInteractiveRoom();

    expect(screen.queryByRole("region", { name: "Score Inception" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Seen it/ }));

    const range = await screen.findByLabelText("Score for Inception");
    expect(screen.getByRole("region", { name: "Score Inception" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Skip" })).toBeVisible();
    await waitFor(() => {
      expect(apiMocks.GET).toHaveBeenCalledWith("/api/me/list");
      expect(queryClient.getQueryState(movieKeys.detail(1))?.isInvalidated).toBe(true);
    });

    fireEvent.change(range, { target: { value: "8.5" } });
    fireEvent.click(screen.getByRole("button", { name: "Save score" }));

    await waitFor(() => {
      expect(apiMocks.PUT).toHaveBeenCalledWith("/api/me/list/{movie_id}", {
        params: { path: { movie_id: 1 } },
        body: { status: "watched", score: 8.5 },
      });
    });
    await waitFor(() => {
      expect(screen.queryByRole("region", { name: "Score Inception" })).not.toBeInTheDocument();
    });
  });

  it("closes on Skip and does not reopen for the same movie", async () => {
    renderInteractiveRoom();
    fireEvent.click(screen.getByRole("button", { name: /Seen it/ }));
    await screen.findByLabelText("Score for Inception");

    fireEvent.click(screen.getByRole("button", { name: "Skip" }));
    expect(screen.queryByLabelText("Score for Inception")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /I'm in/ }));
    await screen.findByText(/You chose “I'm in”/);
    await waitFor(() => expect(screen.getByRole("button", { name: /Seen it/ })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: /Seen it/ }));
    await screen.findByText(/You chose “Seen it”/);

    await waitFor(() => {
      expect(screen.queryByRole("region", { name: "Score Inception" })).not.toBeInTheDocument();
    });
    expect(apiMocks.PUT).not.toHaveBeenCalled();
  });

  it("closes when the room moves to another movie", async () => {
    renderInteractiveRoom({
      reduce: (state, action, payload) => {
        if (action === "advance") {
          return {
            ...state,
            version: state.version + 1,
            pool_index: 2,
            round_number: 3,
            current_movie: movieSummary({ id: 2, tmdb_id: 155, title: "The Dark Knight" }),
            viewer_vote: null,
          };
        }
        return defaultReduce(state, action, payload);
      },
    });
    fireEvent.click(screen.getByRole("button", { name: /Seen it/ }));
    await screen.findByLabelText("Score for Inception");

    fireEvent.click(screen.getByRole("button", { name: "Skip this movie" }));

    await screen.findByRole("heading", { name: "The Dark Knight" });
    await waitFor(() => {
      expect(screen.queryByLabelText("Score for Inception")).not.toBeInTheDocument();
    });
  });

  it("never appears for guests and does not request their personal list", async () => {
    apiMocks.GET.mockClear();
    renderInteractiveRoom({
      overrides: {
        players: [playerRef({ is_guest: true })],
        viewer_id: "player-1",
      },
    });
    fireEvent.click(screen.getByRole("button", { name: /Seen it/ }));
    await screen.findByText(/You chose “Seen it”/);

    await waitFor(() => {
      expect(screen.queryByRole("region", { name: "Score Inception" })).not.toBeInTheDocument();
    });
    expect(apiMocks.PUT).not.toHaveBeenCalled();
    expect(apiMocks.GET).not.toHaveBeenCalled();
  });

  it("does not show when the Seen it vote reveals the round", async () => {
    renderInteractiveRoom({
      reduce: (state, action, payload) => {
        if (action === "vote" && payload?.choice === "watched") {
          return {
            ...state,
            version: state.version + 1,
            viewer_vote: "watched",
            revealed: true,
            shortlisted: false,
          };
        }
        return defaultReduce(state, action, payload);
      },
    });
    fireEvent.click(screen.getByRole("button", { name: /Seen it/ }));
    await screen.findByText("Not everyone was in.");

    expect(screen.queryByRole("region", { name: "Score Inception" })).not.toBeInTheDocument();
    await waitFor(() => {
      expect(apiMocks.GET).toHaveBeenCalledWith("/api/me/list");
    });
  });
  it("keeps the strip closed and caches untouched when a Seen it vote is rejected", async () => {
    const { queryClient } = renderInteractiveRoom({ voteSucceeds: false });
    const listQuery = queryClient.getQueryState(personalKeys.list());
    const detailQuery = queryClient.getQueryState(movieKeys.detail(1));

    fireEvent.click(screen.getByRole("button", { name: /Seen it/ }));

    await waitFor(() => expect(screen.getByRole("button", { name: /Seen it/ })).toBeEnabled());
    expect(screen.queryByRole("region", { name: "Score Inception" })).not.toBeInTheDocument();
    expect(queryClient.getQueryState(personalKeys.list())?.isInvalidated).toBe(
      listQuery?.isInvalidated,
    );
    expect(queryClient.getQueryState(movieKeys.detail(1))?.isInvalidated).toBe(
      detailQuery?.isInvalidated,
    );
    expect(apiMocks.PUT).not.toHaveBeenCalled();
  });
  it("keeps the strip open and shows an error when saving the score fails", async () => {
    apiMocks.PUT.mockRejectedValue(new ApiError("Couldn't save.", "server_error", 500));
    renderInteractiveRoom();
    fireEvent.click(screen.getByRole("button", { name: /Seen it/ }));
    await screen.findByLabelText("Score for Inception");

    fireEvent.click(screen.getByRole("button", { name: "Save score" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't save.");
    expect(screen.getByRole("region", { name: "Score Inception" })).toBeVisible();
    expect(screen.getByLabelText("Score for Inception")).toBeVisible();
    expect(apiMocks.PUT).toHaveBeenCalledTimes(1);
  });
  it("prefills an existing watched score when the strip opens", async () => {
    const watchedApi = personalEntry({
      movie: movieSummary({ id: 1, title: "Inception" }),
      status: "watched",
      score: 9.5,
    });
    const watched = personalEntryToView(watchedApi);
    apiMocks.GET.mockResolvedValue(personalListResponse([watchedApi]));
    apiMocks.PUT.mockResolvedValue({
      data: watchedApi,
      response: new Response(null, { status: 200 }),
    } as never);
    renderInteractiveRoom({ personalEntries: [watched] });

    fireEvent.click(screen.getByRole("button", { name: /Seen it/ }));
    const range = await screen.findByLabelText("Score for Inception");

    expect(range).toHaveValue("9.5");
    expect(document.querySelector(".personal-score-value")).toHaveTextContent("9.5");
    fireEvent.click(screen.getByRole("button", { name: "Save score" }));
    await waitFor(() =>
      expect(apiMocks.PUT).toHaveBeenCalledWith("/api/me/list/{movie_id}", {
        params: { path: { movie_id: 1 } },
        body: { status: "watched", score: 9.5 },
      }),
    );
  });
  it("waits for a pending personal list before opening with the canonical score", async () => {
    let resolveList: ((value: never) => void) | undefined;
    const pendingList = new Promise<never>((resolve) => {
      resolveList = resolve;
    });
    apiMocks.GET.mockReturnValue(pendingList);
    const watchedApi = personalEntry({
      movie: movieSummary({ id: 1, title: "Inception" }),
      status: "watched",
      score: 9.5,
    });
    apiMocks.PUT.mockResolvedValue({
      data: watchedApi,
      response: new Response(null, { status: 200 }),
    } as never);
    renderInteractiveRoom({ preloadPersonalList: false });

    fireEvent.click(screen.getByRole("button", { name: /Seen it/ }));
    await screen.findByText(/You chose “Seen it”/);
    expect(screen.queryByRole("region", { name: "Score Inception" })).not.toBeInTheDocument();

    resolveList?.(personalListResponse([watchedApi]) as never);
    const range = await screen.findByLabelText("Score for Inception");
    expect(range).toHaveValue("9.5");
    fireEvent.click(screen.getByRole("button", { name: "Save score" }));
    await waitFor(() =>
      expect(apiMocks.PUT).toHaveBeenCalledWith("/api/me/list/{movie_id}", {
        params: { path: { movie_id: 1 } },
        body: { status: "watched", score: 9.5 },
      }),
    );
  });

  it("keeps the strip closed when the personal list cannot be loaded", async () => {
    apiMocks.GET.mockRejectedValue(new ApiError("list unavailable", "forbidden", 403));
    const { queryClient } = renderInteractiveRoom({ preloadPersonalList: false });

    fireEvent.click(screen.getByRole("button", { name: /Seen it/ }));
    await screen.findByText(/You chose “Seen it”/);
    await waitFor(() => {
      expect(queryClient.getQueryState(personalKeys.list())?.status).toBe("error");
    });

    expect(screen.queryByRole("region", { name: "Score Inception" })).not.toBeInTheDocument();
    expect(apiMocks.PUT).not.toHaveBeenCalled();
  });
  it("closes an open strip when another player triggers the reveal", async () => {
    const queryClient = createTestQueryClient();
    queryClient.setQueryData(personalKeys.list(), []);
    queryClient.setQueryData(movieKeys.detail(1), {});
    const initial = lobbyState({
      viewer_vote: null,
      revealed: false,
      current_movie: movieSummary({ id: 1, title: "Inception" }),
      players: [playerRef()],
      viewer_id: "player-1",
    });
    renderWithProviders(<ExternallyRevealedRoom initial={initial} />, { queryClient });

    fireEvent.click(screen.getByRole("button", { name: /Seen it/ }));
    await screen.findByLabelText("Score for Inception");

    fireEvent.click(screen.getByRole("button", { name: "External reveal" }));
    await screen.findByText("Everyone was in.");
    await waitFor(() => {
      expect(screen.queryByLabelText("Score for Inception")).not.toBeInTheDocument();
    });
  });

  it("updates an open strip when the canonical score arrives later", async () => {
    const { queryClient } = renderInteractiveRoom();
    fireEvent.click(screen.getByRole("button", { name: /Seen it/ }));
    const range = await screen.findByLabelText("Score for Inception");
    expect(range).toHaveValue("8");

    const watchedApi = personalEntry({
      movie: movieSummary({ id: 1, title: "Inception" }),
      status: "watched",
      score: 9.5,
    });
    apiMocks.GET.mockResolvedValue(personalListResponse([watchedApi]));
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: personalKeys.list() });
    });

    await waitFor(() => {
      expect(screen.getByLabelText("Score for Inception")).toHaveValue("9.5");
    });
    expect(document.querySelector(".personal-score-value")).toHaveTextContent("9.5");
  });
  it("writes only the personal entry when saving the score", async () => {
    const onSend = vi.fn();
    apiMocks.PUT.mockResolvedValue({
      data: personalEntry({
        movie: movieSummary({ id: 1, title: "Inception" }),
        status: "watched",
        score: 8.5,
      }),
      response: new Response(null, { status: 200 }),
    } as never);
    renderInteractiveRoom({ onSend });

    fireEvent.click(screen.getByRole("button", { name: /Seen it/ }));
    const range = await screen.findByLabelText("Score for Inception");
    fireEvent.change(range, { target: { value: "8.5" } });
    fireEvent.click(screen.getByRole("button", { name: "Save score" }));
    await waitFor(() => expect(apiMocks.PUT).toHaveBeenCalled());

    expect(onSend.mock.calls.map(([action]) => action)).toEqual(["vote"]);
  });

  it("keeps skip local and allows changing the vote while the strip is open", async () => {
    const onSend = vi.fn();
    renderInteractiveRoom({ onSend });

    fireEvent.click(screen.getByRole("button", { name: /Seen it/ }));
    await screen.findByLabelText("Score for Inception");
    fireEvent.click(screen.getByRole("button", { name: /I'm in/ }));
    await screen.findByText(/You chose “I'm in”/);
    await waitFor(() => expect(screen.getByRole("button", { name: /I'm in/ })).toBeEnabled());
    expect(screen.getByRole("region", { name: "Score Inception" })).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "Skip" }));
    expect(screen.queryByRole("region", { name: "Score Inception" })).not.toBeInTheDocument();
    expect(onSend.mock.calls.map(([action]) => action)).toEqual(["vote", "vote"]);
  });

  it("hides the strip when a personal list refetch fails", async () => {
    const { queryClient } = renderInteractiveRoom();
    fireEvent.click(screen.getByRole("button", { name: /Seen it/ }));
    await screen.findByLabelText("Score for Inception");

    apiMocks.GET.mockRejectedValue(new ApiError("list unavailable", "forbidden", 403));
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: personalKeys.list() });
    });

    await waitFor(() => {
      expect(screen.queryByRole("region", { name: "Score Inception" })).not.toBeInTheDocument();
    });
  });
});
