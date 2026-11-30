import { describe, expect, it, vi } from "vitest";

type Call = {
  method: string;
  url: string;
  csrf: string | null;
};

function clearCsrfCookie(): void {
  document.cookie = "wl_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
}

function createFetch(csrfStatuses: number[] = [204]) {
  let csrfIndex = 0;
  const calls: Call[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const request = input instanceof Request ? input : new Request(input, init);
    calls.push({
      method: request.method,
      url: request.url,
      csrf: request.headers.get("X-CSRF-Token"),
    });

    if (request.url.endsWith("/api/auth/csrf")) {
      const status = csrfStatuses[Math.min(csrfIndex, csrfStatuses.length - 1)] ?? 204;
      csrfIndex += 1;
      if (status >= 200 && status < 300) {
        document.cookie = "wl_csrf=test-token; path=/";
      }
      return new Response(null, { status });
    }

    return new Response(JSON.stringify({ ok: true }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  });

  return {
    fetchMock,
    calls,
    csrfCalls: () => calls.filter((call) => call.url.endsWith("/api/auth/csrf")).length,
  };
}

async function loadApi(fetchMock: ReturnType<typeof createFetch>["fetchMock"]) {
  vi.resetModules();
  vi.stubGlobal("fetch", fetchMock);
  clearCsrfCookie();
  return import("./api");
}

async function login(api: Awaited<ReturnType<typeof loadApi>>) {
  return api.api.POST("/api/auth/login", {
    body: { identifier: "alice", password: "correct horse" },
  });
}

describe("CSRF middleware", () => {
  it("bootstraps CSRF once, then reuses the token", async () => {
    const { fetchMock, calls, csrfCalls } = createFetch();
    const api = await loadApi(fetchMock);

    await login(api);
    await login(api);

    expect(csrfCalls()).toBe(1);
    expect(calls.find((call) => call.url.endsWith("/api/auth/login"))?.csrf).toBe(
      "test-token",
    );
  });

  it("fetches a fresh token when the cookie disappears", async () => {
    const { fetchMock, csrfCalls } = createFetch();
    const api = await loadApi(fetchMock);

    await login(api);
    clearCsrfCookie();
    await login(api);

    expect(csrfCalls()).toBe(2);
  });

  it("shares one bootstrap between concurrent unsafe requests", async () => {
    const { fetchMock, csrfCalls } = createFetch();
    const api = await loadApi(fetchMock);

    await Promise.all([login(api), login(api)]);

    expect(csrfCalls()).toBe(1);
  });

  it("stops waiting for the CSRF bootstrap when the request signal aborts", async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const request = input instanceof Request ? input : new Request(input, init);
      if (request.url.endsWith("/api/auth/csrf")) {
        return new Promise<Response>(() => {});
      }
      return Promise.resolve(new Response(JSON.stringify({ ok: true }), { status: 200 }));
    });
    const api = await loadApi(fetchMock as never);
    const controller = new AbortController();

    const pending = api.api.POST("/api/auth/logout", { signal: controller.signal });
    await Promise.resolve();
    controller.abort();

    await expect(pending).rejects.toThrow();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("rejects with csrf_failed and retries on the next request", async () => {
    const { fetchMock, csrfCalls } = createFetch([500, 204]);
    const api = await loadApi(fetchMock);

    await expect(login(api)).rejects.toMatchObject({
      code: "csrf_failed",
      status: 500,
    });

    await login(api);

    expect(csrfCalls()).toBe(2);
  });

  it("does not attach CSRF to safe requests", async () => {
    const { fetchMock, calls, csrfCalls } = createFetch();
    const api = await loadApi(fetchMock);

    await api.api.GET("/api/auth/session");

    expect(csrfCalls()).toBe(0);
    expect(calls[0]?.csrf).toBeNull();
  });

  it.each(["PUT", "PATCH", "DELETE"] as const)(
    "sends CSRF on %s",
    async (method) => {
      const { fetchMock, calls } = createFetch();
      const api = await loadApi(fetchMock);

      if (method === "PUT") {
        await api.api.PUT("/api/groups/{group_id}/films/{film_id}/score", {
          params: { path: { group_id: "group-1", film_id: 1 } },
          body: { score: 8 },
        });
      } else if (method === "PATCH") {
        await api.api.PATCH("/api/groups/{group_id}/films/{film_id}", {
          params: { path: { group_id: "group-1", film_id: 1 } },
          body: { status: "watched" },
        });
      } else {
        await api.api.DELETE("/api/groups/{group_id}/members/me", {
          params: { path: { group_id: "group-1" } },
        });
      }

      expect(calls.find((call) => call.method === method)?.csrf).toBe("test-token");
    },
  );
});
