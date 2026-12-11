import { describe, expect, it } from "vitest";
import html from "../../index.html?raw";
import balooLatinExt from "../../public/fonts/baloo-2-latin-ext-wght-normal.woff2?url";
import balooLatin from "../../public/fonts/baloo-2-latin-wght-normal.woff2?url";
import interLatinExt from "../../public/fonts/inter-latin-ext-wght-normal.woff2?url";
import interLatin from "../../public/fonts/inter-latin-wght-normal.woff2?url";
import robots from "../../public/robots.txt?raw";
import sitemap from "../../public/sitemap.xml?raw";

describe("public crawl files", () => {
  it("points robots.txt at the sitemap and keeps private surfaces out", () => {
    expect(robots).toContain("Sitemap: https://watchlog.org/sitemap.xml");
    expect(robots).toContain("Disallow: /join/");
    expect(robots).toContain("Disallow: /lobby/");
    expect(robots).toContain("Disallow: /groups");
  });

  it("lists the public pages in the sitemap", () => {
    expect(sitemap).toContain("<urlset");
    expect(sitemap).toContain("<loc>https://watchlog.org/</loc>");
    expect(sitemap).toContain("<loc>https://watchlog.org/start</loc>");
    expect(sitemap).toContain("<loc>https://watchlog.org/about</loc>");
  });
});

describe("static boot shell", () => {
  it("gives the SPA shell one main landmark and one h1 before JavaScript", () => {
    expect(html).toContain('class="boot-shell"');
    expect(html.match(/<main[\s>]/g)).toHaveLength(1);
    expect(html.match(/<h1[\s>]/g)).toHaveLength(1);
  });

  it("preloads the self-hosted display and UI fonts", () => {
    expect(html).toContain('href="/fonts/baloo-2-latin-wght-normal.woff2"');
    expect(html).toContain('href="/fonts/inter-latin-wght-normal.woff2"');
    expect(html).toContain('rel="preload"');
  });

  it("resolves all four self-hosted font files", () => {
    expect(balooLatin).toContain("baloo-2-latin-wght-normal.woff2");
    expect(balooLatinExt).toContain("baloo-2-latin-ext-wght-normal.woff2");
    expect(interLatin).toContain("inter-latin-wght-normal.woff2");
    expect(interLatinExt).toContain("inter-latin-ext-wght-normal.woff2");
  });
});
