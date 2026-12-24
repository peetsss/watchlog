import { describe, expect, it } from "vitest";
import routeMetadata from "../../../app/page_metadata.json";
import html from "../../index.html?raw";
import balooLatinExt from "../../public/fonts/baloo-2-latin-ext-wght-normal.woff2?url";
import balooLatin from "../../public/fonts/baloo-2-latin-wght-normal.woff2?url";
import interLatinExt from "../../public/fonts/inter-latin-ext-wght-normal.woff2?url";
import interLatin from "../../public/fonts/inter-latin-wght-normal.woff2?url";
import robots from "../../public/robots.txt?raw";
import sitemap from "../../public/sitemap.xml?raw";
import metadataPolicy from "../lib/metadata-policy.json";

function parseHtml(source: string) {
  return new DOMParser().parseFromString(source, "text/html");
}

describe("public crawl files", () => {
  it("points robots.txt at the sitemap and keeps private surfaces out", () => {
    const directives = robots
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean);
    expect(directives).toContain("Sitemap: https://watchlog.org/sitemap.xml");
    expect(directives).toContain("Disallow: /join/");
    expect(directives).toContain("Disallow: /lobby/");
    expect(directives).toContain("Disallow: /groups");
    expect(directives).toContain("Disallow: /list");
  });

  it("lists the public pages in the sitemap", () => {
    const document = new DOMParser().parseFromString(sitemap, "application/xml");
    const locations = Array.from(document.querySelectorAll("loc")).map(
      (node) => node.textContent ?? "",
    );
    expect(locations).toEqual(
      expect.arrayContaining([
        "https://watchlog.org/",
        "https://watchlog.org/start",
        "https://watchlog.org/about",
      ]),
    );
  });
});

describe("static boot shell", () => {
  it("gives the SPA shell one main landmark and one h1 before JavaScript", () => {
    const document = parseHtml(html);
    expect(document.querySelector(".boot-shell")).not.toBeNull();
    expect(document.querySelectorAll("main")).toHaveLength(1);
    expect(document.querySelectorAll("h1")).toHaveLength(1);
  });

  it("matches the shared landing title and description in the static shell", () => {
    const document = parseHtml(html);
    expect(document.querySelector("title")?.textContent).toBe(metadataPolicy.defaultTitle);
    expect(document.querySelector("title")?.textContent).toBe(
      `${routeMetadata.routes.landing.title} · watchlog`,
    );
    expect(document.querySelector('meta[name="description"]')?.getAttribute("content")).toBe(
      routeMetadata.routes.landing.description,
    );
  });

  it("preloads the self-hosted display and UI fonts", () => {
    const document = parseHtml(html);
    const preloaded = Array.from(document.querySelectorAll('link[rel="preload"][as="font"]')).map(
      (link) => link.getAttribute("href"),
    );
    expect(preloaded).toEqual(
      expect.arrayContaining([
        "/fonts/baloo-2-latin-wght-normal.woff2",
        "/fonts/inter-latin-wght-normal.woff2",
      ]),
    );
  });

  it("loads the lobby boot preloader without blocking parsing", () => {
    const document = parseHtml(html);
    const script = document.querySelector('script[src="/boot-preload.js"]');
    expect(script).not.toBeNull();
    expect(script?.hasAttribute("async")).toBe(true);
  });

  it("resolves all four self-hosted font files", () => {
    expect(balooLatin).toContain("baloo-2-latin-wght-normal.woff2");
    expect(balooLatinExt).toContain("baloo-2-latin-ext-wght-normal.woff2");
    expect(interLatin).toContain("inter-latin-wght-normal.woff2");
    expect(interLatinExt).toContain("inter-latin-ext-wght-normal.woff2");
  });
});
