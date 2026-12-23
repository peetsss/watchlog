import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../lib/api-movies", () => ({
  useMovieDetail: () => ({ data: undefined, isPending: false }),
}));
vi.mock("../lib/api-personal", () => ({
  usePersonalList: () => ({
    data: [],
    isPending: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useSetPersonalEntry: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useDeletePersonalEntry: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));

import { type PersonalEntryView, personalEntryToView } from "../lib/model/personal";
import { movieSummary, personalEntry } from "../test/fixtures";
import { PersonalMovieSheet } from "./PersonalMovieSheet";

function view(overrides: Parameters<typeof personalEntry>[0] = {}): PersonalEntryView {
  return personalEntryToView(
    personalEntry({
      movie: movieSummary({ id: 1, tmdb_id: 27205, title: "Inception" }),
      ...overrides,
    }),
  );
}

function renderSheet(entry: PersonalEntryView) {
  return render(<PersonalMovieSheet entry={entry} open onOpenChange={vi.fn()} />);
}

describe("PersonalMovieSheet", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("labels a Want to watch entry", () => {
    renderSheet(view({ status: "want_to_watch", score: null }));

    expect(screen.getByText("Want to watch", { selector: "p.eyebrow" })).toBeInTheDocument();
    expect(document.querySelector(".detail-chip")).not.toBeInTheDocument();
  });

  it("labels a Seen entry", () => {
    renderSheet(view({ status: "seen", score: null }));

    expect(screen.getByText("Seen", { selector: "p.eyebrow" })).toBeInTheDocument();
    expect(document.querySelector(".detail-chip")).not.toBeInTheDocument();
  });

  it("labels a Watched entry and shows its score chip", () => {
    renderSheet(view({ status: "watched", score: 8.5 }));

    expect(screen.getByText("Watched", { selector: "p.eyebrow" })).toBeInTheDocument();
    expect(screen.getByText(/8\.5 your score/)).toBeInTheDocument();
  });
});
