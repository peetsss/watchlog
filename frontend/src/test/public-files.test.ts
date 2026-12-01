import { describe, expect, it } from "vitest";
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
