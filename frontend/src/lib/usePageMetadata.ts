import { useEffect } from "react";
import { useLocation } from "react-router-dom";
import metadataPolicy from "./metadata-policy.json" with { type: "json" };
import type { PageMetadata } from "./page-metadata";

const SITE_URL = metadataPolicy.siteUrl;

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

export function useDocumentMetadata(
  title: string,
  description: string,
  options: { canonical?: boolean; noindex?: boolean } = {},
) {
  const canonical = options.canonical ?? true;
  const noindex = options.noindex ?? false;
  const pathname = useLocation().pathname;

  useEffect(() => {
    const pageTitle = `${title} · watchlog`;
    const url = `${SITE_URL}${pathname}`;

    document.title = pageTitle;
    setMeta("name", "description", description);
    setMeta("property", "og:title", pageTitle);
    setMeta("property", "og:description", description);
    setMeta("name", "twitter:title", pageTitle);
    setMeta("name", "twitter:description", description);
    if (noindex) {
      setMeta("name", "robots", "noindex");
    } else {
      removeMeta("name", "robots");
    }
    if (canonical && !noindex) {
      setMeta("property", "og:url", url);
      setCanonical(url);
    } else {
      removeMeta("property", "og:url");
      removeCanonical();
    }
  }, [title, description, canonical, noindex, pathname]);
}

export function usePageMetadata(metadata: PageMetadata) {
  useDocumentMetadata(metadata.title, metadata.description, { noindex: metadata.noindex });
}
