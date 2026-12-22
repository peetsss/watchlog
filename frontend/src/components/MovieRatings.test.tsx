import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { movieDetailToView } from "../lib/adapters";
import { movieDetail } from "../test/fixtures";
import { MovieRatings } from "./MovieRatings";

const movie = movieDetailToView(movieDetail());

describe("MovieRatings", () => {
  it("keeps labels, values and external-link semantics", () => {
    render(<MovieRatings movie={movie} />);

    expect(screen.getByRole("heading", { name: "Ratings & links" })).toBeInTheDocument();
    const tmdb = screen.getByRole("link", { name: /TMDB/ });
    expect(tmdb).toHaveAttribute("href", "https://www.themoviedb.org/movie/27205");
    expect(tmdb).toHaveAttribute("target", "_blank");
    expect(tmdb).toHaveAttribute("rel", "noopener noreferrer");
    expect(tmdb).toHaveTextContent("8.4");
    expect(screen.getByRole("link", { name: /IMDb/ })).toHaveTextContent("8.8");
  });

  it("omits the link when a source has no url", () => {
    const noTmdbId = movieDetailToView(movieDetail({ tmdb_id: null, imdb_id: null }));
    render(<MovieRatings movie={{ ...noTmdbId, imdbUrl: null, tmdbId: null }} />);

    expect(screen.queryByRole("link", { name: /TMDB/ })).not.toBeInTheDocument();
    expect(screen.getByText("TMDB")).toBeInTheDocument();
  });
});
