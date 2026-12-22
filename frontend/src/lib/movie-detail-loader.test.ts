import { describe, expect, it, vi } from "vitest";

vi.mock("../components/MovieDetailSheet", () => {
  throw new Error("chunk failed");
});

import { loadMovieDetailSheet, prefetchMovieDetailSheet } from "./movie-detail-loader";

describe("movie detail loader", () => {
  it("surfaces a chunk failure to the lazy boundary and swallows prefetch failures", async () => {
    await expect(loadMovieDetailSheet()).rejects.toThrow();
    expect(() => prefetchMovieDetailSheet()).not.toThrow();
    await Promise.resolve();
    await Promise.resolve();
  });
});
