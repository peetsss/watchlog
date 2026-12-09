import { describe, expect, it } from "vitest";
import { groupFilm, movieSummary } from "../test/fixtures";
import { groupFilmToView } from "./adapters";
import { groupStats, selectVisibleFilms } from "./group-view";

function film(
  id: number,
  title: string,
  status: "up_next" | "watched",
  clubScore: number | null,
  {
    director = "Someone",
    scoreCount = clubScore === null ? 0 : 1,
    genres = "Drama",
  }: { director?: string | null; scoreCount?: number; genres?: string } = {},
) {
  return groupFilmToView(
    groupFilm({
      id,
      movie: movieSummary({ title, director, genres }),
      status,
      club_score: clubScore,
      score_count: scoreCount,
    }),
  );
}

const upNext = film(1, "Alpha", "up_next", null, { director: "Nolan", scoreCount: 2 });
const watched = film(2, "Beta", "watched", 8, {
  director: "Villeneuve",
  scoreCount: 3,
  genres: "Science Fiction",
});
const alsoNull = film(3, "Gamma", "watched", null, { director: "Nolan", scoreCount: 1 });

describe("groupStats", () => {
  it("prefers returned statistics and sums every film score count", () => {
    expect(
      groupStats([upNext, watched], {
        filmCount: 10,
        watchedCount: 6,
        upNextCount: 4,
        memberCount: 2,
        averageScore: 7.5,
      }),
    ).toEqual({ total: 10, upNext: 4, watched: 6, average: 7.5, scoreCount: 5 });
  });

  it("falls back to the films when statistics are missing", () => {
    expect(groupStats([upNext, watched], null)).toEqual({
      total: 2,
      upNext: 1,
      watched: 1,
      average: null,
      scoreCount: 5,
    });
    expect(groupStats([upNext, watched], undefined)).toEqual(groupStats([upNext, watched], null));
  });

  it("keeps zero returned statistics", () => {
    expect(
      groupStats([], {
        filmCount: 0,
        watchedCount: 0,
        upNextCount: 0,
        memberCount: 0,
        averageScore: 0,
      }),
    ).toEqual({ total: 0, upNext: 0, watched: 0, average: 0, scoreCount: 0 });
  });
});

describe("selectVisibleFilms", () => {
  it("filters by status", () => {
    expect(
      selectVisibleFilms([upNext, watched], { filter: "watched", query: "", sort: "recent" }),
    ).toEqual([watched]);
    expect(
      selectVisibleFilms([upNext, watched], { filter: "up_next", query: "", sort: "recent" }),
    ).toEqual([upNext]);
  });

  it("searches title, director and genres without matching a null director", () => {
    expect(
      selectVisibleFilms([upNext, watched], { filter: "all", query: "alpha", sort: "recent" }),
    ).toEqual([upNext]);
    expect(
      selectVisibleFilms([upNext, watched, alsoNull], {
        filter: "all",
        query: "  nolan  ",
        sort: "recent",
      }),
    ).toEqual([upNext, alsoNull]);
    expect(
      selectVisibleFilms([upNext, watched], {
        filter: "all",
        query: "science fiction",
        sort: "recent",
      }),
    ).toEqual([watched]);
    expect(
      selectVisibleFilms([film(4, "No Director", "up_next", null, { director: null })], {
        filter: "all",
        query: "null",
        sort: "recent",
      }),
    ).toEqual([]);
  });

  it("ands the filter and the query", () => {
    expect(
      selectVisibleFilms([upNext, watched], { filter: "watched", query: "alpha", sort: "recent" }),
    ).toEqual([]);
  });

  it("sorts by title", () => {
    expect(
      selectVisibleFilms([watched, upNext], { filter: "all", query: "", sort: "title" }),
    ).toEqual([upNext, watched]);
  });

  it("sorts by score with nulls last and a title tie-break", () => {
    const zeta = film(5, "Zeta", "watched", 8, { scoreCount: 1 });
    const eta = film(6, "Eta", "watched", 8, { scoreCount: 1 });

    expect(
      selectVisibleFilms([upNext, alsoNull, watched], {
        filter: "all",
        query: "",
        sort: "score",
      }),
    ).toEqual([watched, upNext, alsoNull]);
    expect(selectVisibleFilms([zeta, eta], { filter: "all", query: "", sort: "score" })).toEqual([
      eta,
      zeta,
    ]);
  });

  it("keeps the incoming order for the recent sort", () => {
    expect(
      selectVisibleFilms([upNext, watched], { filter: "all", query: "", sort: "recent" }),
    ).toEqual([upNext, watched]);
  });
});
