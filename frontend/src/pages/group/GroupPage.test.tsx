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
});
