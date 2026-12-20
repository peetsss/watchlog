import { describe, expect, it } from "vitest";

import { movieKeys, personalKeys } from "./query-keys";

describe("movieKeys.search", () => {
  it("separates years in the cache key", () => {
    expect(movieKeys.search("dune", 2021)).not.toEqual(movieKeys.search("dune", null));
    expect(movieKeys.search("dune", 2021)).not.toEqual(movieKeys.search("dune", 2022));
  });
});

describe("personalKeys", () => {
  it("keeps the personal list under its own root", () => {
    expect(personalKeys.list()).toEqual(["personal", "list"]);
    expect(personalKeys.list()).not.toEqual(movieKeys.all);
  });
});
