import { describe, expect, it } from "vitest";

import { ApiError, unwrap } from "./api";

function response(status = 200, headers?: HeadersInit): Response {
  return new Response(null, { status, headers });
}

describe("unwrap", () => {
  it("returns the data for a successful response", async () => {
    await expect(
      unwrap(Promise.resolve({ data: { id: 1 }, response: response() })),
    ).resolves.toEqual({ id: 1 });
  });

  it("uses the API error envelope and Retry-After", async () => {
    const pending = Promise.resolve({
      error: { error: { code: "rate_limited", message: "Slow down." } },
      response: response(429, { "Retry-After": "30" }),
    });

    await expect(unwrap(pending)).rejects.toMatchObject({
      name: "ApiError",
      code: "rate_limited",
      message: "Slow down.",
      status: 429,
      retryAfter: 30,
    });
  });

  it("falls back to a generic message for an unknown error shape", async () => {
    const pending = Promise.resolve({
      error: "not an envelope",
      response: response(500),
    });

    await expect(unwrap(pending)).rejects.toMatchObject({
      code: "request_failed",
      message: "Request failed with status 500.",
      status: 500,
      retryAfter: null,
    });
  });

  it("ignores an invalid Retry-After", async () => {
    const pending = Promise.resolve({
      error: { error: { code: "busy" } },
      response: response(503, { "Retry-After": "later" }),
    });

    await expect(unwrap(pending)).rejects.toMatchObject({
      code: "busy",
      retryAfter: null,
    });
  });

  it("exposes ApiError defaults", () => {
    const error = new ApiError("nope");

    expect(error).toMatchObject({
      name: "ApiError",
      message: "nope",
      code: "request_failed",
      status: 0,
      retryAfter: null,
    });
  });
});
