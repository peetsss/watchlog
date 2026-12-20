import { describe, expect, it } from "vitest";
import { movieSummary, personalEntry } from "../../test/fixtures";
import {
  findPersonalEntry,
  personalEntryTarget,
  personalEntryToView,
  personalStatusLabel,
} from "./personal";

function entry(overrides: Parameters<typeof personalEntry>[0] = {}) {
  return personalEntryToView(personalEntry(overrides));
}

describe("personal list model", () => {
  it("finds an entry by local movie id", () => {
    const watchers = entry({
      id: 7,
      movie: movieSummary({ id: 42, tmdb_id: 27205 }),
      status: "watched",
      score: 8.5,
    });

    expect(findPersonalEntry([watchers], { movieId: 42, tmdbId: null, mediaType: "movie" })).toBe(
      watchers,
    );
  });

  it("finds TMDB-only entries by media type and TMDB id", () => {
    const series = entry({
      id: 8,
      movie: movieSummary({ id: 11, tmdb_id: 1399, media_type: "series" }),
    });

    expect(findPersonalEntry([series], { movieId: null, tmdbId: 1399, mediaType: "series" })).toBe(
      series,
    );
    expect(
      findPersonalEntry([series], { movieId: null, tmdbId: 1399, mediaType: "movie" }),
    ).toBeNull();
    expect(
      findPersonalEntry(undefined, { movieId: 11, tmdbId: null, mediaType: "series" }),
    ).toBeNull();
  });

  it("builds write targets from local ids before TMDB identities", () => {
    expect(personalEntryTarget({ movieId: 5, tmdbId: 27205, mediaType: "movie" })).toEqual({
      movieId: 5,
    });
    expect(personalEntryTarget({ movieId: null, tmdbId: 1399, mediaType: "series" })).toEqual({
      tmdbId: 1399,
      mediaType: "series",
    });
    expect(personalEntryTarget({ movieId: null, tmdbId: null, mediaType: "movie" })).toBeNull();
  });

  it("labels statuses for the UI", () => {
    expect(personalStatusLabel("want_to_watch")).toBe("Want to watch");
    expect(personalStatusLabel("seen")).toBe("Seen");
    expect(personalStatusLabel("watched")).toBe("Watched");
  });
});
