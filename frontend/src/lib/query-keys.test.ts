import { describe, expect, it } from "vitest";

import { movieKeys } from "./query-keys";

describe("movieKeys.search", () => {
  it("separates years in the cache key", () => {
    expect(movieKeys.search("dune", 2021)).not.toEqual(movieKeys.search("dune", null));
    expect(movieKeys.search("dune", 2021)).not.toEqual(movieKeys.search("dune", 2022));
  });
});
