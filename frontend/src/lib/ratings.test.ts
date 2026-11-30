import { describe, expect, it } from "vitest";

import { movieDetail } from "../test/fixtures";
import { movieDetailToView } from "./adapters";
import { movieRatingSources } from "./ratings";

function view(overrides: Parameters<typeof movieDetail>[0] = {}) {
  return movieDetailToView(movieDetail(overrides));
}

function source(movie: ReturnType<typeof view>, label: string) {
  return movieRatingSources(movie).find((entry) => entry.label === label);
}

describe("movieRatingSources", () => {
  it("links series to TMDB TV pages", () => {
    const tmdb = source(view({ media_type: "series", tmdb_id: 1399 }), "TMDB");

    expect(tmdb?.url).toBe("https://www.themoviedb.org/tv/1399");
  });

  it("links movies to TMDB movie pages", () => {
    const tmdb = source(view({ media_type: "movie", tmdb_id: 27205 }), "TMDB");

    expect(tmdb?.url).toBe("https://www.themoviedb.org/movie/27205");
  });

  it("falls back from an unsafe IMDb URL to the IMDb id", () => {
    const imdb = source(
      view({ imdb_id: "tt1375666", imdb_url: "javascript:alert(1)" }),
      "IMDb",
    );

    expect(imdb?.url).toBe("https://www.imdb.com/title/tt1375666");
  });

  it("falls back to an IMDb title search when there is no id", () => {
    const imdb = source(
      view({ imdb_id: null, imdb_url: null, title: "A Film & A Sequel" }),
      "IMDb",
    );

    expect(imdb?.url).toBe("https://www.imdb.com/find/?q=A%20Film%20%26%20A%20Sequel");
  });

  it("drops the TMDB source when there is no id and no score", () => {
    expect(source(view({ tmdb_id: null, tmdb_score: null }), "TMDB")).toBeUndefined();
  });

  it("falls back to search URLs for RT and Filmweb", () => {
    const movie = view({
      title: "A Film",
      rottentomato_url: "javascript:alert(1)",
      filmweb_url: "data:text/html,hi",
    });

    expect(source(movie, "RT")?.url).toBe(
      "https://www.rottentomatoes.com/search?search=A%20Film",
    );
    expect(source(movie, "Filmweb")?.url).toBe("https://www.filmweb.pl/search?q=A%20Film");
  });

  it("uses the stored external URLs when they are safe", () => {
    const movie = view({
      rottentomato_url: "https://www.rottentomatoes.com/m/inception",
      filmweb_url: "https://www.filmweb.pl/film/Inception-2010-123",
    });

    expect(source(movie, "RT")?.url).toBe("https://www.rottentomatoes.com/m/inception");
    expect(source(movie, "Filmweb")?.url).toBe(
      "https://www.filmweb.pl/film/Inception-2010-123",
    );
  });
});
