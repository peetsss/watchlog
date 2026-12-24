import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../lib/api-groups", () => ({
  useFilmScores: vi.fn(),
}));
vi.mock("../../lib/api-movies", () => ({
  useMovieDetail: vi.fn(),
}));
vi.mock("../../state/Session", () => ({
  useSession: vi.fn(),
}));
vi.mock("../../lib/api-personal", () => ({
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

import { groupFilmToView } from "../../lib/adapters";
import { useFilmScores } from "../../lib/api-groups";
import { useMovieDetail } from "../../lib/api-movies";
import { useSession } from "../../state/Session";
import { groupFilm } from "../../test/fixtures";
import { GroupFilmSheet } from "./GroupFilmSheet";

const useFilmScoresMock = vi.mocked(useFilmScores);
const useMovieDetailMock = vi.mocked(useMovieDetail);
const useSessionMock = vi.mocked(useSession);

const group = {
  id: "group-1",
  name: "Friday Film Club",
  description: "",
  members: [],
  memberCount: 2,
  filmCount: 1,
  activeLobby: null,
};

function film(overrides: Parameters<typeof groupFilm>[0] = {}) {
  return groupFilmToView(groupFilm(overrides));
}

function renderSheet(filmView = film(), onScore = vi.fn()) {
  render(
    <GroupFilmSheet group={group} film={filmView} open onOpenChange={vi.fn()} onScore={onScore} />,
  );
  return onScore;
}

describe("GroupFilmSheet", () => {
  beforeEach(() => {
    useFilmScoresMock.mockReset();
    useMovieDetailMock.mockReset();
    useSessionMock.mockReturnValue({ viewer: { id: "1" } } as never);
    useMovieDetailMock.mockReturnValue({ data: null, isPending: false } as never);
  });

  it("shows the scores loader and the score action", () => {
    useFilmScoresMock.mockReturnValue({
      data: [],
      scores: [],
      isPending: true,
      isError: false,
    } as never);

    renderSheet();

    expect(screen.getByText("Loading scores…")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Score this movie/ })).toBeInTheDocument();
    expect(screen.getByText("In the club")).toBeInTheDocument();
    expect(screen.getByText("Added by alice · 1 Jan 2024")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "My list" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add Inception to Want to watch" })).toBeVisible();
  });

  it("shows a movie-night winner without a lobby creator", () => {
    useFilmScoresMock.mockReturnValue({
      data: [],
      scores: [],
      isPending: false,
      isError: false,
    } as never);

    renderSheet(film({ source: "movie_night", added_by: null }));

    expect(screen.getByText("Winner · 1 Jan 2024")).toBeInTheDocument();
    expect(screen.queryByText(/Added by/)).not.toBeInTheDocument();
  });

  it("renders sorted scores and marks the viewer", async () => {
    const onScore = vi.fn();
    useFilmScoresMock.mockReturnValue({
      data: [
        { person: { id: "1", name: "Alice", short: "AL", color: "#111" }, score: 5 },
        { person: { id: "2", name: "Bob", short: "BO", color: "#222" }, score: 9 },
      ],
      scores: [
        { person: { id: "2", name: "Bob", short: "BO", color: "#222" }, score: 9 },
        { person: { id: "1", name: "Alice", short: "AL", color: "#111" }, score: 5 },
      ],
      isPending: false,
      isError: false,
    } as never);

    renderSheet(
      film({ status: "watched", club_score: 7, score_count: 2, your_score: null }),
      onScore,
    );

    const rows = screen.getAllByRole("listitem").map((node) => node.textContent);
    expect(rows[0]).toContain("Bob");
    expect(rows[1]).toContain("Alice");
    expect(screen.getByText("You")).toBeInTheDocument();
    expect(screen.getAllByText("7.0").length).toBeGreaterThan(0);
    expect(screen.getByText("You haven't added your score yet.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Add your score/ }));
    expect(onScore).toHaveBeenCalledOnce();
  });

  it("surfaces a scores error without hiding the context", () => {
    useFilmScoresMock.mockReturnValue({
      data: [],
      scores: [],
      isPending: false,
      isError: true,
    } as never);

    renderSheet();

    expect(
      screen.getByText("Couldn't load the scores. Try again in a moment."),
    ).toBeInTheDocument();
    expect(screen.getByText("In your groups")).toBeInTheDocument();
  });
  it("hides personal actions from guests", () => {
    useSessionMock.mockReturnValue({ viewer: { id: "2", is_guest: true } } as never);
    useFilmScoresMock.mockReturnValue({
      data: [],
      scores: [],
      isPending: false,
      isError: false,
    } as never);

    renderSheet();

    expect(screen.queryByRole("heading", { name: "My list" })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Add Inception to Want to watch" }),
    ).not.toBeInTheDocument();
  });
});
