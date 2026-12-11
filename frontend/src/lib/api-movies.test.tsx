import { QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./api")>();
  return {
    ...actual,
    api: {
      GET: vi.fn(),
      POST: vi.fn(),
    },
  };
});

import { createTestQueryClient } from "../test/render";
import { api } from "./api";
import { recordSearchEvent, useMovieSearch } from "./api-movies";

const get = vi.mocked(api.GET);
const post = vi.mocked(api.POST);

function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={createTestQueryClient()}>{children}</QueryClientProvider>;
}

function emptySearch() {
  return {
    data: { movies: [] },
    response: new Response(null, { status: 200 }),
  } as never;
}

describe("useMovieSearch", () => {
  beforeEach(() => {
    get.mockReset();
  });

  it("passes the year filter to the request", async () => {
    get.mockResolvedValue(emptySearch());

    const { result } = renderHook(() => useMovieSearch("dune", 2021), { wrapper });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(get).toHaveBeenCalledWith("/api/movies/search", {
      params: { query: { q: "dune", year: 2021 } },
    });
  });

  it("omits the year when none is selected", async () => {
    get.mockResolvedValue(emptySearch());

    const { result } = renderHook(() => useMovieSearch("dune", null), { wrapper });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(get).toHaveBeenCalledWith("/api/movies/search", {
      params: { query: { q: "dune", year: undefined } },
    });
  });
});

describe("recordSearchEvent", () => {
  beforeEach(() => {
    post.mockReset();
  });

  it("posts the interaction body", async () => {
    post.mockResolvedValue({
      data: undefined,
      response: new Response(null, { status: 204 }),
    } as never);
    const event = {
      event_type: "click" as const,
      query: "dune",
      movie_id: 1,
      tmdb_id: 2,
      media_type: "movie" as const,
      position: 0,
    };

    await recordSearchEvent(event);

    expect(post).toHaveBeenCalledWith("/api/movies/search/events", { body: event });
  });
});
