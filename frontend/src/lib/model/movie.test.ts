import { describe, expect, it } from "vitest";
import { formatDate, movieMeta } from "./movie";

describe("formatDate", () => {
  it("formats a valid date", () => {
    expect(formatDate("2024-01-01T12:00:00Z")).toBe("1 Jan 2024");
  });

  it("returns an empty string for an invalid date", () => {
    expect(formatDate("not-a-date")).toBe("");
  });
});

describe("movieMeta", () => {
  const movie = {
    year: 2024,
    runtime: 120,
    genres: ["Drama", "Science Fiction", "Mystery"],
    director: "Denis Villeneuve",
  };

  it("formats year, runtime and two genres by default", () => {
    expect(movieMeta(movie)).toBe("2024 · 120 min · Drama, Science Fiction");
  });

  it("can include the director", () => {
    expect(movieMeta(movie, { includeDirector: true })).toBe(
      "2024 · 120 min · Drama, Science Fiction · Dir. Denis Villeneuve",
    );
  });

  it("omits missing values", () => {
    expect(movieMeta({ year: null, runtime: null, genres: [] })).toBe("");
  });
});
