export type TmdbImageSize = "w342" | "w500" | "w780" | "w1280";

export const TMDB_IMAGE_URL = /^(https?:\/\/image\.tmdb\.org\/t\/p\/)([^/]+)(\/.+)$/;

export const ROOM_BACKDROP_SIZES = ["w780", "w1280"] as const satisfies readonly TmdbImageSize[];

const TMDB_WIDTHS: Record<TmdbImageSize, number> = {
  w342: 342,
  w500: 500,
  w780: 780,
  w1280: 1280,
};

export function tmdbImageUrl(url: string | null | undefined, size: TmdbImageSize): string | null {
  if (!url) return null;
  const match = TMDB_IMAGE_URL.exec(url);
  if (!match) return url;
  return `${match[1]}${size}${match[3]}`;
}

export function tmdbImageSrcSet(
  url: string | null | undefined,
  sizes: readonly TmdbImageSize[],
): string | undefined {
  if (!url || !TMDB_IMAGE_URL.test(url) || !sizes.length) return undefined;
  return sizes.map((size) => `${tmdbImageUrl(url, size)} ${TMDB_WIDTHS[size]}w`).join(", ");
}

const PRELOAD_OWNER_ATTRIBUTE = "data-preload-owner";

function imagePreloadLinks(owner?: string): HTMLLinkElement[] {
  const links = Array.from(
    document.head.querySelectorAll<HTMLLinkElement>('link[rel="preload"][as="image"]'),
  );
  if (owner === undefined) return links;
  return links.filter((link) => link.getAttribute(PRELOAD_OWNER_ATTRIBUTE) === owner);
}

function matchesPreload(
  link: HTMLLinkElement,
  url: string,
  srcSet: string | undefined,
  sizes: string | undefined,
): boolean {
  return (
    link.getAttribute("href") === url &&
    (link.getAttribute("imagesrcset") ?? "") === (srcSet ?? "") &&
    (link.getAttribute("imagesizes") ?? "") === (srcSet ? (sizes ?? "") : "")
  );
}

export function clearPreloadImage(owner?: string): void {
  for (const link of imagePreloadLinks(owner)) link.remove();
}

export function preloadImage(
  url: string | null | undefined,
  options: { srcSet?: string; sizes?: string; owner?: string } = {},
): void {
  if (!url) return;
  const srcSet = options.srcSet;
  const sizes = srcSet ? options.sizes : undefined;
  const existing = imagePreloadLinks();
  if (existing.some((link) => matchesPreload(link, url, srcSet, sizes))) return;
  for (const link of existing) {
    if (link.getAttribute(PRELOAD_OWNER_ATTRIBUTE) !== (options.owner ?? null)) continue;
    if (link.getAttribute("href") !== url) link.remove();
  }
  const link = document.createElement("link");
  link.setAttribute("rel", "preload");
  link.setAttribute("as", "image");
  link.setAttribute("href", url);
  if (options.owner !== undefined) link.setAttribute(PRELOAD_OWNER_ATTRIBUTE, options.owner);
  if (srcSet) {
    link.setAttribute("imagesrcset", srcSet);
    if (sizes) link.setAttribute("imagesizes", sizes);
  }
  document.head.appendChild(link);
}
