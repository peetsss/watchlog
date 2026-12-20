import { describe, expect, it } from "vitest";
import indexHtml from "../../index.html?raw";
import { injectBootConfig } from "../../vite-plugin-boot-config.js";
import { BOOT_CONFIG } from "./boot-config";

describe("boot config plugin", () => {
  it("attaches the shared boot config to the preload script without inline code", () => {
    const html = injectBootConfig(indexHtml);
    const document = new DOMParser().parseFromString(html, "text/html");
    const script = document.querySelector<HTMLScriptElement>('script[src="/boot-preload.js"]');

    expect(script).not.toBeNull();
    expect(script?.getAttribute("async")).not.toBeNull();
    expect(script?.dataset.watchlogBootConfig).toBe(JSON.stringify(BOOT_CONFIG));
    expect(html).not.toContain("__watchlogBootConfig");
    expect(injectBootConfig(html)).toBe(html);
  });
});
