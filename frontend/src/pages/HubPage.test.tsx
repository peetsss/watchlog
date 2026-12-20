import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("../components/JoinDialog", () => ({ JoinDialog: () => null }));
vi.mock("../components/NightDialog", () => ({ NightDialog: () => null }));
vi.mock("../components/StartNightDialog", () => ({ StartNightDialog: () => null }));
vi.mock("../lib/api-groups", () => ({ useFilmScores: () => ({ scores: [] }) }));
vi.mock("../lib/api-home", () => ({
  useHome: () => ({
    data: homeToView(
      homeResponse({
        log: [
          homeLogEntry({ film_id: 10, movie: movieSummary() }),
          homeLogEntry({
            film_id: 11,
            movie: movieSummary({
              id: 2,
              tmdb_id: 949,
              title: "Heat",
              poster_path: "https://image.tmdb.org/t/p/w500/heat.jpg",
            }),
          }),
        ],
      }),
    ),
    isPending: false,
    isError: false,
  }),
}));

import { homeToView } from "../lib/model";
import { homeLogEntry, homeResponse, movieSummary } from "../test/fixtures";
import { renderWithProviders } from "../test/render";
import { HubPage } from "./HubPage";

describe("HubPage image priority", () => {
  it("prioritises the feature log poster and lazy-loads archive posters", () => {
    renderWithProviders(<HubPage />, { route: "/" });

    const feature = screen.getByAltText("Inception poster");
    const archive = screen.getByAltText("Heat poster");
    expect(feature).toHaveAttribute("loading", "eager");
    expect(feature).toHaveAttribute("fetchpriority", "high");
    expect(archive).toHaveAttribute("loading", "lazy");
    expect(archive).toHaveAttribute("fetchpriority", "low");
  });
});
