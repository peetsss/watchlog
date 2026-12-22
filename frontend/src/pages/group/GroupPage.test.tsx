import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("./useGroupScreen", () => ({
  useGroupScreen: vi.fn(),
}));

vi.mock("../../lib/api-groups", () => ({
  useSetFilmScore: () => ({ mutateAsync: vi.fn() }),
  getGroupInviteLink: vi.fn(),
}));

vi.mock("../../state/Toast", () => ({
  useToast: () => ({ showToast: vi.fn() }),
}));

vi.mock("./GroupFilmSheet", () => ({ GroupFilmSheet: () => null }));
vi.mock("./GroupScoreDialog", () => ({ GroupScoreDialog: () => null }));
vi.mock("../../components/StartNightDialog", () => ({ StartNightDialog: () => null }));

import { groupFilmToView } from "../../lib/model";
import { groupFilm, movieSummary } from "../../test/fixtures";
import {
  canonicalHref,
  metaContent,
  OLD_DEFAULT_DESCRIPTION,
  resetPageMetadata,
} from "../../test/metadata";
import { renderWithProviders } from "../../test/render";
import { GroupPage } from "./GroupPage";
import { useGroupScreen } from "./useGroupScreen";

const useGroupScreenMock = vi.mocked(useGroupScreen);

function screenState(
  group: {
    id: string;
    name: string;
    description: string;
    members: [];
    memberCount: number;
    activeLobby: null;
  } | null,
  loading = false,
  overrides: Record<string, unknown> = {},
) {
  return {
    group,
    films: [],
    visibleFilms: [],
    stats: { total: 0, upNext: 0, watched: 0, average: null, scoreCount: 0 },
    filter: "all",
    setFilter: vi.fn(),
    query: "",
    setQuery: vi.fn(),
    sort: "recent",
    setSort: vi.fn(),
    loading,
    error: null,
    retry: vi.fn(),
    ...overrides,
  } as never;
}

function renderGroup(route = "/groups/group-1") {
  return renderWithProviders(<GroupPage />, { route });
}

describe("GroupPage metadata", () => {
  it("uses fallback metadata while loading and updates when the group arrives", () => {
    resetPageMetadata("/groups/group-1");
    useGroupScreenMock.mockReturnValue(screenState(null, true));
    const { rerender } = renderGroup();

    expect(document.title).toBe("Group · watchlog");
    const fallbackDescription = metaContent("name", "description");
    expect(fallbackDescription).not.toBe(OLD_DEFAULT_DESCRIPTION);
    expect(fallbackDescription).toMatch(/watchlog group/i);
    expect(metaContent("name", "robots")).toBeNull();
    expect(canonicalHref()).toBe("https://watchlog.org/groups/group-1");

    useGroupScreenMock.mockReturnValue(
      screenState({
        id: "group-1",
        name: "Friday Film Club",
        description: "",
        members: [],
        memberCount: 0,
        activeLobby: null,
      }),
    );
    rerender(<GroupPage />);

    expect(document.title).toBe("Friday Film Club · watchlog");
    expect(metaContent("name", "description")).toContain("Friday Film Club");
    expect(metaContent("name", "description")).not.toBe(fallbackDescription);
    resetPageMetadata();
  });

  it("prioritises the first three watchlist posters and lazy-loads later cards", () => {
    const films = Array.from({ length: 5 }, (_, index) =>
      groupFilmToView(
        groupFilm({
          id: 10 + index,
          movie: movieSummary({
            id: index + 1,
            tmdb_id: 900 + index,
            title: `Film ${index + 1}`,
            poster_path: `https://image.tmdb.org/t/p/w500/film-${index}.jpg`,
          }),
        }),
      ),
    );
    useGroupScreenMock.mockReturnValue(
      screenState(
        {
          id: "group-1",
          name: "Friday Film Club",
          description: "",
          members: [],
          memberCount: 1,
          activeLobby: null,
        },
        false,
        { films, visibleFilms: films },
      ),
    );
    renderGroup();

    const posters = screen.getAllByAltText(/^Film \d+ poster$/);
    expect(posters).toHaveLength(5);
    posters.forEach((poster, index) => {
      expect(poster).toHaveAttribute("loading", index < 3 ? "eager" : "lazy");
      expect(poster).toHaveAttribute("fetchpriority", index < 3 ? "high" : "low");
    });
  });
});
