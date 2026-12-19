import metadataPolicy from "../lib/metadata-policy.json" with { type: "json" };

export const OLD_DEFAULT_DESCRIPTION = metadataPolicy.defaultDescription;

export function metaContent(attribute: "name" | "property", key: string): string | null {
  return (
    document.head
      .querySelector<HTMLMetaElement>(`meta[${attribute}="${key}"]`)
      ?.getAttribute("content") ?? null
  );
}

export function canonicalHref(): string | null {
  return (
    document.head.querySelector<HTMLLinkElement>('link[rel="canonical"]')?.getAttribute("href") ??
    null
  );
}

export function resetPageMetadata(url = "/"): void {
  document.title = "";
  document.head
    .querySelectorAll(
      'link[rel="canonical"], meta[name="description"], meta[name="robots"], meta[property^="og:"], meta[name^="twitter:"]',
    )
    .forEach((node) => {
      node.remove();
    });
  window.history.replaceState({}, "", url);
}
