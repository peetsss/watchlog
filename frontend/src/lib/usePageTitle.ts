import { useEffect } from "react";

const SITE_URL = "https://watchlog.org";
const DEFAULT_DESCRIPTION =
  "watchlog — a warm, lobby-first movie club. Start a room, share the link, and let the club decide.";

function setMeta(attribute: "name" | "property", key: string, content: string) {
  let tag = document.head.querySelector<HTMLMetaElement>(`meta[${attribute}="${key}"]`);
  if (!tag) {
    tag = document.createElement("meta");
    tag.setAttribute(attribute, key);
    document.head.appendChild(tag);
  }
  tag.setAttribute("content", content);
}

function removeMeta(attribute: "name" | "property", key: string) {
  document.head.querySelector<HTMLMetaElement>(`meta[${attribute}="${key}"]`)?.remove();
}

function setCanonical(url: string) {
  let link = document.head.querySelector<HTMLLinkElement>('link[rel="canonical"]');
  if (!link) {
    link = document.createElement("link");
    link.setAttribute("rel", "canonical");
    document.head.appendChild(link);
  }
  link.setAttribute("href", url);
}

function removeCanonical() {
  document.head.querySelector<HTMLLinkElement>('link[rel="canonical"]')?.remove();
}

export function usePageTitle(
  title: string,
  description?: string,
  options: { canonical?: boolean } = {},
) {
  const canonical = options.canonical ?? true;

  useEffect(() => {
    const pageTitle = `${title} · watchlog`;
    const pageDescription = description ?? DEFAULT_DESCRIPTION;
    const url = `${SITE_URL}${window.location.pathname}`;

    document.title = pageTitle;
    setMeta("name", "description", pageDescription);
    setMeta("property", "og:title", pageTitle);
    setMeta("property", "og:description", pageDescription);
    setMeta("name", "twitter:title", pageTitle);
    setMeta("name", "twitter:description", pageDescription);
    if (canonical) {
      setMeta("property", "og:url", url);
      setCanonical(url);
    } else {
      removeMeta("property", "og:url");
      removeCanonical();
    }
  }, [title, description, canonical]);
}
