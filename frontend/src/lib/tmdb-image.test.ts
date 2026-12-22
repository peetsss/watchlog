import { describe, expect, it } from "vitest";
import { clearPreloadImage, preloadImage, tmdbImageSrcSet, tmdbImageUrl } from "./tmdb-image";

describe("tmdbImageUrl", () => {
  it("rewrites original backdrops to a bounded width", () => {
    expect(
      tmdbImageUrl("https://image.tmdb.org/t/p/original/8ZTVqvKDQ8emSGUEMjsS4yHAwrp.jpg", "w780"),
    ).toBe("https://image.tmdb.org/t/p/w780/8ZTVqvKDQ8emSGUEMjsS4yHAwrp.jpg");
  });

  it("rewrites posters to the requested poster size", () => {
    expect(
      tmdbImageUrl("https://image.tmdb.org/t/p/w500/oYuLEt3zVCKq57qu2F8dT7NIa6f.jpg", "w342"),
    ).toBe("https://image.tmdb.org/t/p/w342/oYuLEt3zVCKq57qu2F8dT7NIa6f.jpg");
  });

  it("keeps the file path and query when rewriting", () => {
    expect(
      tmdbImageUrl("https://image.tmdb.org/t/p/original/path/to/poster.jpg?size=2", "w1280"),
    ).toBe("https://image.tmdb.org/t/p/w1280/path/to/poster.jpg?size=2");
  });

  it("leaves non-TMDB and local image URLs untouched", () => {
    expect(tmdbImageUrl("/media/posters/past-lives.jpg", "w342")).toBe(
      "/media/posters/past-lives.jpg",
    );
    expect(tmdbImageUrl("https://example.com/poster.jpg", "w500")).toBe(
      "https://example.com/poster.jpg",
    );
  });

  it("returns null for missing URLs", () => {
    expect(tmdbImageUrl(null, "w342")).toBeNull();
    expect(tmdbImageUrl(undefined, "w780")).toBeNull();
    expect(tmdbImageUrl("", "w780")).toBeNull();
  });
});

describe("tmdbImageSrcSet", () => {
  it("builds width descriptors for TMDB images", () => {
    expect(
      tmdbImageSrcSet("https://image.tmdb.org/t/p/original/8ZTVqvKDQ8emSGUEMjsS4yHAwrp.jpg", [
        "w780",
        "w1280",
      ]),
    ).toBe(
      "https://image.tmdb.org/t/p/w780/8ZTVqvKDQ8emSGUEMjsS4yHAwrp.jpg 780w, https://image.tmdb.org/t/p/w1280/8ZTVqvKDQ8emSGUEMjsS4yHAwrp.jpg 1280w",
    );
  });

  it("returns undefined when a srcset cannot be built", () => {
    expect(tmdbImageSrcSet("/media/posters/past-lives.jpg", ["w342", "w500"])).toBeUndefined();
    expect(tmdbImageSrcSet(null, ["w342", "w500"])).toBeUndefined();
  });
});

describe("preloadImage", () => {
  it("adds one responsive image preload link", () => {
    document.head.innerHTML = "";
    const href = "https://image.tmdb.org/t/p/w1280/inception.jpg";
    const srcSet =
      "https://image.tmdb.org/t/p/w780/inception.jpg 780w, https://image.tmdb.org/t/p/w1280/inception.jpg 1280w";

    preloadImage(href, { srcSet, sizes: "100vw" });
    preloadImage(href, { srcSet, sizes: "100vw" });

    const links = document.head.querySelectorAll('link[rel="preload"][as="image"]');
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveAttribute("href", href);
    expect(links[0]).toHaveAttribute("imagesrcset", srcSet);
    expect(links[0]).toHaveAttribute("imagesizes", "100vw");
  });

  it("recognises a preload link already added by the boot preloader", () => {
    document.head.innerHTML = "";
    const href = "https://image.tmdb.org/t/p/w1280/inception-existing.jpg";
    const srcSet =
      "https://image.tmdb.org/t/p/w780/inception-existing.jpg 780w, https://image.tmdb.org/t/p/w1280/inception-existing.jpg 1280w";
    const existing = document.createElement("link");
    existing.setAttribute("rel", "preload");
    existing.setAttribute("as", "image");
    existing.setAttribute("href", href);
    existing.setAttribute("imagesrcset", srcSet);
    existing.setAttribute("imagesizes", "100vw");
    document.head.appendChild(existing);

    preloadImage(href, { srcSet, sizes: "100vw" });

    const links = document.head.querySelectorAll('link[rel="preload"][as="image"]');
    expect(links).toHaveLength(1);
    expect(links[0]).toBe(existing);
  });

  it("re-adds a preload after the DOM link was removed", () => {
    document.head.innerHTML = "";
    const href = "https://image.tmdb.org/t/p/w1280/inception.jpg";
    const srcSet =
      "https://image.tmdb.org/t/p/w780/inception.jpg 780w, https://image.tmdb.org/t/p/w1280/inception.jpg 1280w";

    preloadImage(href, { srcSet, sizes: "100vw" });
    document.head.innerHTML = "";
    preloadImage(href, { srcSet, sizes: "100vw" });

    expect(document.head.querySelectorAll('link[rel="preload"][as="image"]')).toHaveLength(1);
  });

  it("replaces the previous image preload when the target changes", () => {
    document.head.innerHTML = "";
    const firstHref = "https://image.tmdb.org/t/p/w1280/first.jpg";
    const secondHref = "https://image.tmdb.org/t/p/w1280/second.jpg";
    const srcSet = (name: string) =>
      `https://image.tmdb.org/t/p/w780/${name}.jpg 780w, https://image.tmdb.org/t/p/w1280/${name}.jpg 1280w`;

    preloadImage(firstHref, { srcSet: srcSet("first"), sizes: "100vw" });
    preloadImage(secondHref, { srcSet: srcSet("second"), sizes: "100vw" });

    const links = Array.from(document.head.querySelectorAll('link[rel="preload"][as="image"]'));
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveAttribute("href", secondHref);
  });

  it("clears the managed image preload", () => {
    document.head.innerHTML = "";
    preloadImage("https://image.tmdb.org/t/p/w1280/first.jpg");

    clearPreloadImage();

    expect(document.head.querySelectorAll('link[rel="preload"][as="image"]')).toHaveLength(0);
  });

  it("clears only preloads owned by the requested group", () => {
    document.head.innerHTML = "";
    preloadImage("https://image.tmdb.org/t/p/w1280/lobby.jpg", { owner: "lobby" });
    preloadImage("https://image.tmdb.org/t/p/w1280/page.jpg", { owner: "page" });
    preloadImage("https://image.tmdb.org/t/p/w1280/unowned.jpg");

    clearPreloadImage("lobby");

    const links = Array.from(document.head.querySelectorAll('link[rel="preload"][as="image"]'));
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      "https://image.tmdb.org/t/p/w1280/page.jpg",
      "https://image.tmdb.org/t/p/w1280/unowned.jpg",
    ]);
  });

  it("replaces only same-owner preloads when a lobby target changes", () => {
    document.head.innerHTML = "";
    preloadImage("https://image.tmdb.org/t/p/w1280/page.jpg", { owner: "page" });
    preloadImage("https://image.tmdb.org/t/p/w1280/first.jpg", { owner: "lobby" });
    preloadImage("https://image.tmdb.org/t/p/w1280/second.jpg", { owner: "lobby" });

    const links = Array.from(document.head.querySelectorAll('link[rel="preload"][as="image"]'));
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      "https://image.tmdb.org/t/p/w1280/page.jpg",
      "https://image.tmdb.org/t/p/w1280/second.jpg",
    ]);
    expect(links[0]).toHaveAttribute("data-preload-owner", "page");
    expect(links[1]).toHaveAttribute("data-preload-owner", "lobby");
  });

  it("ignores missing images", () => {
    document.head.innerHTML = "";

    preloadImage(null);
    preloadImage(undefined);

    expect(document.head.querySelector('link[rel="preload"]')).toBeNull();
  });
});
