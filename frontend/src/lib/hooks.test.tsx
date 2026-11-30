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
    const { result, rerender } = renderHook(
      ({ value }) => useDebouncedValue(value, 300),
      { initialProps: { value: "first" } },
    );

    rerender({ value: "second" });
    expect(result.current).toBe("first");

    act(() => vi.advanceTimersByTime(299));
    expect(result.current).toBe("first");

    act(() => vi.advanceTimersByTime(1));
    expect(result.current).toBe("second");
  });

  it("resets the delay when the value changes again", () => {
    vi.useFakeTimers();
    const { result, rerender } = renderHook(
      ({ value }) => useDebouncedValue(value, 300),
      { initialProps: { value: "first" } },
    );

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
  it("sets and updates the document title", () => {
    const { rerender } = renderHook(({ title }) => usePageTitle(title), {
      initialProps: { title: "Search" },
    });

    expect(document.title).toBe("Search · watchlog");

    rerender({ title: "Groups" });
    expect(document.title).toBe("Groups · watchlog");
  });
});
