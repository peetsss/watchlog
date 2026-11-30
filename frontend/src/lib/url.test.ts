import { describe, expect, it } from "vitest";

import { safeExternalUrl } from "./url";

describe("safeExternalUrl", () => {
  it.each([
    "https://example.com/path?q=1",
    "http://example.com/",
  ])("accepts http(s) URL: %s", (value) => {
    expect(safeExternalUrl(value)).toBe(value);
  });

  it.each([
    null,
    "",
    "javascript:alert(1)",
    "data:text/html,<p>hi</p>",
    "not a url",
  ])("rejects unsafe or invalid value: %s", (value) => {
    expect(safeExternalUrl(value)).toBeNull();
  });
});
