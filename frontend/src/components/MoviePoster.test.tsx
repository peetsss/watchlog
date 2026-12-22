import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { MoviePoster } from "./MoviePoster";

describe("MoviePoster", () => {
  it("renders a title-bearing typographic fallback when no poster exists", () => {
    const { container } = render(<MoviePoster src={null} title="Inception" />);

    const fallback = container.querySelector(".movie-poster-fallback");
    expect(fallback).toHaveClass("is-typographic");
    expect(fallback?.className).toMatch(/is-(amber|sage|rose|blue)/);
    expect(fallback?.querySelector(".movie-poster-fallback-mark")).toHaveTextContent("I");
    expect(fallback?.querySelector(".movie-poster-fallback-title")).toHaveTextContent("Inception");
  });

  it("falls back when the image fails", () => {
    const { container } = render(<MoviePoster src="/poster.jpg" title="Inception" />);

    fireEvent.error(screen.getByAltText("Inception poster"));

    expect(container.querySelector(".movie-poster-fallback.is-typographic")).toHaveTextContent(
      "Inception",
    );
  });

  it("reserves dimensions and lazy-loads at low priority", () => {
    render(<MoviePoster src="/poster.jpg" title="Inception" />);

    const image = screen.getByAltText("Inception poster");
    expect(image).toHaveAttribute("width", "300");
    expect(image).toHaveAttribute("height", "450");
    expect(image).toHaveAttribute("loading", "lazy");
    expect(image).toHaveAttribute("fetchpriority", "low");
  });

  it("prioritises an above-fold poster", () => {
    render(<MoviePoster src="/poster.jpg" title="Inception" priority />);

    const image = screen.getByAltText("Inception poster");
    expect(image).toHaveAttribute("loading", "eager");
    expect(image).toHaveAttribute("fetchpriority", "high");
  });

  it("bounds TMDB poster URLs to the card width", () => {
    const tmdb = "https://image.tmdb.org/t/p/w500/inception.jpg";
    render(<MoviePoster src={tmdb} title="Inception" />);

    expect(screen.getByAltText("Inception poster")).toHaveAttribute(
      "src",
      "https://image.tmdb.org/t/p/w342/inception.jpg",
    );
  });
});
