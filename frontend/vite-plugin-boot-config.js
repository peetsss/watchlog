import { bootConfigAttribute } from "./src/lib/boot-config.ts";

const BOOT_SCRIPT_TAG = /<script\b(?=[^>]*\bsrc=["']\/boot-preload\.js["'])[^>]*>/i;

export function injectBootConfig(html) {
  const attribute = ` data-watchlog-boot-config="${bootConfigAttribute()}"`;
  return html.replace(BOOT_SCRIPT_TAG, (tag) => {
    if (tag.includes("data-watchlog-boot-config=")) return tag;
    return tag.replace(/\s*\/?>$/, (closing) => `${attribute}${closing}`);
  });
}

export function bootConfigPlugin() {
  return {
    name: "boot-config",
    transformIndexHtml: injectBootConfig,
  };
}
