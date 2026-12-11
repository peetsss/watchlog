import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { renderWithProviders } from "../test/render";
import { Wordmark } from "./Wordmark";

describe("Wordmark", () => {
  it("scrolls to the top when clicked on the landing route", async () => {
    const scrollTo = vi.spyOn(window, "scrollTo").mockImplementation(() => {});

    renderWithProviders(<Wordmark />, { route: "/" });
    await userEvent.click(screen.getByRole("link", { name: "watchlog home" }));

    expect(scrollTo).toHaveBeenCalledWith(0, 0);
    scrollTo.mockRestore();
  });

  it("does not scroll from another route", async () => {
    const scrollTo = vi.spyOn(window, "scrollTo").mockImplementation(() => {});

    renderWithProviders(<Wordmark />, { route: "/groups" });
    await userEvent.click(screen.getByRole("link", { name: "watchlog home" }));

    expect(scrollTo).not.toHaveBeenCalled();
    scrollTo.mockRestore();
  });
});
