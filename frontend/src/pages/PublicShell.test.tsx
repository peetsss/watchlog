import { screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import legalCopy from "../../scripts/lib/legal-copy.json";

import { NotFoundPage } from "../App";
import {
  canonicalHref,
  metaContent,
  OLD_DEFAULT_DESCRIPTION,
  resetPageMetadata,
} from "../test/metadata";
import { renderWithProviders } from "../test/render";
import { AboutPage, PrivacyPage, TermsPage } from "./LegalPage";

afterEach(() => {
  resetPageMetadata();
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

  it("keeps the legal header wordmark link and lazy low-priority images", () => {
    const { container } = renderWithProviders(<AboutPage />, { route: "/about" });

    const header = container.querySelector(".legal-top");
    expect(header).not.toBeNull();
    if (!(header instanceof HTMLElement)) throw new Error("legal header not found");
    const wordmark = within(header).getByRole("link", { name: "watchlog home" });
    expect(wordmark).toHaveAttribute("href", "/");
    expect(wordmark).toHaveClass("wordmark");
    const images = wordmark.querySelectorAll("img");
    expect(images.length).toBeGreaterThan(0);
    for (const image of images) {
      expect(image).toHaveAttribute("loading", "lazy");
      expect(image).toHaveAttribute("fetchpriority", "low");
    }
  });

  const legalPages = [
    { route: "/about", Component: AboutPage },
    { route: "/privacy", Component: PrivacyPage },
    { route: "/terms", Component: TermsPage },
  ];

  it.each(legalPages)(
    "gives the $route legal page its own description and canonical URL",
    ({ route, Component }) => {
      resetPageMetadata(route);
      const view = renderWithProviders(<Component />, { route });

      try {
        expect(document.title).toContain("watchlog");
        expect(document.title).not.toBe("watchlog");
        expect(metaContent("name", "description")).not.toBe(OLD_DEFAULT_DESCRIPTION);
        expect(metaContent("name", "description")).toBeTruthy();
        expect(metaContent("name", "robots")).toBeNull();
        expect(canonicalHref()).toBe(`https://watchlog.org${route}`);
        expect(metaContent("property", "og:url")).toBe(`https://watchlog.org${route}`);
      } finally {
        view.unmount();
        resetPageMetadata();
      }
    },
  );

  it("gives legal pages unique titles and descriptions", () => {
    const titles = new Set<string>();
    const descriptions = new Set<string>();
    for (const { route, Component } of legalPages) {
      resetPageMetadata(route);
      const view = renderWithProviders(<Component />, { route });
      titles.add(document.title);
      descriptions.add(metaContent("name", "description") ?? "");
      view.unmount();
    }

    expect(titles.size).toBe(legalPages.length);
    expect(descriptions.size).toBe(legalPages.length);
    resetPageMetadata();
  });

  it.each([
    {
      route: legalCopy.about.path,
      Component: AboutPage,
      sections: legalCopy.about.sections,
    },
    {
      route: legalCopy.privacy.path,
      Component: PrivacyPage,
      sections: legalCopy.privacy.sections,
    },
    {
      route: legalCopy.terms.path,
      Component: TermsPage,
      sections: legalCopy.terms.sections,
    },
  ])(
    "gives the $route legal page anchored sections and a matching contents nav",
    ({ route, Component, sections }) => {
      resetPageMetadata(route);
      const view = renderWithProviders(<Component />, { route });
      try {
        const nav = screen.getByRole("navigation", { name: "On this page" });
        const tocLinks = within(nav).getAllByRole("link");
        const headings = screen.getAllByRole("heading", { level: 2 });

        expect(tocLinks.map((link) => link.getAttribute("href"))).toEqual(
          sections.map((section) => `#${section.id}`),
        );
        expect(tocLinks.map((link) => link.textContent?.trim())).toEqual(
          sections.map((section) => section.title),
        );
        expect(headings).toHaveLength(sections.length);

        for (const section of sections) {
          const heading = screen.getByRole("heading", {
            level: 2,
            name: new RegExp(section.title.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")),
          });
          expect(heading).toHaveAttribute("id", section.id);
          expect(document.getElementById(section.id)).toBe(heading);
          expect(
            within(heading).getByRole("link", { name: `Link to ${section.title}` }),
          ).toHaveAttribute("href", `#${section.id}`);
        }
      } finally {
        view.unmount();
        resetPageMetadata();
      }
    },
  );

  it("keeps the credit logo and other legal page images lazy and low priority", () => {
    const { container } = renderWithProviders(<AboutPage />, { route: "/about" });

    const logo = container.querySelector(".legal-credit-logo");
    expect(logo).toHaveAttribute("src", "/brand/tmdb-logo.svg");
    expect(logo).toHaveAttribute("loading", "lazy");
    expect(logo).toHaveAttribute("fetchpriority", "low");
    const images = container.querySelectorAll("img");
    expect(images.length).toBeGreaterThan(0);
    for (const image of images) {
      expect(image).toHaveAttribute("loading", "lazy");
      expect(image).toHaveAttribute("fetchpriority", "low");
    }
  });

  it("scrolls a cold deep-link hash target into view once the layout mounts", () => {
    let scrolled: Element | null = null;
    const spy = vi.spyOn(Element.prototype, "scrollIntoView").mockImplementation(function (
      this: Element,
    ) {
      scrolled = this;
    });

    try {
      const view = renderWithProviders(<AboutPage />, { route: "/about#contact" });
      expect(scrolled).not.toBeNull();
      expect((scrolled as Element | null)?.id).toBe("contact");
      view.unmount();
    } finally {
      spy.mockRestore();
    }
  });

  const normalizeText = (value: string | null | undefined) =>
    (value ?? "").replace(/\s+/g, " ").trim();

  it.each([
    { fixture: legalCopy.about, Component: AboutPage },
    { fixture: legalCopy.privacy, Component: PrivacyPage },
    { fixture: legalCopy.terms, Component: TermsPage },
  ])(
    "pins the full legal copy, inline links and footer on $fixture.path",
    ({ fixture, Component }) => {
      resetPageMetadata(fixture.path);
      const view = renderWithProviders(<Component />, { route: fixture.path });
      try {
        const main = document.querySelector(".legal-main");
        const body = document.querySelector(".legal-body");
        expect(main).not.toBeNull();
        expect(body).not.toBeNull();
        expect(normalizeText(main?.textContent)).toBe(fixture.mainText);
        expect(normalizeText(body?.textContent)).toBe(fixture.bodyText);
        expect(normalizeText(screen.getByRole("heading", { level: 1 }).textContent)).toBe(
          fixture.title,
        );

        const inlineLinks = Array.from(
          document.querySelectorAll(".legal-body a:not(.legal-anchor)"),
        ).map((link) => ({
          text: normalizeText(link.textContent),
          href: link.getAttribute("href"),
          target: link.getAttribute("target"),
          rel: link.getAttribute("rel"),
        }));
        expect(inlineLinks).toEqual(fixture.inlineLinks);
      } finally {
        view.unmount();
        resetPageMetadata();
      }
    },
  );

  it("titles the 404, marks it noindex and leaves the bad URL out of canonical tags", () => {
    resetPageMetadata("/not-a-page");
    renderWithProviders(<NotFoundPage />, { route: "/not-a-page" });

    expect(document.title).toBe("Page not found · watchlog");
    expect(metaContent("name", "description")).not.toBe(OLD_DEFAULT_DESCRIPTION);
    expect(metaContent("name", "description")).toBeTruthy();
    expect(metaContent("name", "robots")).toBe("noindex");
    expect(metaContent("property", "og:url")).toBeNull();
    expect(canonicalHref()).toBeNull();
    expect(
      screen.getByRole("heading", { level: 1, name: "This page isn't in the log." }),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("link", { name: "Search a title" })).toHaveAttribute("href", "/search");
    expect(screen.getByRole("link", { name: "The room" })).toHaveAttribute("href", "/#the-room");
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
    expect(screen.getByRole("contentinfo")).toBeInTheDocument();
  });
});
