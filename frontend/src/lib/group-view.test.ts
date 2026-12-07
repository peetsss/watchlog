import { describe, expect, it } from "vitest";
import { groupFilm, movieSummary } from "../test/fixtures";
import { groupFilmToView } from "./adapters";
import { groupStats, selectVisibleFilms } from "./group-view";

function film(
  id: number,
  title: string,
  status: "up_next" | "watched",
  clubScore: number | null,
  director = "Someone",
) {
  return groupFilmToView(
    groupFilm({
      id,
      movie: movieSummary({ title, director }),
      status,
      club_score: clubScore,
      score_count: clubScore === null ? 0 : 1,
    }),
  );
}

const upNext = film(1, "Alpha", "up_next", null, "Nolan");
const watched = film(2, "Beta", "watched", 8, "Villeneuve");
const alsoNull = film(3, "Gamma", "watched", null, "Nolan");

describe("groupStats", () => {
  it("prefers returned statistics and keeps the film score count", () => {
    expect(
      groupStats([upNext, watched], {
        filmCount: 10,
        watchedCount: 6,
        upNextCount: 4,
        memberCount: 2,
        averageScore: 7.5,
      }),
    ).toEqual({ total: 10, upNext: 4, watched: 6, average: 7.5, scoreCount: 1 });
  });

  it("falls back to the films when statistics are missing", () => {
    expect(groupStats([upNext, watched], null)).toEqual({
      total: 2,
      upNext: 1,
      watched: 1,
      average: null,
      scoreCount: 1,
    });
  });
});

describe("selectVisibleFilms", () => {
  it("filters by status and searches title, director and genres", () => {
    expect(
      selectVisibleFilms([upNext, watched], { filter: "watched", query: "", sort: "recent" }),
    ).toEqual([watched]);
    expect(
      selectVisibleFilms([upNext, watched], { filter: "all", query: "nolan", sort: "recent" }),
    ).toEqual([upNext]);
    expect(
      selectVisibleFilms([upNext, watched], {
        filter: "all",
        query: "science fiction",
        sort: "recent",
      }),
    ).toEqual([upNext, watched]);
  });

  it("sorts by title and puts unscored films last", () => {
    expect(
      selectVisibleFilms([watched, upNext], { filter: "all", query: "", sort: "title" }),
    ).toEqual([upNext, watched]);
    expect(
      selectVisibleFilms([upNext, alsoNull, watched], {
        filter: "all",
        query: "",
        sort: "score",
      }),
    ).toEqual([watched, upNext, alsoNull]);
  });

  it("keeps the incoming order for the recent sort", () => {
    expect(
      selectVisibleFilms([watched, upNext], { filter: "all", query: "", sort: "recent" }),
    ).toEqual([watched, upNext]);
  });
});
