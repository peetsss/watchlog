import { render, screen } from "@testing-library/react";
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
      afterCredits={<p>after credits</p>}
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
    expect(screen.getByText("after credits")).toBeInTheDocument();
    expect(screen.getByText("The story")).toBeInTheDocument();
    expect(screen.getByText("The credits")).toBeInTheDocument();
    expect(screen.getAllByText("Christopher Nolan").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Close" })).toBeInTheDocument();
  });

  it("shows the credits loader while detail is pending", () => {
    renderBody({ detail: null, creditsPending: true });

    expect(screen.getByText("Loading credits…")).toBeInTheDocument();
  });
});
