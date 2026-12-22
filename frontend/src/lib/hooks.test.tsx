import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter, type NavigateFunction, useNavigate } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useDebouncedValue } from "./useDebouncedValue";
import { useDocumentMetadata, usePageMetadata } from "./usePageMetadata";

describe("useDebouncedValue", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("returns the initial value immediately", () => {
    const { result } = renderHook(() => useDebouncedValue("initial", 300));

    expect(result.current).toBe("initial");
  });

  it("waits for the delay before updating", () => {
    vi.useFakeTimers();
    const { result, rerender } = renderHook(({ value }) => useDebouncedValue(value, 300), {
      initialProps: { value: "first" },
    });

    rerender({ value: "second" });
    expect(result.current).toBe("first");

    act(() => vi.advanceTimersByTime(299));
    expect(result.current).toBe("first");

    act(() => vi.advanceTimersByTime(1));
    expect(result.current).toBe("second");
  });

  it("resets the delay when the value changes again", () => {
    vi.useFakeTimers();
    const { result, rerender } = renderHook(({ value }) => useDebouncedValue(value, 300), {
      initialProps: { value: "first" },
    });

    rerender({ value: "second" });
    act(() => vi.advanceTimersByTime(200));
    rerender({ value: "third" });
    act(() => vi.advanceTimersByTime(299));

    expect(result.current).toBe("first");

    act(() => vi.advanceTimersByTime(1));
    expect(result.current).toBe("third");
  });

  it("cleans up the timer on unmount", () => {
    vi.useFakeTimers();
    const { unmount } = renderHook(() => useDebouncedValue("first", 300));

    unmount();

    expect(vi.getTimerCount()).toBe(0);
  });
});

function CaptureNavigate({
  navigateRef,
  children,
}: {
  navigateRef: { current: NavigateFunction | null };
  children: ReactNode;
}) {
  navigateRef.current = useNavigate();
  return <>{children}</>;
}

function routerAt(initialPath: string) {
  const navigateRef: { current: NavigateFunction | null } = { current: null };
  const wrapper = ({ children }: { children: ReactNode }) => (
    <MemoryRouter initialEntries={[initialPath]}>
      <CaptureNavigate navigateRef={navigateRef}>{children}</CaptureNavigate>
    </MemoryRouter>
  );
  return {
    wrapper,
    navigate: (to: string) => {
      act(() => {
        navigateRef.current?.(to);
      });
    },
  };
}

const meta = (attribute: string, key: string) =>
  document.head
    .querySelector<HTMLMetaElement>(`meta[${attribute}="${key}"]`)
    ?.getAttribute("content") ?? null;
const canonicalHref = () =>
  document.head.querySelector<HTMLLinkElement>('link[rel="canonical"]')?.getAttribute("href") ??
  null;

afterEach(() => {
  document.title = "";
  document.head
    .querySelectorAll(
      'link[rel="canonical"], meta[name="description"], meta[name="robots"], meta[property^="og:"], meta[name^="twitter:"]',
    )
    .forEach((node) => {
      node.remove();
    });
});

describe("useDocumentMetadata", () => {
  it("sets and updates the title and description", () => {
    const { wrapper } = routerAt("/");
    const { rerender } = renderHook(
      ({ title, description }) => useDocumentMetadata(title, description),
      {
        wrapper,
        initialProps: { title: "Search", description: "Search copy" },
      },
    );

    expect(document.title).toBe("Search · watchlog");
    expect(meta("name", "description")).toBe("Search copy");

    rerender({ title: "Groups", description: "Groups copy" });
    expect(document.title).toBe("Groups · watchlog");
    expect(meta("name", "description")).toBe("Groups copy");
  });

  it("updates canonical and og:url after SPA navigation with the same metadata inputs", () => {
    const { wrapper, navigate } = routerAt("/groups/one");
    renderHook(() => useDocumentMetadata("Friday Film Club", "Friday Film Club copy"), { wrapper });

    expect(canonicalHref()).toBe("https://watchlog.org/groups/one");
    expect(meta("property", "og:url")).toBe("https://watchlog.org/groups/one");

    navigate("/groups/two");

    expect(canonicalHref()).toBe("https://watchlog.org/groups/two");
    expect(meta("property", "og:url")).toBe("https://watchlog.org/groups/two");
  });

  it("writes the description, canonical and social metadata for indexable pages", () => {
    const { wrapper } = routerAt("/about");
    renderHook(() => useDocumentMetadata("About", "About copy"), { wrapper });

    expect(meta("name", "description")).toBe("About copy");
    expect(meta("property", "og:title")).toBe("About · watchlog");
    expect(meta("property", "og:description")).toBe("About copy");
    expect(meta("property", "og:url")).toBe("https://watchlog.org/about");
    expect(meta("name", "twitter:title")).toBe("About · watchlog");
    expect(meta("name", "twitter:description")).toBe("About copy");
    expect(meta("name", "robots")).toBeNull();
    expect(canonicalHref()).toBe("https://watchlog.org/about");
  });

  it("marks noindex pages and removes canonical and og:url", () => {
    const { wrapper } = routerAt("/account");
    renderHook(() => useDocumentMetadata("Account", "Account copy", { noindex: true }), {
      wrapper,
    });

    expect(meta("name", "robots")).toBe("noindex");
    expect(meta("name", "description")).toBe("Account copy");
    expect(meta("property", "og:title")).toBe("Account · watchlog");
    expect(meta("property", "og:description")).toBe("Account copy");
    expect(meta("name", "twitter:title")).toBe("Account · watchlog");
    expect(meta("name", "twitter:description")).toBe("Account copy");
    expect(document.head.querySelector("link[rel=canonical]")).toBeNull();
    expect(meta("property", "og:url")).toBeNull();
  });

  it("can leave the canonical and og:url off tokenised pages without noindex", () => {
    const { wrapper } = routerAt("/join/secret-token");
    renderHook(() => useDocumentMetadata("Invite", "Invite copy", { canonical: false }), {
      wrapper,
    });

    expect(canonicalHref()).toBeNull();
    expect(meta("property", "og:url")).toBeNull();
    expect(meta("name", "robots")).toBeNull();
    expect(meta("name", "description")).toBe("Invite copy");
  });

  it("removes a previous canonical when a page opts out", () => {
    const { wrapper } = routerAt("/start");
    const { rerender } = renderHook(
      ({ canonical }) => useDocumentMetadata("Invite", "Invite copy", { canonical }),
      { wrapper, initialProps: { canonical: true } },
    );

    expect(canonicalHref()).not.toBeNull();

    rerender({ canonical: false });

    expect(canonicalHref()).toBeNull();
    expect(meta("property", "og:url")).toBeNull();
  });

  it("removes stale robots and restores canonical when moving from noindex to an indexable page", () => {
    const { wrapper, navigate } = routerAt("/account");
    const { rerender } = renderHook(
      ({ noindex, title }) => useDocumentMetadata(title, `${title} copy`, { noindex }),
      { wrapper, initialProps: { noindex: true, title: "Account" } },
    );

    expect(meta("name", "robots")).toBe("noindex");
    expect(canonicalHref()).toBeNull();

    navigate("/about");
    rerender({ noindex: false, title: "About" });

    expect(meta("name", "robots")).toBeNull();
    expect(canonicalHref()).toBe("https://watchlog.org/about");
    expect(meta("property", "og:url")).toBe("https://watchlog.org/about");
    expect(document.title).toBe("About · watchlog");
  });
});

describe("usePageMetadata", () => {
  it("takes noindex from page metadata without per-page options", () => {
    const { wrapper } = routerAt("/account");
    renderHook(
      () =>
        usePageMetadata({
          title: "Account",
          description: "Account metadata copy",
          noindex: true,
        }),
      { wrapper },
    );

    expect(document.title).toBe("Account · watchlog");
    expect(meta("name", "description")).toBe("Account metadata copy");
    expect(meta("name", "robots")).toBe("noindex");
    expect(canonicalHref()).toBeNull();
    expect(meta("property", "og:url")).toBeNull();
  });
});
