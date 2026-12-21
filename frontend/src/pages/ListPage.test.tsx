import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  list: {
    current: {
      data: [] as unknown[] | undefined,
      isPending: false,
      isError: false,
      error: null as Error | null,
      refetch: vi.fn(),
    },
  },
  search: {
    current: {
      data: [] as unknown[] | undefined,
      isPending: false,
      isError: false,
      error: null as Error | null,
      refetch: vi.fn(),
    },
  },
  setEntry: vi.fn(),
  deleteEntry: vi.fn(),
  showToast: vi.fn(),
}));

vi.mock("../lib/api-personal", () => ({
  usePersonalList: () => mocks.list.current,
  useSetPersonalEntry: () => ({ mutateAsync: mocks.setEntry, isPending: false }),
  useDeletePersonalEntry: () => ({ mutateAsync: mocks.deleteEntry, isPending: false }),
}));

vi.mock("../lib/api-movies", () => ({
  useMovieSearch: () => mocks.search.current,
  useMovieDetail: () => ({ data: undefined, isPending: false }),
}));

vi.mock("../state/Toast", () => ({
  useToast: () => ({ showToast: mocks.showToast }),
}));

vi.mock("../lib/useDebouncedValue", () => ({
  useDebouncedValue: (value: string) => value,
}));

import { ApiError } from "../lib/api";
import { type PersonalEntryView, personalEntryToView } from "../lib/model/personal";
import { movieSummary, personalEntry } from "../test/fixtures";
import { renderWithProviders } from "../test/render";
import { ListPage } from "./ListPage";

function view(overrides: Parameters<typeof personalEntry>[0] = {}): PersonalEntryView {
  return personalEntryToView(personalEntry(overrides));
}

function defaultList() {
  return {
    data: [] as PersonalEntryView[],
    isPending: false,
    isError: false,
    error: null as Error | null,
    refetch: vi.fn(),
  };
}

function summaryStat(summary: ReturnType<typeof within>, label: string): string | null | undefined {
  return summary.getByText(label).nextElementSibling?.textContent;
}

describe("ListPage", () => {
  beforeEach(() => {
    mocks.list.current = defaultList();
    mocks.search.current = {
      data: [],
      isPending: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    mocks.setEntry.mockReset();
    mocks.setEntry.mockResolvedValue(undefined);
    mocks.deleteEntry.mockReset();
    mocks.deleteEntry.mockResolvedValue(undefined);
    mocks.showToast.mockReset();
  });

  it("shows the three sections with counts, empty hints and a title search", () => {
    renderWithProviders(<ListPage />);

    expect(screen.getByRole("heading", { name: "My list", level: 1 })).toBeInTheDocument();
    for (const [heading, hint] of [
      ["Want to watch", /Nothing queued yet/],
      ["Seen", /Nothing marked seen yet/],
      ["Watched", /No scores yet/],
    ] as const) {
      const region = screen.getByRole("region", { name: heading });
      expect(within(region).getByText("0")).toBeInTheDocument();
      expect(within(region).getByText(hint)).toBeInTheDocument();
    }
    expect(screen.getByLabelText("Search titles to add to My list")).toBeInTheDocument();

    const summary = within(screen.getByLabelText("List summary"));
    expect(summaryStat(summary, "films")).toBe("0");
    expect(summaryStat(summary, "scored")).toBe("0");
    expect(summaryStat(summary, "average")).toBe("—");
  });

  it("filters each section with its own search", async () => {
    mocks.list.current = {
      ...defaultList(),
      data: [
        view({
          id: 1,
          movie: movieSummary({ id: 1, tmdb_id: 27205, title: "Inception" }),
          status: "want_to_watch",
        }),
        view({
          id: 2,
          movie: movieSummary({ id: 2, tmdb_id: 155, title: "The Dark Knight" }),
          status: "want_to_watch",
        }),
        view({
          id: 3,
          movie: movieSummary({ id: 3, tmdb_id: 157336, title: "Interstellar" }),
          status: "seen",
        }),
        view({
          id: 4,
          movie: movieSummary({ id: 4, tmdb_id: 329865, title: "Arrival" }),
          status: "watched",
          score: 8,
        }),
      ],
    };
    renderWithProviders(<ListPage />);

    const wantRegion = screen.getByRole("region", { name: "Want to watch" });
    const seenRegion = screen.getByRole("region", { name: "Seen" });
    const watchedRegion = screen.getByRole("region", { name: "Watched" });
    expect(within(seenRegion).getByLabelText("Filter Seen")).toBeInTheDocument();
    expect(within(watchedRegion).getByLabelText("Filter Watched")).toBeInTheDocument();
    expect(within(wantRegion).queryByLabelText("Filter Watched")).not.toBeInTheDocument();
    expect(within(seenRegion).queryByLabelText("Filter Watched")).not.toBeInTheDocument();

    const wantFilter = within(wantRegion).getByLabelText("Filter Want to watch");
    await userEvent.type(wantFilter, "dark");
    expect(within(wantRegion).getByText("The Dark Knight")).toBeInTheDocument();
    expect(within(wantRegion).queryByText("Inception")).not.toBeInTheDocument();
    expect(within(wantRegion).getByText("1 of 2")).toHaveClass("list-section-count");
    expect(within(seenRegion).getByText("Interstellar")).toBeInTheDocument();

    await userEvent.type(wantFilter, "zzz");
    expect(within(wantRegion).getByText(/No films in Want to watch match/)).toHaveClass(
      "list-empty-hint",
    );

    await userEvent.click(
      within(wantRegion).getByRole("button", { name: "Clear Want to watch filter" }),
    );
    expect(within(wantRegion).getByText("2")).toHaveClass("list-section-count");
    expect(within(wantRegion).getByText("Inception")).toBeInTheDocument();
    expect(within(wantRegion).getByText("The Dark Knight")).toBeInTheDocument();

    await userEvent.type(within(seenRegion).getByLabelText("Filter Seen"), "inter");
    expect(within(seenRegion).getByText("Interstellar")).toBeInTheDocument();
    expect(within(wantRegion).getByText("Inception")).toBeInTheDocument();
  });

  it("expands a section to show all entries, filters in grid mode and collapses back", async () => {
    mocks.list.current = {
      ...defaultList(),
      data: [
        view({
          id: 1,
          movie: movieSummary({ id: 1, tmdb_id: 27205, title: "Inception" }),
          status: "want_to_watch",
        }),
        view({
          id: 2,
          movie: movieSummary({ id: 2, tmdb_id: 155, title: "The Dark Knight" }),
          status: "want_to_watch",
        }),
        view({
          id: 3,
          movie: movieSummary({ id: 3, tmdb_id: 157336, title: "Interstellar" }),
          status: "seen",
        }),
      ],
    };
    renderWithProviders(<ListPage />);

    const wantRegion = screen.getByRole("region", { name: "Want to watch" });
    expect(wantRegion.querySelector(".reels-rail")).toBeInTheDocument();
    expect(wantRegion.querySelector(".personal-grid")).not.toBeInTheDocument();
    expect(within(wantRegion).getByRole("button", { name: /Add a film/ })).toBeInTheDocument();

    const seeAll = within(wantRegion).getByRole("button", { name: "See all Want to watch films" });
    expect(seeAll).toHaveAttribute("aria-expanded", "false");
    expect(document.getElementById(seeAll.getAttribute("aria-controls") ?? "")).toBeInTheDocument();
    await userEvent.click(seeAll);

    const showLess = within(wantRegion).getByRole("button", { name: "Show less of Want to watch" });
    expect(showLess).toHaveAttribute("aria-expanded", "true");
    expect(wantRegion.querySelector(".personal-grid")).toBeInTheDocument();
    expect(wantRegion.querySelector(".reels-rail")).not.toBeInTheDocument();
    expect(
      within(wantRegion).queryByRole("button", { name: /Add a film/ }),
    ).not.toBeInTheDocument();
    expect(within(wantRegion).getByText("Inception")).toBeInTheDocument();
    expect(within(wantRegion).getByText("The Dark Knight")).toBeInTheDocument();

    const gridFilter = within(wantRegion).getByLabelText("Filter Want to watch");
    await userEvent.type(gridFilter, "dark");
    expect(within(wantRegion).getByText("1 of 2")).toHaveClass("list-section-count");
    expect(within(wantRegion).getByText("The Dark Knight")).toBeInTheDocument();
    expect(within(wantRegion).queryByText("Inception")).not.toBeInTheDocument();

    await userEvent.type(gridFilter, "zzz");
    expect(within(wantRegion).getByText(/No films in Want to watch match/)).toBeInTheDocument();
    expect(showLess).toBeEnabled();
    expect(document.getElementById(seeAll.getAttribute("aria-controls") ?? "")).toBeInTheDocument();

    await userEvent.click(showLess);
    expect(wantRegion.querySelector(".reels-rail")).not.toBeInTheDocument();
    expect(wantRegion.querySelector(".personal-grid")).not.toBeInTheDocument();
    expect(within(wantRegion).getByText(/No films in Want to watch match/)).toBeInTheDocument();
    expect(
      within(wantRegion).getByRole("button", { name: "See all Want to watch films" }),
    ).toBeDisabled();

    await userEvent.click(
      within(wantRegion).getByRole("button", { name: "Clear Want to watch filter" }),
    );
    expect(wantRegion.querySelector(".reels-rail")).toBeInTheDocument();
    expect(within(wantRegion).getByText("Inception")).toBeInTheDocument();
    expect(within(wantRegion).getByText("The Dark Knight")).toBeInTheDocument();
  });

  it("averages scored watched entries in the list summary", () => {
    mocks.list.current = {
      ...defaultList(),
      data: [
        view({
          id: 1,
          movie: movieSummary({ id: 1, tmdb_id: 27205, title: "Inception" }),
          status: "want_to_watch",
        }),
        view({
          id: 2,
          movie: movieSummary({ id: 2, tmdb_id: 155, title: "The Dark Knight" }),
          status: "seen",
        }),
        view({
          id: 3,
          movie: movieSummary({ id: 3, tmdb_id: 157336, title: "Interstellar" }),
          status: "watched",
          score: 8,
        }),
        view({
          id: 4,
          movie: movieSummary({ id: 4, tmdb_id: 329865, title: "Arrival" }),
          status: "watched",
          score: 7.5,
        }),
      ],
    };
    renderWithProviders(<ListPage />);

    const summary = within(screen.getByLabelText("List summary"));
    expect(summaryStat(summary, "films")).toBe("4");
    expect(summaryStat(summary, "scored")).toBe("2");
    expect(summaryStat(summary, "average")).toBe("7.8");
  });

  it("shows loading and error states", async () => {
    mocks.list.current = { ...defaultList(), data: undefined, isPending: true };
    const { unmount } = renderWithProviders(<ListPage />);
    expect(screen.getByRole("status")).toHaveTextContent("Opening your list…");
    unmount();

    const refetch = vi.fn();
    mocks.list.current = {
      ...defaultList(),
      data: undefined,
      isError: true,
      error: new Error("API is down."),
      refetch,
    };
    renderWithProviders(<ListPage />);
    expect(screen.getByRole("heading", { name: "My list didn't load." })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetch).toHaveBeenCalledOnce();
  });

  it("lists each entry in its section with counts", () => {
    const watched = view({
      id: 1,
      movie: movieSummary({ id: 3, tmdb_id: 157336, title: "Interstellar" }),
      status: "watched",
      score: 8.5,
    });
    const want = view({
      id: 2,
      movie: movieSummary({ id: 1, tmdb_id: 27205, title: "Inception" }),
      status: "want_to_watch",
    });
    const seen = view({
      id: 3,
      movie: movieSummary({ id: 2, tmdb_id: 155, title: "The Dark Knight" }),
      status: "seen",
    });
    mocks.list.current = { ...defaultList(), data: [want, seen, watched] };
    renderWithProviders(<ListPage />);

    const wantRegion = screen.getByRole("region", { name: "Want to watch" });
    const seenRegion = screen.getByRole("region", { name: "Seen" });
    const watchedRegion = screen.getByRole("region", { name: "Watched" });
    expect(within(wantRegion).getByText("Inception")).toBeInTheDocument();
    expect(within(seenRegion).getByText("The Dark Knight")).toBeInTheDocument();
    expect(within(watchedRegion).getByText("Interstellar")).toBeInTheDocument();
    expect(within(watchedRegion).getByText("8.5")).toBeInTheDocument();
    expect(within(watchedRegion).getByText("Your score")).toBeInTheDocument();

    const summary = within(screen.getByLabelText("List summary"));
    expect(summaryStat(summary, "films")).toBe("3");
    expect(summaryStat(summary, "scored")).toBe("1");
    expect(summaryStat(summary, "average")).toBe("8.5");
  });

  it("marks wanted entries seen and removes entries", async () => {
    mocks.list.current = {
      ...defaultList(),
      data: [
        view({
          id: 1,
          movie: movieSummary({ id: 1, tmdb_id: 27205, title: "Inception" }),
          status: "want_to_watch",
        }),
      ],
    };
    renderWithProviders(<ListPage />);

    await userEvent.click(screen.getByRole("button", { name: "Mark seen: Inception" }));
    expect(mocks.setEntry).toHaveBeenCalledWith({
      target: { movieId: 1 },
      status: "seen",
    });

    await userEvent.click(screen.getByRole("button", { name: "Remove Inception from My list" }));
    expect(mocks.deleteEntry).toHaveBeenCalledWith(1);
    expect(mocks.showToast).toHaveBeenCalledWith(
      "Removed Inception from My list.",
      expect.objectContaining({ label: "Undo" }),
    );
  });

  it("restores a removed entry through the undo toast", async () => {
    mocks.list.current = {
      ...defaultList(),
      data: [
        view({
          id: 1,
          movie: movieSummary({ id: 3, tmdb_id: 157336, title: "Interstellar" }),
          status: "watched",
          score: 8.5,
        }),
      ],
    };
    renderWithProviders(<ListPage />);

    await userEvent.click(screen.getByRole("button", { name: "Remove Interstellar from My list" }));
    expect(mocks.deleteEntry).toHaveBeenCalledWith(3);
    const action = mocks.showToast.mock.calls[0]?.[1] as {
      label: string;
      onClick: () => void;
    };
    expect(action.label).toBe("Undo");
    action.onClick();

    await waitFor(() =>
      expect(mocks.setEntry).toHaveBeenCalledWith({
        target: { movieId: 3 },
        status: "watched",
        score: 8.5,
      }),
    );
  });

  it("only locks the card being scored while editing", async () => {
    mocks.list.current = {
      ...defaultList(),
      data: [
        view({
          id: 1,
          movie: movieSummary({ id: 1, tmdb_id: 27205, title: "Inception" }),
          status: "want_to_watch",
        }),
        view({
          id: 2,
          movie: movieSummary({ id: 2, tmdb_id: 155, title: "The Dark Knight" }),
          status: "want_to_watch",
        }),
      ],
    };
    renderWithProviders(<ListPage />);

    await userEvent.click(screen.getByRole("button", { name: "Score Inception" }));
    expect(screen.getByLabelText("Score for Inception")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Mark seen: Inception" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Mark seen: The Dark Knight" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Remove Inception from My list" })).toBeDisabled();

    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("button", { name: "Mark seen: Inception" })).toBeEnabled();
  });

  it("opens and closes film details from a card", async () => {
    mocks.list.current = {
      ...defaultList(),
      data: [
        view({
          id: 1,
          movie: movieSummary({ id: 3, tmdb_id: 157336, title: "Interstellar" }),
          status: "watched",
          score: 8.5,
        }),
      ],
    };
    renderWithProviders(<ListPage />);

    await userEvent.click(screen.getByRole("button", { name: "Details for Interstellar" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("heading", { name: "Interstellar" })).toBeInTheDocument();
    expect(within(dialog).getByText("8.5 your score")).toBeInTheDocument();
    expect(within(dialog).getByRole("heading", { name: "My list" })).toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("focuses the add search from the Want to watch add tile", async () => {
    mocks.list.current = {
      ...defaultList(),
      data: [
        view({
          id: 1,
          movie: movieSummary({ id: 1, tmdb_id: 27205, title: "Inception" }),
          status: "want_to_watch",
        }),
      ],
    };
    renderWithProviders(<ListPage />);

    await userEvent.click(screen.getByRole("button", { name: /Add a film/ }));
    expect(screen.getByLabelText("Search titles to add to My list")).toHaveFocus();
  });

  it("dismisses the add search on Escape and outside pointer down", async () => {
    renderWithProviders(<ListPage />);
    const input = screen.getByLabelText("Search titles to add to My list");
    await userEvent.type(input, "dune");
    expect(screen.getByText(/No matches for/)).toBeInTheDocument();

    fireEvent.keyDown(input, { key: "Escape" });
    expect(input).toHaveValue("");
    expect(screen.queryByText(/No matches for/)).not.toBeInTheDocument();

    await userEvent.type(input, "dune");
    expect(screen.getByText(/No matches for/)).toBeInTheDocument();
    fireEvent.pointerDown(document.body);
    expect(input).toHaveValue("");
    expect(screen.queryByText(/No matches for/)).not.toBeInTheDocument();
  });

  it("shows loading and empty states for the add search", async () => {
    mocks.search.current = {
      data: undefined,
      isPending: true,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    const { unmount } = renderWithProviders(<ListPage />);
    await userEvent.type(screen.getByLabelText("Search titles to add to My list"), "dune");
    expect(screen.getByRole("status")).toHaveTextContent("Searching the catalogue…");
    unmount();

    mocks.search.current = {
      data: [],
      isPending: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    renderWithProviders(<ListPage />);
    await userEvent.type(screen.getByLabelText("Search titles to add to My list"), "zzz");
    expect(screen.getByText(/No matches for/)).toBeInTheDocument();
  });

  it("shows an add-search error and retries the search", async () => {
    const refetch = vi.fn();
    mocks.search.current = {
      data: undefined,
      isPending: false,
      isError: true,
      error: new ApiError("Search is down.", "tmdb_unavailable", 503),
      refetch,
    };
    renderWithProviders(<ListPage />);

    await userEvent.type(screen.getByLabelText("Search titles to add to My list"), "dune");
    expect(screen.getByRole("alert")).toHaveTextContent("Movie search is offline.");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetch).toHaveBeenCalledOnce();
  });

  it("shows add failures and clears the error when the query changes", async () => {
    mocks.search.current = {
      data: [
        {
          key: "movie:693134",
          tmdbId: 693134,
          movieId: 1,
          title: "Dune",
          year: "2024",
          poster: null,
          mediaType: "movie",
          overview: "",
          tmdbScore: null,
        },
      ],
      isPending: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    mocks.setEntry.mockRejectedValue(new ApiError("Couldn't add.", "server_error", 500));
    renderWithProviders(<ListPage />);

    const input = screen.getByLabelText("Search titles to add to My list");
    await userEvent.type(input, "dune");
    await userEvent.click(screen.getByRole("button", { name: "Add Dune to Want to watch" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't add.");
    expect(screen.getByRole("button", { name: "Add Dune to Want to watch" })).toBeEnabled();

    fireEvent.change(input, { target: { value: "dune 2" } });
    expect(screen.queryByText("Couldn't add.")).not.toBeInTheDocument();
  });

  it("scores seen entries inline and moves them to watched", async () => {
    mocks.list.current = {
      ...defaultList(),
      data: [
        view({
          id: 1,
          movie: movieSummary({ id: 2, tmdb_id: 155, title: "The Dark Knight" }),
          status: "seen",
        }),
      ],
    };
    renderWithProviders(<ListPage />);

    await userEvent.click(screen.getByRole("button", { name: "Score The Dark Knight" }));
    expect(screen.getByLabelText("Score for The Dark Knight")).toHaveValue("8");
    fireEvent.change(screen.getByLabelText("Score for The Dark Knight"), {
      target: { value: "9.0" },
    });
    await userEvent.click(screen.getByRole("button", { name: "Save score" }));

    await waitFor(() =>
      expect(mocks.setEntry).toHaveBeenCalledWith({
        target: { movieId: 2 },
        status: "watched",
        score: 9,
      }),
    );
  });

  it("edits watched scores inline and clears the score back to seen", async () => {
    mocks.list.current = {
      ...defaultList(),
      data: [
        view({
          id: 1,
          movie: movieSummary({ id: 3, tmdb_id: 157336, title: "Interstellar" }),
          status: "watched",
          score: 8,
        }),
      ],
    };
    renderWithProviders(<ListPage />);

    await userEvent.click(screen.getByRole("button", { name: "Edit score for Interstellar" }));
    const range = screen.getByLabelText("Score for Interstellar");
    expect(range).toHaveValue("8");
    fireEvent.change(range, { target: { value: "9.5" } });
    await userEvent.click(screen.getByRole("button", { name: "Save score" }));
    await waitFor(() =>
      expect(mocks.setEntry).toHaveBeenCalledWith({
        target: { movieId: 3 },
        status: "watched",
        score: 9.5,
      }),
    );

    mocks.setEntry.mockClear();
    await userEvent.click(
      screen.getByRole("button", { name: "Clear score for Interstellar and mark seen" }),
    );
    expect(mocks.setEntry).toHaveBeenCalledWith({
      target: { movieId: 3 },
      status: "seen",
    });
  });

  it("moves seen entries back to Want to watch", async () => {
    mocks.list.current = {
      ...defaultList(),
      data: [
        view({
          id: 1,
          movie: movieSummary({ id: 2, tmdb_id: 155, title: "The Dark Knight" }),
          status: "seen",
        }),
      ],
    };
    renderWithProviders(<ListPage />);

    await userEvent.click(
      screen.getByRole("button", { name: "Move The Dark Knight to Want to watch" }),
    );

    expect(mocks.setEntry).toHaveBeenCalledWith({
      target: { movieId: 2 },
      status: "want_to_watch",
    });
  });

  it("adds titles from the My list search, including TMDB-only results", async () => {
    mocks.search.current = {
      data: [
        {
          key: "series:1399",
          tmdbId: 1399,
          movieId: null,
          title: "Game of Thrones",
          year: "2011",
          poster: null,
          mediaType: "series",
          overview: "",
          tmdbScore: null,
        },
      ],
      isPending: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    renderWithProviders(<ListPage />);

    await userEvent.type(screen.getByLabelText("Search titles to add to My list"), "thrones");
    await userEvent.click(
      screen.getByRole("button", { name: "Add Game of Thrones to Want to watch" }),
    );

    expect(mocks.setEntry).toHaveBeenCalledWith({
      target: { tmdbId: 1399, mediaType: "series" },
      status: "want_to_watch",
    });
  });

  it("resets shelf filter and expanded state when the shelf becomes empty", async () => {
    mocks.list.current = {
      ...defaultList(),
      data: [
        view({
          id: 1,
          movie: movieSummary({ id: 1, tmdb_id: 27205, title: "Inception" }),
          status: "want_to_watch",
        }),
      ],
    };
    const { rerender } = renderWithProviders(<ListPage />);
    const wantRegion = screen.getByRole("region", { name: "Want to watch" });
    await userEvent.click(
      within(wantRegion).getByRole("button", { name: "See all Want to watch films" }),
    );
    await userEvent.type(within(wantRegion).getByLabelText("Filter Want to watch"), "zzz");

    mocks.list.current = defaultList();
    rerender(<ListPage />);
    await waitFor(() =>
      expect(screen.queryByLabelText("Filter Want to watch")).not.toBeInTheDocument(),
    );

    mocks.list.current = {
      ...defaultList(),
      data: [
        view({
          id: 2,
          movie: movieSummary({ id: 2, tmdb_id: 155, title: "The Dark Knight" }),
          status: "want_to_watch",
        }),
      ],
    };
    rerender(<ListPage />);
    const freshWant = screen.getByRole("region", { name: "Want to watch" });
    expect(within(freshWant).getByLabelText("Filter Want to watch")).toHaveValue("");
    expect(freshWant.querySelector(".reels-rail")).toBeInTheDocument();
    expect(
      within(freshWant).getByRole("button", { name: "See all Want to watch films" }),
    ).toHaveAttribute("aria-expanded", "false");
  });

  it("shows action errors from mutations", async () => {
    mocks.list.current = {
      ...defaultList(),
      data: [
        view({
          id: 1,
          movie: movieSummary({ id: 1, tmdb_id: 27205, title: "Inception" }),
          status: "want_to_watch",
        }),
      ],
    };
    mocks.deleteEntry.mockRejectedValue(new ApiError("Couldn't remove.", "server_error", 500));
    renderWithProviders(<ListPage />);

    await userEvent.click(screen.getByRole("button", { name: "Remove Inception from My list" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't remove.");
  });
});
