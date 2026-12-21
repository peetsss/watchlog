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
}));

vi.mock("../lib/api-personal", () => ({
  usePersonalList: () => mocks.list.current,
  useSetPersonalEntry: () => ({ mutateAsync: mocks.setEntry, isPending: false }),
  useDeletePersonalEntry: () => ({ mutateAsync: mocks.deleteEntry, isPending: false }),
}));

vi.mock("../lib/api-movies", () => ({
  useMovieSearch: () => mocks.search.current,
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
    expect(summary.getAllByText("0")).toHaveLength(2);
    expect(summary.getByText("—")).toBeInTheDocument();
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
    expect(within(seenRegion).getByLabelText("Search Seen")).toBeInTheDocument();
    expect(within(watchedRegion).getByLabelText("Search Watched")).toBeInTheDocument();
    expect(within(wantRegion).queryByLabelText("Search Watched")).not.toBeInTheDocument();
    expect(within(seenRegion).queryByLabelText("Search Watched")).not.toBeInTheDocument();

    const wantSearch = within(wantRegion).getByLabelText("Search Want to watch");
    await userEvent.type(wantSearch, "dark");
    expect(within(wantRegion).getByText("The Dark Knight")).toBeInTheDocument();
    expect(within(wantRegion).queryByText("Inception")).not.toBeInTheDocument();
    expect(within(wantRegion).getByText("2")).toHaveClass("list-section-count");
    expect(within(seenRegion).getByText("Interstellar")).toBeInTheDocument();

    await userEvent.type(wantSearch, "zzz");
    expect(within(wantRegion).getByText(/No films in Want to watch match/)).toHaveClass(
      "list-empty-hint",
    );

    await userEvent.click(
      within(wantRegion).getByRole("button", { name: "Clear Want to watch search" }),
    );
    expect(within(wantRegion).getByText("Inception")).toBeInTheDocument();
    expect(within(wantRegion).getByText("The Dark Knight")).toBeInTheDocument();

    await userEvent.type(within(seenRegion).getByLabelText("Search Seen"), "inter");
    expect(within(seenRegion).getByText("Interstellar")).toBeInTheDocument();
    expect(within(wantRegion).getByText("Inception")).toBeInTheDocument();
  });

  it("expands a section to show all entries and collapses back", async () => {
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

    const seeAll = within(wantRegion).getByRole("button", { name: "See all Want to watch films" });
    expect(seeAll).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(seeAll);

    expect(
      within(wantRegion).getByRole("button", { name: "Show less of Want to watch" }),
    ).toHaveAttribute("aria-expanded", "true");
    expect(wantRegion.querySelector(".personal-grid")).toBeInTheDocument();
    expect(wantRegion.querySelector(".reels-rail")).not.toBeInTheDocument();
    expect(within(wantRegion).getByText("Inception")).toBeInTheDocument();
    expect(within(wantRegion).getByText("The Dark Knight")).toBeInTheDocument();

    await userEvent.click(
      within(wantRegion).getByRole("button", { name: "Show less of Want to watch" }),
    );
    expect(wantRegion.querySelector(".reels-rail")).toBeInTheDocument();
    expect(wantRegion.querySelector(".personal-grid")).not.toBeInTheDocument();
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
    expect(summary.getByText("4")).toBeInTheDocument();
    expect(summary.getByText("7.8")).toBeInTheDocument();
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
    expect(summary.getByText("3")).toBeInTheDocument();
    expect(summary.getByText("8.5")).toBeInTheDocument();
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
