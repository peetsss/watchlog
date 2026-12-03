import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useDebouncedValue } from "./useDebouncedValue";
import { usePageTitle } from "./usePageTitle";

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

describe("usePageTitle", () => {
  afterEach(() => {
    document.title = "";
    document.head
      .querySelectorAll(
        'link[rel="canonical"], meta[name="description"], meta[property^="og:"], meta[name^="twitter:"]',
      )
      .forEach((node) => {
        node.remove();
      });
    window.history.replaceState({}, "", "/");
  });

  it("sets and updates the document title", () => {
    const { rerender } = renderHook(({ title }) => usePageTitle(title), {
      initialProps: { title: "Search" },
    });

    expect(document.title).toBe("Search · watchlog");

    rerender({ title: "Groups" });
    expect(document.title).toBe("Groups · watchlog");
  });

  it("writes the description, canonical and social metadata", () => {
    window.history.pushState({}, "", "/about");

    renderHook(() => usePageTitle("About", "About copy"));

    const meta = (attribute: string, key: string) =>
      document.head
        .querySelector<HTMLMetaElement>(`meta[${attribute}="${key}"]`)
        ?.getAttribute("content");

    expect(meta("name", "description")).toBe("About copy");
    expect(meta("property", "og:title")).toBe("About · watchlog");
    expect(meta("property", "og:description")).toBe("About copy");
    expect(meta("property", "og:url")).toBe("https://watchlog.org/about");
    expect(meta("name", "twitter:title")).toBe("About · watchlog");
    expect(meta("name", "twitter:description")).toBe("About copy");
    expect(document.head.querySelector('link[rel="canonical"]')?.getAttribute("href")).toBe(
      "https://watchlog.org/about",
    );
  });

  it("can leave the canonical and og:url off tokenised pages", () => {
    window.history.pushState({}, "", "/join/secret-token");

    renderHook(() => usePageTitle("Invite", "Invite copy", { canonical: false }));

    expect(document.head.querySelector('link[rel="canonical"]')).toBeNull();
    expect(document.head.querySelector('meta[property="og:url"]')).toBeNull();
    expect(document.head.querySelector('meta[name="description"]')?.getAttribute("content")).toBe(
      "Invite copy",
    );
  });

  it("removes a previous canonical when a page opts out", () => {
    window.history.pushState({}, "", "/start");

    const { rerender } = renderHook(
      ({ canonical }) => usePageTitle("Invite", "Invite copy", { canonical }),
      { initialProps: { canonical: true } },
    );

    expect(document.head.querySelector('link[rel="canonical"]')).not.toBeNull();

    rerender({ canonical: false });

    expect(document.head.querySelector('link[rel="canonical"]')).toBeNull();
    expect(document.head.querySelector('meta[property="og:url"]')).toBeNull();
  });
});
