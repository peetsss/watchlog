import { describe, expect, it, vi } from "vitest";

vi.mock("../lib/api-home", () => ({
  useHome: () => ({ isPending: true }),
}));

vi.mock("../lib/api-groups", () => ({
  useFilmScores: () => ({ scores: [] }),
  useGroupCards: () => ({
    data: undefined,
    isPending: true,
    isError: false,
    refetch: vi.fn(),
  }),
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

vi.mock("../lib/api-movies", () => ({
  useMovieDetail: () => ({ data: undefined, isPending: false }),
}));

vi.mock("../lib/api-account", () => ({
  useAccount: () => ({ isPending: true, isError: false, refetch: vi.fn() }),
  changeEmail: vi.fn(),
  changePassword: vi.fn(),
  downloadAccountExport: vi.fn(),
  resendVerification: vi.fn(),
}));

vi.mock("../state/Session", () => ({
  useSession: () => ({ signOut: vi.fn() }),
}));

vi.mock("../state/Toast", () => ({
  useToast: () => ({ showToast: vi.fn() }),
}));

import {
  canonicalHref,
  metaContent,
  OLD_DEFAULT_DESCRIPTION,
  resetPageMetadata,
} from "../test/metadata";
import { renderWithProviders } from "../test/render";
import { AccountPage } from "./AccountPage";
import { GroupsPage } from "./GroupsPage";
import { HubPage } from "./HubPage";
import { ListPage } from "./ListPage";

const pages = [
  {
    route: "/",
    title: "Home · watchlog",
    Component: HubPage,
    indexable: true,
  },
  {
    route: "/groups",
    title: "Groups · watchlog",
    Component: GroupsPage,
    indexable: true,
  },
  {
    route: "/list",
    title: "My list · watchlog",
    Component: ListPage,
    indexable: false,
  },
  {
    route: "/account",
    title: "Account · watchlog",
    Component: AccountPage,
    indexable: false,
  },
];

describe("signed-in route metadata", () => {
  it.each(pages)(
    "gives $route its own metadata decision",
    ({ route, title, Component, indexable }) => {
      resetPageMetadata(route);
      const view = renderWithProviders(<Component />, { route });

      try {
        expect(document.title).toBe(title);
        const description = metaContent("name", "description");
        expect(description).toBeTruthy();
        expect(description).not.toBe(OLD_DEFAULT_DESCRIPTION);
        if (indexable) {
          expect(metaContent("name", "robots")).toBeNull();
          expect(canonicalHref()).toBe(`https://watchlog.org${route === "/" ? "/" : route}`);
        } else {
          expect(metaContent("name", "robots")).toBe("noindex");
          expect(canonicalHref()).toBeNull();
          expect(metaContent("property", "og:url")).toBeNull();
        }
      } finally {
        view.unmount();
        resetPageMetadata();
      }
    },
  );

  it("gives each signed-in route a unique description", () => {
    const descriptions = pages.map(({ route, Component }) => {
      resetPageMetadata(route);
      const view = renderWithProviders(<Component />, { route });
      try {
        return metaContent("name", "description") ?? "";
      } finally {
        view.unmount();
      }
    });

    expect(new Set(descriptions).size).toBe(pages.length);
    resetPageMetadata();
  });
});
