import { fireEvent, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ToastProvider } from "../state/Toast";
import { renderWithProviders } from "../test/render";
import { PullToRefresh } from "./PullToRefresh";

function renderPullToRefresh() {
  return renderWithProviders(
    <ToastProvider>
      <PullToRefresh />
    </ToastProvider>,
  );
}

function pullElement() {
  const element = document.querySelector(".pull-refresh");
  if (!(element instanceof HTMLElement)) throw new Error("Pull-to-refresh element not found");
  return element;
}

describe("PullToRefresh", () => {
  it("keeps the idle indicator hidden from view and assistive tech", () => {
    renderPullToRefresh();

    const element = pullElement();
    expect(element.style.visibility).toBe("hidden");
    expect(element.style.opacity).toBe("0");
    expect(element).toHaveAttribute("aria-hidden", "true");
  });

  it("adds the settling class on release and clears it on the next touch", async () => {
    renderPullToRefresh();

    fireEvent.touchStart(window, { touches: [{ clientY: 100 }] });
    fireEvent.touchMove(window, { touches: [{ clientY: 200 }] });

    expect(pullElement()).not.toHaveClass("is-settling");
    expect(pullElement().style.transform).toContain("13px");

    fireEvent.touchEnd(window);

    await waitFor(() => expect(pullElement()).toHaveClass("is-settling"));
    expect(pullElement().style.transform).toContain("translate(-50%)");

    fireEvent.touchStart(window, { touches: [{ clientY: 100 }] });
    expect(pullElement()).toHaveClass("is-settling");

    fireEvent.touchMove(window, { touches: [{ clientY: 150 }] });

    await waitFor(() => expect(pullElement()).not.toHaveClass("is-settling"));
  });

  it("refreshes and confirms above the threshold", async () => {
    renderPullToRefresh();

    fireEvent.touchStart(window, { touches: [{ clientY: 100 }] });
    fireEvent.touchMove(window, { touches: [{ clientY: 300 }] });
    fireEvent.touchEnd(window);

    expect(pullElement()).toHaveClass("is-settling");
    await waitFor(() => expect(screen.getByText("Refreshed.")).toBeInTheDocument());
  });

  it("ignores pulls that start inside a no-pull region", async () => {
    renderPullToRefresh();
    const region = document.createElement("div");
    region.setAttribute("data-no-pull", "");
    document.body.append(region);

    try {
      fireEvent.touchStart(region, { touches: [{ clientY: 100 }] });
      fireEvent.touchMove(window, { touches: [{ clientY: 300 }] });
      fireEvent.touchEnd(window);

      expect(pullElement().style.opacity).toBe("0");
      expect(pullElement()).not.toHaveClass("is-settling");
    } finally {
      region.remove();
    }
  });
});
