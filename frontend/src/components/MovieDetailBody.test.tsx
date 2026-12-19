import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { movieDetailToView } from "../lib/adapters";
import { movieDetail } from "../test/fixtures";
import { MovieDetailBody } from "./MovieDetailBody";

const movie = movieDetailToView(movieDetail());

function renderBody(overrides: Partial<Parameters<typeof MovieDetailBody>[0]> = {}) {
  return render(
    <MovieDetailBody
      movie={movie}
      detail={movie}
      open
      onOpenChange={vi.fn()}
      description="Movie details"
      eyebrow="Finalist"
      chip={<span>chip</span>}
      beforeStory={<p>before story</p>}
      afterWatch={<p>after watch</p>}
      footer={<button type="button">Close</button>}
      {...overrides}
    />,
  );
}

describe("MovieDetailBody", () => {
  it("renders the shared movie sections and the context slots once", () => {
    renderBody();

    expect(screen.getByText("Inception")).toBeInTheDocument();
    expect(screen.getByText("Finalist")).toBeInTheDocument();
    expect(screen.getByText("chip")).toBeInTheDocument();
    expect(screen.getByText("before story")).toBeInTheDocument();
    expect(screen.getByText("after watch")).toBeInTheDocument();
    expect(screen.getByText("The story")).toBeInTheDocument();
    expect(screen.getByText("The credits")).toBeInTheDocument();
    expect(screen.getAllByText("Christopher Nolan").length).toBeGreaterThan(0);
    expect(screen.getByText("Ratings & links")).toBeInTheDocument();
    expect(screen.getByText("Where to watch")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Close" })).toBeInTheDocument();
  });

  it("keeps the section order below the story", () => {
    renderBody();

    const story = screen.getByText("The story").closest("section");
    const credits = screen.getByText("The credits").closest("section");
    const ratings = screen.getByText("Ratings & links").closest("section");
    const watch = screen.getByText("Where to watch").closest("section");

    expect(story?.nextElementSibling).toBe(credits);
    expect(credits?.nextElementSibling).toBe(ratings);
    expect(ratings?.nextElementSibling).toBe(watch);
  });

  it("keeps the summary director when detail has no director", () => {
    const detail = movieDetailToView(movieDetail({ director: null, writers: "A Writer" }));
    const summary = { ...detail, director: "Summary Director" };

    renderBody({ movie: summary, detail });

    expect(screen.getByText("Summary Director")).toBeInTheDocument();
    expect(screen.getByText("A Writer")).toBeInTheDocument();
  });

  it("shows the top five cast members", () => {
    const detail = movieDetailToView(
      movieDetail({ actors: "One, Two, Three, Four, Five, Six, Seven" }),
    );

    renderBody({ detail });

    expect(screen.getByText("One, Two, Three, Four, Five")).toBeInTheDocument();
    expect(screen.queryByText(/Six/)).not.toBeInTheDocument();
  });

  it("closes through the dialog close button", async () => {
    const onOpenChange = vi.fn();
    renderBody({ onOpenChange });

    await userEvent.click(screen.getByRole("button", { name: "Close movie details" }));

    expect(onOpenChange.mock.calls[0]?.[0]).toBe(false);
  });

  it("shows the credits loader while detail is pending", () => {
    renderBody({ detail: null, creditsPending: true });

    expect(screen.getByText("Loading credits…")).toBeInTheDocument();
  });

  it("bounds the detail backdrop TMDB image", () => {
    renderBody({
      movie: {
        ...movie,
        backdrop: "https://image.tmdb.org/t/p/original/inception.jpg",
      },
    });

    const backdrop = document.querySelector(".detail-backdrop");
    expect(backdrop?.getAttribute("style")).toContain(
      "https://image.tmdb.org/t/p/w780/inception.jpg",
    );
    expect(backdrop?.getAttribute("style")).not.toContain("/original/");
  });
});
