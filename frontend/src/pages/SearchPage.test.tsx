import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const {
  addFilmMock,
  setPersonalEntryMock,
  deletePersonalEntryMock,
  personalEntriesState,
  personalListErrorState,
  personalListRefetch,
  groupsState,
  showToastMock,
  searchRefetch,
  searchState,
  defaultSearch,
  defaultGroups,
  searchMock,
  recordSearchEventMock,
} = vi.hoisted(() => {
  const refetch = vi.fn();
  const searchMock = vi.fn();
  const recordSearchEventMock = vi.fn();
  const setPersonalEntryMock = vi.fn();
  const deletePersonalEntryMock = vi.fn();
  const showToastMock = vi.fn();
  const personalEntriesState = { current: [] as unknown[] };
  const personalListErrorState = { current: null as Error | null };
  const personalListRefetch = vi.fn();
  const defaultGroups = () => ({
    data: [
      {
        id: "group-1",
        name: "Friday Film Club",
        description: "",
        members: [],
        memberCount: 1,
        filmCount: 2,
        activeLobby: null,
      },
    ],
    isPending: false,
  });
  const groupsState = { current: defaultGroups() };
  type SearchResult = {
    key: string;
    tmdbId: number;
    movieId: number | null;
    title: string;
    year: string;
    poster: string | null;
    mediaType: "movie" | "series";
    overview: string;
    tmdbScore: number | null;
  };
  const defaultSearch = (): {
    data: SearchResult[];
    isPending: boolean;
    isError: boolean;
    error: Error | null;
    refetch: typeof refetch;
  } => ({
    data: [
      {
        key: "movie:27205",
        tmdbId: 27205,
        movieId: 1,
        title: "Inception",
        year: "2010",
        poster: null as string | null,
        mediaType: "movie",
        overview: "",
        tmdbScore: 8.4,
      },
      {
        key: "series:27205",
        tmdbId: 27205,
        movieId: 2,
        title: "Inception Series",
        year: "2024",
        poster: null as string | null,
        mediaType: "series",
        overview: "",
        tmdbScore: null,
      },
      {
        key: "movie:99999",
        tmdbId: 99999,
        movieId: 3,
        title: "Other Movie",
        year: "2022",
        poster: null as string | null,
        mediaType: "movie",
        overview: "",
        tmdbScore: null,
      },
    ],
    isPending: false,
    isError: false,
    error: null as Error | null,
    refetch,
  });
  return {
    addFilmMock: vi.fn(),
    setPersonalEntryMock,
    deletePersonalEntryMock,
    personalEntriesState,
    personalListErrorState,
    personalListRefetch,
    groupsState,
    showToastMock,
    searchRefetch: refetch,
    searchState: { current: defaultSearch() },
    defaultSearch,
    defaultGroups,
    searchMock,
    recordSearchEventMock,
  };
});

vi.mock("../lib/api-groups", () => ({
  useGroupList: () => groupsState.current,
  useGroupWatchlist: () => ({
    data: {
      films: [
        {
          id: 10,
          movie: {
            id: 1,
            tmdbId: 27205,
            title: "Inception",
            mediaType: "movie",
            year: 2010,
            releaseDate: "2010-07-15",
            runtime: 148,
            genres: ["Action"],
            director: "Christopher Nolan",
            description: "",
            poster: null as string | null,
            backdrop: null,
          },
          status: "up_next",
          source: "member",
          addedAt: "2024-01-01T00:00:00Z",
          addedBy: { id: "1", name: "alice", short: "AL", color: "#123456" },
          clubScore: null,
          scoreCount: 0,
          yourScore: null,
          alsoInGroups: [],
        },
      ],
      averageScore: null,
    },
  }),
  useAddFilm: () => ({ mutateAsync: addFilmMock }),
}));

vi.mock("../lib/api-movies", () => ({
  useMovieSearch: (query: string, year: number | null) => {
    searchMock(query, year);
    return searchState.current;
  },
  recordSearchEvent: recordSearchEventMock,
}));

vi.mock("../lib/api-personal", () => ({
  usePersonalList: () => ({
    data: personalEntriesState.current,
    isPending: false,
    isError: personalListErrorState.current !== null,
    error: personalListErrorState.current,
    refetch: personalListRefetch,
  }),
  useSetPersonalEntry: () => ({
    mutateAsync: setPersonalEntryMock,
    isPending: false,
  }),
  useDeletePersonalEntry: () => ({
    mutateAsync: deletePersonalEntryMock,
    isPending: false,
  }),
}));

vi.mock("../lib/useDebouncedValue", () => ({
  useDebouncedValue: (value: string) => value,
}));

vi.mock("../state/Toast", () => ({
  useToast: () => ({ showToast: showToastMock }),
}));

import { ApiError } from "../lib/api";
import { type PersonalEntryView, personalEntryToView } from "../lib/model/personal";
import { movieSummary, personalEntry } from "../test/fixtures";
import { canonicalHref, metaContent, resetPageMetadata } from "../test/metadata";
import { renderWithProviders } from "../test/render";
import { SearchPage } from "./SearchPage";

const setPersonalEntry = setPersonalEntryMock;

function personalView(overrides: Parameters<typeof personalEntry>[0] = {}): PersonalEntryView {
  return personalEntryToView(personalEntry(overrides));
}

function wantEntry(): PersonalEntryView {
  return personalView({
    movie: movieSummary({ id: 1, tmdb_id: 27205, title: "Inception" }),
    status: "want_to_watch",
  });
}

async function search() {
  await userEvent.type(screen.getByLabelText("Search movies and series by title"), "inception");
}

describe("SearchPage", () => {
  beforeEach(() => {
    addFilmMock.mockReset();
    setPersonalEntry.mockReset();
    setPersonalEntry.mockResolvedValue({
      id: 1,
      movie: {
        id: 1,
        tmdbId: 27205,
        title: "Inception",
        mediaType: "movie",
        year: 2010,
        releaseDate: "2010-07-15",
        runtime: 148,
        genres: [],
        director: null,
        description: "",
        poster: null,
        backdrop: null,
      },
      status: "want_to_watch",
      score: null,
      createdAt: "2024-01-01T00:00:00Z",
      updatedAt: "2024-01-02T00:00:00Z",
    });
    deletePersonalEntryMock.mockReset();
    personalEntriesState.current = [];
    personalListErrorState.current = null;
    personalListRefetch.mockReset();
    groupsState.current = defaultGroups();
    showToastMock.mockReset();
    searchRefetch.mockReset();
    searchMock.mockReset();
    recordSearchEventMock.mockReset();
    recordSearchEventMock.mockResolvedValue(undefined);
    searchState.current = defaultSearch();
  });

  it("sets route-specific indexable search metadata", () => {
    resetPageMetadata("/search");
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });

    expect(document.title).toBe("Search · watchlog");
    expect(metaContent("name", "description")).toMatch(/search movies and series/i);
    expect(metaContent("name", "description")).not.toContain("lobby-first movie club");
    expect(metaContent("name", "robots")).toBeNull();
    expect(canonicalHref()).toBe("https://watchlog.org/search");
    resetPageMetadata();
  });

  it("distinguishes a movie and a series with the same TMDB id", async () => {
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    expect(
      screen.getByRole("button", { name: "Inception added to Friday Film Club" }),
    ).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Add Inception Series to Friday Film Club" }),
    ).toBeEnabled();
    expect(
      screen.getByRole("button", { name: "Add Other Movie to Friday Film Club" }),
    ).toBeEnabled();
  });

  it("prompts for a title before searching", () => {
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });

    expect(screen.getByRole("heading", { name: "Start with a title." })).toBeInTheDocument();
    expect(document.querySelector(".empty-state-action")).not.toBeInTheDocument();
  });

  it("shows the searching state", async () => {
    searchState.current = { ...defaultSearch(), data: [], isPending: true };
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    expect(screen.getByRole("status")).toHaveTextContent("Searching the catalog…");
  });

  it("retries a failed search", async () => {
    searchState.current = {
      ...defaultSearch(),
      data: [],
      isError: true,
      error: new ApiError("API is down.", "server_error", 500),
    };
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    expect(screen.getByRole("heading", { name: "Search didn't answer." })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));

    expect(searchRefetch).toHaveBeenCalledOnce();
  });

  it("prioritises the first six result posters and lazy-loads later cards", async () => {
    searchState.current = {
      ...defaultSearch(),
      data: Array.from({ length: 8 }, (_, index) => ({
        key: `movie:poster-${index}`,
        tmdbId: 1000 + index,
        movieId: index + 1,
        title: `Poster Film ${index}`,
        year: "2020",
        poster: `https://image.tmdb.org/t/p/w500/poster-${index}.jpg`,
        mediaType: "movie",
        overview: "",
        tmdbScore: null,
      })),
    };
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    const posters = screen.getAllByAltText(/^Poster Film \d+ poster$/);
    expect(posters).toHaveLength(8);
    posters.forEach((poster, index) => {
      expect(poster).toHaveAttribute("loading", index < 6 ? "eager" : "lazy");
      expect(poster).toHaveAttribute("fetchpriority", index < 6 ? "high" : "low");
    });
  });

  it("filters results by media type", async () => {
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    await userEvent.click(screen.getByRole("button", { name: /^Series\s*1$/ }));

    expect(screen.getByRole("heading", { name: "Inception Series" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Inception" })).not.toBeInTheDocument();
    expect(screen.getByText("1 result")).toBeInTheDocument();
  });

  it("passes the year filter to the search", async () => {
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    await userEvent.type(screen.getByLabelText("Filter by release year"), "2021");

    expect(searchMock).toHaveBeenLastCalledWith("inception", 2021);
  });

  it("records a click with the result position", async () => {
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    await userEvent.click(screen.getByRole("button", { name: "Details for Inception" }));

    expect(recordSearchEventMock).toHaveBeenCalledWith({
      event_type: "click",
      query: "inception",
      movie_id: 1,
      tmdb_id: 27205,
      media_type: "movie",
      position: 0,
    });
  });

  it("uses the server position when a media filter hides earlier results", async () => {
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    await userEvent.click(screen.getByRole("button", { name: /^Series\s*1$/ }));
    await userEvent.click(screen.getByRole("button", { name: "Details for Inception Series" }));

    expect(recordSearchEventMock).toHaveBeenCalledWith(
      expect.objectContaining({
        event_type: "click",
        movie_id: 2,
        position: 1,
      }),
    );
  });

  it("uses the server position when adding a filtered card", async () => {
    addFilmMock.mockResolvedValue({});
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    await userEvent.click(screen.getByRole("button", { name: /^Series\s*1$/ }));
    await userEvent.click(
      screen.getByRole("button", { name: "Add Inception Series to Friday Film Club" }),
    );

    expect(recordSearchEventMock).toHaveBeenCalledWith(
      expect.objectContaining({
        event_type: "add",
        movie_id: 2,
        position: 1,
      }),
    );
  });

  it("uses the server position when adding from a filtered dialog", async () => {
    addFilmMock.mockResolvedValue({});
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    await userEvent.click(screen.getByRole("button", { name: /^Series\s*1$/ }));
    await userEvent.click(screen.getByRole("button", { name: "Details for Inception Series" }));
    await userEvent.click(screen.getByRole("button", { name: "Add to Friday Film Club" }));

    expect(recordSearchEventMock).toHaveBeenCalledWith(
      expect.objectContaining({
        event_type: "add",
        movie_id: 2,
        position: 1,
      }),
    );
  });

  it("passes the result position when adding from the detail dialog", async () => {
    addFilmMock.mockResolvedValue({});
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    await userEvent.click(screen.getByRole("button", { name: "Details for Inception Series" }));
    await userEvent.click(screen.getByRole("button", { name: "Add to Friday Film Club" }));

    expect(recordSearchEventMock).toHaveBeenCalledWith(
      expect.objectContaining({
        event_type: "add",
        movie_id: 2,
        position: 1,
      }),
    );
  });

  it("adds a series and marks only that result as added", async () => {
    addFilmMock.mockResolvedValue({});
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    await userEvent.click(
      screen.getByRole("button", { name: "Add Inception Series to Friday Film Club" }),
    );

    expect(
      await screen.findByRole("button", {
        name: "Inception Series added to Friday Film Club",
      }),
    ).toBeDisabled();
    expect(addFilmMock).toHaveBeenCalledWith({
      groupId: "group-1",
      tmdbId: 27205,
      mediaType: "series",
    });
    expect(recordSearchEventMock).toHaveBeenCalledWith(
      expect.objectContaining({
        event_type: "add",
        query: "inception",
        movie_id: 2,
        tmdb_id: 27205,
        media_type: "series",
        position: 1,
      }),
    );
  });

  it("keeps the add successful when the event call fails", async () => {
    addFilmMock.mockResolvedValue({});
    recordSearchEventMock.mockRejectedValue(new Error("offline"));
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    await userEvent.click(
      screen.getByRole("button", { name: "Add Inception Series to Friday Film Club" }),
    );

    expect(
      await screen.findByRole("button", {
        name: "Inception Series added to Friday Film Club",
      }),
    ).toBeDisabled();
  });

  it("shows the API error when adding fails", async () => {
    addFilmMock.mockRejectedValue(new ApiError("Already in this group.", "already_added", 409));
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    await userEvent.click(
      screen.getByRole("button", { name: "Add Inception Series to Friday Film Club" }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent("Already in this group.");
  });

  it("adds a local search result to Want to watch", async () => {
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    await userEvent.click(screen.getByRole("button", { name: "Add Inception to Want to watch" }));

    expect(setPersonalEntry).toHaveBeenCalledWith({
      target: { movieId: 1 },
      status: "want_to_watch",
    });
    await waitFor(() =>
      expect(recordSearchEventMock).toHaveBeenCalledWith({
        event_type: "add",
        query: "inception",
        movie_id: 1,
        tmdb_id: 27205,
        media_type: "movie",
        position: 0,
      }),
    );
    expect(showToastMock).toHaveBeenCalledWith("Added Inception to Want to watch.");
  });

  it("adds a TMDB-only search result through its TMDB identity", async () => {
    searchState.current = {
      ...defaultSearch(),
      data: [
        {
          key: "series:99999",
          tmdbId: 99999,
          movieId: null,
          title: "Remote Series",
          year: "2024",
          poster: null,
          mediaType: "series",
          overview: "",
          tmdbScore: null,
        },
      ],
    };
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    await userEvent.click(
      screen.getByRole("button", { name: "Add Remote Series to Want to watch" }),
    );

    expect(setPersonalEntry).toHaveBeenCalledWith({
      target: { tmdbId: 99999, mediaType: "series" },
      status: "want_to_watch",
    });
  });

  it("offers personal actions from the search detail dialog", async () => {
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();
    await userEvent.click(screen.getByRole("button", { name: "Details for Inception" }));
    const dialog = await screen.findByRole("dialog");

    await userEvent.click(within(dialog).getByRole("button", { name: "Mark Inception as seen" }));

    expect(setPersonalEntry).toHaveBeenCalledWith({ target: { movieId: 1 }, status: "seen" });
  });

  it("opens personal search mode from My list without requiring a group", async () => {
    groupsState.current = { data: [], isPending: false };
    renderWithProviders(<SearchPage />, { route: "/search?from=list" });

    expect(screen.getByRole("link", { name: "Back to My list" })).toHaveAttribute("href", "/list");
    expect(screen.getByText("Add to My list")).toBeInTheDocument();
    expect(
      screen.getByText("Find a movie or series to save to Want to watch."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Search the catalog for a movie or series, then add it to Want to watch."),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Choose a group to add movies to")).not.toBeInTheDocument();

    await search();

    expect(
      screen.queryByText("Create a group before adding movies to a watchlist."),
    ).not.toBeInTheDocument();
    expect(document.querySelector(".add-button")).not.toBeInTheDocument();
    const add = screen.getByRole("button", { name: "Add to Want to watch: Inception" });
    expect(add).toHaveClass("is-primary");
    await userEvent.click(add);

    expect(setPersonalEntry).toHaveBeenCalledWith({
      target: { movieId: 1 },
      status: "want_to_watch",
    });
    await waitFor(() =>
      expect(recordSearchEventMock).toHaveBeenCalledWith({
        event_type: "add",
        query: "inception",
        movie_id: 1,
        tmdb_id: 27205,
        media_type: "movie",
        position: 0,
      }),
    );
    expect(showToastMock).toHaveBeenCalledWith("Added Inception to Want to watch.");
  });

  it("uses status-aware personal actions on list-mode cards and dialog", async () => {
    personalEntriesState.current = [
      personalView({
        movie: movieSummary({ id: 1, tmdb_id: 27205, title: "Inception" }),
        status: "watched",
        score: 8.5,
      }),
    ];
    renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();

    expect(screen.getByText("Watched")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Edit score for Inception: 8.5" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Add to Want to watch: Inception" }),
    ).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Details for Inception" }));
    const dialog = await screen.findByRole("dialog");

    expect(
      within(dialog).queryByRole("button", { name: /Add to (Friday Film Club|group)/ }),
    ).not.toBeInTheDocument();
    expect(within(dialog).getByText("My list")).toBeInTheDocument();
    expect(
      within(dialog).getByText("No synopsis yet. Add it to My list to load the full details."),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByRole("button", { name: "Edit score for Inception: 8.5" }),
    ).toBeInTheDocument();
    expect(
      within(dialog).queryByRole("button", { name: "Add to Want to watch: Inception" }),
    ).not.toBeInTheDocument();
  });

  it("records a Want add from the list-mode detail dialog with inline confirmation", async () => {
    renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();
    await userEvent.click(screen.getByRole("button", { name: "Details for Inception" }));
    const dialog = await screen.findByRole("dialog");

    await userEvent.click(
      within(dialog).getByRole("button", { name: "Add to Want to watch: Inception" }),
    );

    expect(setPersonalEntry).toHaveBeenCalledWith({
      target: { movieId: 1 },
      status: "want_to_watch",
    });
    await waitFor(() =>
      expect(recordSearchEventMock).toHaveBeenCalledWith({
        event_type: "add",
        query: "inception",
        movie_id: 1,
        tmdb_id: 27205,
        media_type: "movie",
        position: 0,
      }),
    );
    expect(within(dialog).getByRole("status")).toHaveTextContent(
      "Added Inception to Want to watch.",
    );
    expect(showToastMock).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("prefers personal list mode when both from=list and group are present", async () => {
    renderWithProviders(<SearchPage />, { route: "/search?from=list&group=group-1" });

    expect(screen.getByRole("link", { name: "Back to My list" })).toHaveAttribute("href", "/list");
    expect(screen.queryByLabelText("Choose a group to add movies to")).not.toBeInTheDocument();
    expect(
      screen.getByText("Find a movie or series to save to Want to watch."),
    ).toBeInTheDocument();
    await search();

    expect(document.querySelector(".add-button")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add to Want to watch: Inception" })).toBeVisible();
  });

  it("shows a truthful empty state when the search has no matches", async () => {
    searchState.current = { ...defaultSearch(), data: [] };
    renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();

    expect(
      screen.getByRole("heading", { name: "No matches for “inception”." }),
    ).toBeInTheDocument();
    expect(screen.getByText("Try another title or check the spelling.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Clear filter" })).not.toBeInTheDocument();
    expect(screen.queryByText("Nothing in this cut.")).not.toBeInTheDocument();
  });

  it("shows an inline add error without analytics or toast when a personal add fails", async () => {
    setPersonalEntry.mockRejectedValue(new ApiError("Couldn't add.", "server_error", 500));
    renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();

    await userEvent.click(screen.getByRole("button", { name: "Add to Want to watch: Inception" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't add.");
    expect(recordSearchEventMock).not.toHaveBeenCalled();
    expect(showToastMock).not.toHaveBeenCalled();
    const add = screen.getByRole("button", { name: "Add to Want to watch: Inception" });
    expect(add).toHaveTextContent("Add to Want to watch");
    expect(add).toHaveAttribute("aria-disabled", "false");
  });

  it("shows one page-level error when the personal list fails in list mode", async () => {
    personalListErrorState.current = new Error("Your list is unavailable.");
    renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();

    expect(screen.getAllByRole("alert")).toHaveLength(1);
    expect(screen.getByRole("alert")).toHaveTextContent("Your list is unavailable.");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(personalListRefetch).toHaveBeenCalledOnce();
  });

  it("deduplicates analytics and avoids a hidden toast across card and dialog adds", async () => {
    let resolveCard: ((value: unknown) => void) | undefined;
    let resolveDialog: ((value: unknown) => void) | undefined;
    const entry = wantEntry();
    setPersonalEntry
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveCard = resolve;
          }),
      )
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveDialog = resolve;
          }),
      );
    renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();

    await userEvent.click(screen.getByRole("button", { name: "Add to Want to watch: Inception" }));
    await userEvent.click(screen.getByRole("button", { name: "Details for Inception" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Add to Want to watch: Inception" }),
    );

    expect(setPersonalEntry).toHaveBeenCalledTimes(2);
    resolveCard?.(entry);
    resolveDialog?.(entry);

    await waitFor(() =>
      expect(within(dialog).getByRole("status")).toHaveTextContent(
        "Added Inception to Want to watch.",
      ),
    );
    await waitFor(() =>
      expect(
        recordSearchEventMock.mock.calls.filter(([event]) => event.event_type === "add"),
      ).toHaveLength(1),
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(showToastMock).not.toHaveBeenCalled();
  });

  it("shows a toast when a dialog add resolves after the dialog closes", async () => {
    let resolveAdd: ((value: unknown) => void) | undefined;
    const entry = wantEntry();
    setPersonalEntry.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveAdd = resolve;
        }),
    );
    renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();
    await userEvent.click(screen.getByRole("button", { name: "Details for Inception" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Add to Want to watch: Inception" }),
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    resolveAdd?.(entry);

    await waitFor(() =>
      expect(showToastMock).toHaveBeenCalledWith("Added Inception to Want to watch."),
    );
    expect(recordSearchEventMock).toHaveBeenCalledWith(
      expect.objectContaining({ event_type: "add", movie_id: 1 }),
    );
  });

  it("shows a page error when a dialog add fails after the dialog closes", async () => {
    let rejectAdd: ((reason?: unknown) => void) | undefined;
    setPersonalEntry.mockImplementationOnce(
      () =>
        new Promise((_resolve, reject) => {
          rejectAdd = reject;
        }),
    );
    renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();
    await userEvent.click(screen.getByRole("button", { name: "Details for Inception" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Add to Want to watch: Inception" }),
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    rejectAdd?.(new ApiError("Couldn't add.", "server_error", 500));

    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't add.");
    expect(recordSearchEventMock).not.toHaveBeenCalledWith(
      expect.objectContaining({ event_type: "add" }),
    );
    expect(showToastMock).not.toHaveBeenCalled();
  });

  it("shows an inline notice for a personal Want add in the group-mode dialog", async () => {
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();
    await userEvent.click(screen.getByRole("button", { name: "Details for Inception" }));
    const dialog = await screen.findByRole("dialog");

    await userEvent.click(
      within(dialog).getByRole("button", { name: "Add Inception to Want to watch" }),
    );

    expect(setPersonalEntry).toHaveBeenCalledWith({
      target: { movieId: 1 },
      status: "want_to_watch",
    });
    await waitFor(() =>
      expect(within(dialog).getByRole("status")).toHaveTextContent(
        "Added Inception to Want to watch.",
      ),
    );
    expect(recordSearchEventMock).toHaveBeenCalledWith(
      expect.objectContaining({ event_type: "add", movie_id: 1 }),
    );
    expect(showToastMock).not.toHaveBeenCalled();
  });

  it("records analytics and shows a toast when a Seen card moves to Want in group Search", async () => {
    personalEntriesState.current = [
      personalView({
        movie: movieSummary({ id: 1, tmdb_id: 27205, title: "Inception" }),
        status: "seen",
      }),
    ];
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    await userEvent.click(screen.getByRole("button", { name: "Add Inception to Want to watch" }));

    expect(setPersonalEntry).toHaveBeenCalledWith({
      target: { movieId: 1 },
      status: "want_to_watch",
    });
    await waitFor(() =>
      expect(recordSearchEventMock).toHaveBeenCalledWith(
        expect.objectContaining({ event_type: "add", movie_id: 1 }),
      ),
    );
    expect(showToastMock).toHaveBeenCalledWith("Added Inception to Want to watch.");
  });

  it("notifies and records analytics when Seen moves to Want again later on the same Search page", async () => {
    const movie = movieSummary({ id: 1, tmdb_id: 27205, title: "Inception" });
    personalEntriesState.current = [personalView({ movie, status: "seen" })];
    const { rerender } = renderWithProviders(<SearchPage />, {
      route: "/search?group=group-1",
    });
    await search();

    await userEvent.click(screen.getByRole("button", { name: "Add Inception to Want to watch" }));
    await waitFor(() => expect(showToastMock).toHaveBeenCalledTimes(1));

    personalEntriesState.current = [personalView({ movie, status: "want_to_watch" })];
    rerender(<SearchPage />);
    await userEvent.click(screen.getByRole("button", { name: "Mark Inception as seen" }));
    await waitFor(() =>
      expect(setPersonalEntry).toHaveBeenLastCalledWith({
        target: { movieId: 1 },
        status: "seen",
      }),
    );

    personalEntriesState.current = [personalView({ movie, status: "seen" })];
    rerender(<SearchPage />);
    await userEvent.click(screen.getByRole("button", { name: "Add Inception to Want to watch" }));

    await waitFor(() => expect(showToastMock).toHaveBeenCalledTimes(2));
    expect(
      recordSearchEventMock.mock.calls.filter(([event]) => event.event_type === "add"),
    ).toHaveLength(2);
  });

  it("shows the list query error inside a list-mode dialog", async () => {
    personalListErrorState.current = new Error("Your list is unavailable.");
    renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();
    await userEvent.click(screen.getByRole("button", { name: "Details for Inception" }));
    const dialog = await screen.findByRole("dialog");

    const dialogAlert = within(dialog).getByRole("alert");
    expect(dialogAlert).toHaveTextContent("Your list is unavailable.");
    expect(within(dialog).getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("shows an inline dialog error while open without page errors, analytics, or toast", async () => {
    setPersonalEntry.mockRejectedValue(new ApiError("Couldn't add.", "server_error", 500));
    renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();
    await userEvent.click(screen.getByRole("button", { name: "Details for Inception" }));
    const dialog = await screen.findByRole("dialog");

    await userEvent.click(
      within(dialog).getByRole("button", { name: "Add to Want to watch: Inception" }),
    );

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Couldn't add.");
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    expect(recordSearchEventMock).not.toHaveBeenCalledWith(
      expect.objectContaining({ event_type: "add" }),
    );
    expect(showToastMock).not.toHaveBeenCalled();
  });

  it("merges the year, type, and TMDB score into the result meta line", async () => {
    renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();

    const meta = document.querySelector(".search-meta");
    expect(meta).toHaveTextContent("2010 · Movie · TMDB 8.4");
    expect(document.querySelector(".search-rating")).not.toBeInTheDocument();
  });

  it("shows the filtered cut empty state when a media filter hides every result", async () => {
    searchState.current = {
      ...defaultSearch(),
      data: defaultSearch().data.filter((movie) => movie.mediaType === "movie"),
    };
    renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();

    await userEvent.click(screen.getByRole("button", { name: /^Series\s*0$/ }));

    expect(screen.getByRole("heading", { name: "Nothing in this cut." })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear filter" }));
    expect(screen.getByRole("heading", { name: "Inception" })).toBeInTheDocument();
  });

  it("queues a toast when a closed dialog add resolves while another dialog is open", async () => {
    let resolveAdd: ((value: unknown) => void) | undefined;
    setPersonalEntry.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveAdd = resolve;
        }),
    );
    renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();
    await userEvent.click(screen.getByRole("button", { name: "Details for Inception" }));
    const firstDialog = await screen.findByRole("dialog");
    await userEvent.click(
      within(firstDialog).getByRole("button", { name: "Add to Want to watch: Inception" }),
    );
    await userEvent.click(within(firstDialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    await userEvent.click(screen.getByRole("button", { name: "Details for Inception Series" }));
    const secondDialog = await screen.findByRole("dialog");
    resolveAdd?.(wantEntry());

    await waitFor(() =>
      expect(recordSearchEventMock).toHaveBeenCalledWith(
        expect.objectContaining({ event_type: "add", movie_id: 1 }),
      ),
    );
    expect(within(secondDialog).getByRole("status")).not.toHaveTextContent(
      "Added Inception to Want to watch.",
    );
    expect(showToastMock).not.toHaveBeenCalled();

    await userEvent.click(within(secondDialog).getByRole("button", { name: "Close" }));
    expect(showToastMock).toHaveBeenCalledWith("Added Inception to Want to watch.");
  });

  it("shows a page error when a closed dialog add fails while another dialog is open", async () => {
    let rejectAdd: ((reason?: unknown) => void) | undefined;
    setPersonalEntry.mockImplementationOnce(
      () =>
        new Promise((_resolve, reject) => {
          rejectAdd = reject;
        }),
    );
    renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();
    await userEvent.click(screen.getByRole("button", { name: "Details for Inception" }));
    const firstDialog = await screen.findByRole("dialog");
    await userEvent.click(
      within(firstDialog).getByRole("button", { name: "Add to Want to watch: Inception" }),
    );
    await userEvent.click(within(firstDialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    await userEvent.click(screen.getByRole("button", { name: "Details for Inception Series" }));
    const secondDialog = await screen.findByRole("dialog");
    rejectAdd?.(new ApiError("Couldn't add.", "server_error", 500));

    expect(within(secondDialog).queryByRole("alert")).not.toBeInTheDocument();
    await userEvent.click(within(secondDialog).getByRole("button", { name: "Close" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't add.");
  });

  it("defers a toast when a closed dialog add resolves after reopening the same movie", async () => {
    let resolveAdd: ((value: unknown) => void) | undefined;
    setPersonalEntry.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveAdd = resolve;
        }),
    );
    renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();
    await userEvent.click(screen.getByRole("button", { name: "Details for Inception" }));
    const firstDialog = await screen.findByRole("dialog");
    await userEvent.click(
      within(firstDialog).getByRole("button", { name: "Add to Want to watch: Inception" }),
    );
    await userEvent.click(within(firstDialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    await userEvent.click(screen.getByRole("button", { name: "Details for Inception" }));
    const reopenedDialog = await screen.findByRole("dialog");
    resolveAdd?.(wantEntry());

    await waitFor(() =>
      expect(recordSearchEventMock).toHaveBeenCalledWith(
        expect.objectContaining({ event_type: "add", movie_id: 1 }),
      ),
    );
    expect(within(reopenedDialog).getByRole("status")).not.toHaveTextContent(
      "Added Inception to Want to watch.",
    );
    expect(showToastMock).not.toHaveBeenCalled();

    await userEvent.click(within(reopenedDialog).getByRole("button", { name: "Close" }));
    expect(showToastMock).toHaveBeenCalledWith("Added Inception to Want to watch.");
  });

  it("shows a page error when a closed dialog add fails after reopening the same movie", async () => {
    let rejectAdd: ((reason?: unknown) => void) | undefined;
    setPersonalEntry.mockImplementationOnce(
      () =>
        new Promise((_resolve, reject) => {
          rejectAdd = reject;
        }),
    );
    renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();
    await userEvent.click(screen.getByRole("button", { name: "Details for Inception" }));
    const firstDialog = await screen.findByRole("dialog");
    await userEvent.click(
      within(firstDialog).getByRole("button", { name: "Add to Want to watch: Inception" }),
    );
    await userEvent.click(within(firstDialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    await userEvent.click(screen.getByRole("button", { name: "Details for Inception" }));
    const reopenedDialog = await screen.findByRole("dialog");
    rejectAdd?.(new ApiError("Couldn't add.", "server_error", 500));

    expect(within(reopenedDialog).queryByRole("alert")).not.toBeInTheDocument();
    await userEvent.click(within(reopenedDialog).getByRole("button", { name: "Close" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't add.");
  });

  it("shows the dialog notice when a card add resolves for the open dialog movie", async () => {
    let resolveCard: ((value: unknown) => void) | undefined;
    setPersonalEntry.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveCard = resolve;
        }),
    );
    renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();
    await userEvent.click(screen.getByRole("button", { name: "Add to Want to watch: Inception" }));
    await userEvent.click(screen.getByRole("button", { name: "Details for Inception" }));
    const dialog = await screen.findByRole("dialog");
    resolveCard?.(wantEntry());

    await waitFor(() =>
      expect(within(dialog).getByRole("status")).toHaveTextContent(
        "Added Inception to Want to watch.",
      ),
    );
    expect(
      recordSearchEventMock.mock.calls.filter(([event]) => event.event_type === "add"),
    ).toHaveLength(1);
    expect(showToastMock).not.toHaveBeenCalled();
  });

  it("defers a card-add toast while a different dialog is open", async () => {
    let resolveCard: ((value: unknown) => void) | undefined;
    setPersonalEntry.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveCard = resolve;
        }),
    );
    renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();
    await userEvent.click(screen.getByRole("button", { name: "Add to Want to watch: Inception" }));
    await userEvent.click(screen.getByRole("button", { name: "Details for Inception Series" }));
    const dialog = await screen.findByRole("dialog");
    resolveCard?.(wantEntry());

    await waitFor(() =>
      expect(recordSearchEventMock).toHaveBeenCalledWith(
        expect.objectContaining({ event_type: "add", movie_id: 1 }),
      ),
    );
    expect(within(dialog).getByRole("status")).not.toHaveTextContent(
      "Added Inception to Want to watch.",
    );
    expect(showToastMock).not.toHaveBeenCalled();

    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(showToastMock).toHaveBeenCalledWith("Added Inception to Want to watch.");
  });

  it("flushes a queued toast when Search unmounts with a dialog open", async () => {
    let resolveCard: ((value: unknown) => void) | undefined;
    setPersonalEntry.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveCard = resolve;
        }),
    );
    const { unmount } = renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();
    await userEvent.click(screen.getByRole("button", { name: "Add to Want to watch: Inception" }));
    await userEvent.click(screen.getByRole("button", { name: "Details for Inception Series" }));
    await screen.findByRole("dialog");
    resolveCard?.(wantEntry());

    await waitFor(() =>
      expect(recordSearchEventMock).toHaveBeenCalledWith(
        expect.objectContaining({ event_type: "add", movie_id: 1 }),
      ),
    );
    expect(showToastMock).not.toHaveBeenCalled();

    unmount();
    expect(showToastMock).toHaveBeenCalledWith("Added Inception to Want to watch.");
  });

  it("shows a toast when a dialog add resolves after Search unmounts", async () => {
    let resolveAdd: ((value: unknown) => void) | undefined;
    setPersonalEntry.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveAdd = resolve;
        }),
    );
    const { unmount } = renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();
    await userEvent.click(screen.getByRole("button", { name: "Details for Inception" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Add to Want to watch: Inception" }),
    );

    unmount();
    resolveAdd?.(wantEntry());

    await waitFor(() =>
      expect(showToastMock).toHaveBeenCalledWith("Added Inception to Want to watch."),
    );
  });

  it("shows an error toast when a dialog add fails after Search unmounts", async () => {
    let rejectAdd: ((reason?: unknown) => void) | undefined;
    setPersonalEntry.mockImplementationOnce(
      () =>
        new Promise((_resolve, reject) => {
          rejectAdd = reject;
        }),
    );
    const { unmount } = renderWithProviders(<SearchPage />, { route: "/search?from=list" });
    await search();
    await userEvent.click(screen.getByRole("button", { name: "Details for Inception" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Add to Want to watch: Inception" }),
    );

    unmount();
    rejectAdd?.(new ApiError("Couldn't add.", "server_error", 500));

    await waitFor(() => expect(showToastMock).toHaveBeenCalledWith("Couldn't add."));
  });
});
