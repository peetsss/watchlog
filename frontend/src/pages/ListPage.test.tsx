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
  useMovieDetail: () => ({ data: undefined, isPending: false }),
}));

vi.mock("../state/Toast", () => ({
  useToast: () => ({ showToast: mocks.showToast }),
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
    mocks.setEntry.mockReset();
    mocks.setEntry.mockResolvedValue(undefined);
    mocks.deleteEntry.mockReset();
    mocks.deleteEntry.mockResolvedValue(undefined);
    mocks.showToast.mockReset();
  });

  it("shows the three sections with counts, empty hints and a link to Search", () => {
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
    expect(screen.getByRole("link", { name: "Add a movie" })).toHaveAttribute(
      "href",
      "/search?from=list",
    );
    expect(screen.queryByLabelText("Search titles to add to My list")).not.toBeInTheDocument();
    expect(
      screen.getByText("Nothing queued yet. Use Add a movie to search the catalog."),
    ).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/\bfilms?\b/i);

    const summary = within(screen.getByLabelText("List summary"));
    expect(summaryStat(summary, "movies")).toBe("0");
    expect(summaryStat(summary, "scored")).toBe("0");
    expect(summaryStat(summary, "average")).toBe("—");
  });

  it("uses singular movie copy and movie tooltips for a single entry", () => {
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

    const summary = within(screen.getByLabelText("List summary"));
    expect(summaryStat(summary, "movie")).toBe("1");
    expect(summary.queryByText("movies")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Score Inception" })).toHaveAttribute(
      "title",
      "Score this movie",
    );
    expect(document.body.textContent).not.toMatch(/\bfilms?\b/i);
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
    expect(within(wantRegion).getByText(/No movies in Want to watch match/)).toHaveClass(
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

    const seenFilter = within(seenRegion).getByLabelText("Filter Seen");
    await userEvent.type(seenFilter, "{Escape}");
    expect(seenFilter).toHaveValue("");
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
    expect(
      within(wantRegion).getByRole("link", { name: "Add a movie — Search the catalog" }),
    ).toHaveAttribute("href", "/search?from=list");

    const seeAll = within(wantRegion).getByRole("button", { name: "See all Want to watch movies" });
    expect(seeAll).toHaveAttribute("aria-expanded", "false");
    expect(document.getElementById(seeAll.getAttribute("aria-controls") ?? "")).toBeInTheDocument();
    await userEvent.click(seeAll);

    const showLess = within(wantRegion).getByRole("button", { name: "Show less of Want to watch" });
    expect(showLess).toHaveAttribute("aria-expanded", "true");
    expect(wantRegion.querySelector(".personal-grid")).toBeInTheDocument();
    expect(wantRegion.querySelector(".reels-rail")).not.toBeInTheDocument();
    expect(
      within(wantRegion).queryByRole("link", { name: "Add a movie — Search the catalog" }),
    ).not.toBeInTheDocument();
    expect(within(wantRegion).getByText("Inception")).toBeInTheDocument();
    expect(within(wantRegion).getByText("The Dark Knight")).toBeInTheDocument();

    const gridFilter = within(wantRegion).getByLabelText("Filter Want to watch");
    await userEvent.type(gridFilter, "dark");
    expect(within(wantRegion).getByText("1 of 2")).toHaveClass("list-section-count");
    expect(within(wantRegion).getByText("The Dark Knight")).toBeInTheDocument();
    expect(within(wantRegion).queryByText("Inception")).not.toBeInTheDocument();

    await userEvent.type(gridFilter, "zzz");
    expect(within(wantRegion).getByText(/No movies in Want to watch match/)).toBeInTheDocument();
    expect(showLess).toBeEnabled();
    expect(document.getElementById(seeAll.getAttribute("aria-controls") ?? "")).toBeInTheDocument();

    await userEvent.click(showLess);
    expect(wantRegion.querySelector(".reels-rail")).not.toBeInTheDocument();
    expect(wantRegion.querySelector(".personal-grid")).not.toBeInTheDocument();
    expect(within(wantRegion).getByText(/No movies in Want to watch match/)).toBeInTheDocument();
    expect(
      within(wantRegion).getByRole("button", { name: "See all Want to watch movies" }),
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
    expect(summaryStat(summary, "movies")).toBe("4");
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
    expect(summaryStat(summary, "movies")).toBe("3");
    expect(summaryStat(summary, "scored")).toBe("1");
    expect(summaryStat(summary, "average")).toBe("8.5");
  });

  it("renders Premiere card badges, byline and synopsis for each status", () => {
    mocks.list.current = {
      ...defaultList(),
      data: [
        view({
          id: 1,
          movie: movieSummary({
            id: 1,
            tmdb_id: 27205,
            title: "Inception",
            director: "Christopher Nolan",
            description: "A thief steals secrets from dreams.",
          }),
          status: "want_to_watch",
        }),
        view({
          id: 2,
          movie: movieSummary({
            id: 2,
            tmdb_id: 155,
            title: "The Dark Knight",
            director: "Christopher Nolan",
            description: "Batman faces the Joker.",
          }),
          status: "seen",
        }),
        view({
          id: 3,
          movie: movieSummary({
            id: 3,
            tmdb_id: 157336,
            title: "Interstellar",
            director: "Christopher Nolan",
            description: "Explorers travel through a wormhole.",
          }),
          status: "watched",
          score: 9,
        }),
      ],
    };
    renderWithProviders(<ListPage />);

    const wantRegion = screen.getByRole("region", { name: "Want to watch" });
    const seenRegion = screen.getByRole("region", { name: "Seen" });
    const watchedRegion = screen.getByRole("region", { name: "Watched" });

    const wantCard = wantRegion.querySelector(".personal-card") as HTMLElement;
    expect(
      within(wantCard).getByText("Want to watch", { selector: "span.reels-status-long" }),
    ).toBeInTheDocument();
    expect(
      within(wantCard).getByText("2010 · 148 min · Action, Science Fiction"),
    ).toBeInTheDocument();
    expect(within(wantCard).getByText("Directed by Christopher Nolan")).toBeInTheDocument();
    expect(within(wantCard).getByText("A thief steals secrets from dreams.")).toBeInTheDocument();

    const seenCard = seenRegion.querySelector(".personal-card") as HTMLElement;
    expect(
      within(seenCard).getByText("Seen", { selector: "span.reels-status-long" }),
    ).toBeInTheDocument();
    expect(within(seenCard).getByText("Batman faces the Joker.")).toBeInTheDocument();

    const watchedCard = watchedRegion.querySelector(".personal-card") as HTMLElement;
    expect(watchedCard.querySelector(".personal-card-score")).toHaveTextContent("9.0");
    expect(within(watchedCard).getByText("Your score")).toBeInTheDocument();
    expect(
      within(watchedCard).getByText("Explorers travel through a wormhole."),
    ).toBeInTheDocument();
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

  it("opens and closes movie details from a card", async () => {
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
    expect(within(dialog).getByRole("heading", { name: "The story" })).toBeInTheDocument();
    expect(within(dialog).getByText("A thief steals secrets from dreams.")).toBeInTheDocument();
    expect(within(dialog).getByRole("heading", { name: "The credits" })).toBeInTheDocument();
    expect(within(dialog).getByText("Director")).toBeInTheDocument();
    expect(within(dialog).getByText("Christopher Nolan")).toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("shows shelf arrows only on overflow and tracks the rail edges", async () => {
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
    const wantRegion = screen.getByRole("region", { name: "Want to watch" });
    const seeAll = within(wantRegion).getByRole("button", { name: "See all Want to watch movies" });
    expect(seeAll).toHaveClass("is-ghost");
    expect(
      within(wantRegion).queryByRole("button", { name: "Scroll Want to watch right" }),
    ).not.toBeInTheDocument();

    const rail = wantRegion.querySelector(".reels-rail") as HTMLDivElement;
    let scrollLeft = 0;
    Object.defineProperty(rail, "clientWidth", { configurable: true, value: 400 });
    Object.defineProperty(rail, "scrollWidth", { configurable: true, value: 900 });
    Object.defineProperty(rail, "scrollLeft", {
      configurable: true,
      get: () => scrollLeft,
      set: (value: number) => {
        scrollLeft = value;
      },
    });
    const scrollBy = vi.fn();
    Object.defineProperty(rail, "scrollBy", { configurable: true, value: scrollBy });
    fireEvent(window, new Event("resize"));

    const left = await within(wantRegion).findByRole("button", {
      name: "Scroll Want to watch left",
    });
    const right = within(wantRegion).getByRole("button", { name: "Scroll Want to watch right" });
    expect(left).toBeDisabled();
    expect(right).toBeEnabled();
    expect(seeAll).not.toHaveClass("is-ghost");

    await userEvent.click(right);
    expect(scrollBy).toHaveBeenCalledWith(expect.objectContaining({ behavior: "smooth" }));

    scrollLeft = 120;
    fireEvent.scroll(rail);
    await waitFor(() => expect(left).toBeEnabled());
    expect(right).toBeEnabled();

    scrollLeft = 500;
    fireEvent.scroll(rail);
    await waitFor(() => expect(right).toBeDisabled());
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

  it("moves watched entries back to Want to watch", async () => {
    mocks.list.current = {
      ...defaultList(),
      data: [
        view({
          id: 1,
          movie: movieSummary({ id: 2, tmdb_id: 155, title: "The Dark Knight" }),
          status: "watched",
          score: 8,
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
      within(wantRegion).getByRole("button", { name: "See all Want to watch movies" }),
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
      within(freshWant).getByRole("button", { name: "See all Want to watch movies" }),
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
