import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { NotFoundPage } from "../App";
import { renderWithProviders } from "../test/render";
import { AboutPage } from "./LegalPage";

afterEach(() => {
  document.title = "";
  document.head
    .querySelectorAll(
      'link[rel="canonical"], meta[name="description"], meta[property^="og:"], meta[name^="twitter:"]',
    )
    .forEach((node) => {
      node.remove();
    });
});

describe("public shell", () => {
  it("gives legal pages a skip link, a main target and a footer landmark", () => {
    renderWithProviders(<AboutPage />, { route: "/about" });

    expect(screen.getByRole("link", { name: "Skip to content" })).toHaveAttribute(
      "href",
      "#main-content",
    );
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
    expect(screen.getByRole("contentinfo")).toHaveTextContent(
      "For the people who stay for the credits.",
    );
  });

  it("titles the 404 and leaves the bad URL out of the canonical", () => {
    renderWithProviders(<NotFoundPage />, { route: "/not-a-page" });

    expect(document.title).toBe("Page not found · watchlog");
    expect(document.head.querySelector('link[rel="canonical"]')).toBeNull();
    expect(
      screen.getByRole("heading", { name: "This page isn't in the log." }),
    ).toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
    expect(screen.getByRole("contentinfo")).toBeInTheDocument();
  });
});
