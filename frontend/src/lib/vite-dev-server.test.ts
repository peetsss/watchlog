import { createServer, type ViteDevServer } from "vite";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import spaRouteCases from "./spa-route-cases.json";

const frontendRoot = ".";

const KNOWN_ROUTES = spaRouteCases.known_routes;
const MISSING_PATHS = spaRouteCases.missing_routes;

let server: ViteDevServer;
let baseUrl: string;

beforeAll(async () => {
  server = await createServer({
    root: frontendRoot,
    configFile: `${frontendRoot}/vite.config.ts`,
    logLevel: "silent",
    server: { port: 0, strictPort: false, host: "127.0.0.1" },
  });
  await server.listen();
  const address = server.httpServer?.address();
  if (!address || typeof address === "string") throw new Error("Vite server has no TCP address");
  baseUrl = `http://127.0.0.1:${address.port}`;
}, 30_000);

afterAll(async () => {
  await server?.close();
});

describe("Vite dev server SPA status parity", () => {
  it.each(KNOWN_ROUTES)("returns 200 with the SPA shell for known route %s", async (path) => {
    const response = await fetch(`${baseUrl}${path}`);

    expect(response.status).toBe(200);
    expect(response.headers.get("content-type")).toContain("text/html");
    expect(await response.text()).toContain('<div id="root">');
  });

  it.each(MISSING_PATHS)("returns 404 with the SPA shell for unknown path %s", async (path) => {
    const response = await fetch(`${baseUrl}${path}`);

    expect(response.status).toBe(404);
    expect(response.headers.get("content-type")).toContain("text/html");
    expect(await response.text()).toContain('<div id="root">');
  });

  it("returns the SPA shell for malformed percent-encoded routes", async () => {
    const response = await fetch(`${baseUrl}/lobby/%E0%A4%A`);

    expect(response.status).toBe(200);
    expect(response.headers.get("content-type")).toContain("text/html");
    expect(await response.text()).toContain('<div id="root">');
  });

  it.each(spaRouteCases.double_leading_slash_routes)(
    "returns 404 with the SPA shell for double-leading-slash path %s",
    async (path) => {
      const response = await fetch(`${baseUrl}${path}`);

      expect(response.status).toBe(404);
      expect(response.headers.get("content-type")).toContain("text/html");
      expect(await response.text()).toContain('<div id="root">');
    },
  );

  it("rejects percent-encoded slashes and accepts escaped known characters like production", async () => {
    const encodedSlash = await fetch(`${baseUrl}/lobby/a%2Fb`);
    expect(encodedSlash.status).toBe(404);
    expect(encodedSlash.headers.get("content-type")).toContain("text/html");
    expect(await encodedSlash.text()).toContain('<div id="root">');

    const escapedKnown = await fetch(`${baseUrl}/groups/cr%65w`);
    expect(escapedKnown.status).toBe(200);
    expect(escapedKnown.headers.get("content-type")).toContain("text/html");
    expect(await escapedKnown.text()).toContain('<div id="root">');
  });

  it("injects the boot config attribute into the dev SPA shell", async () => {
    const response = await fetch(`${baseUrl}/`);

    expect(response.status).toBe(200);
    const html = await response.text();
    expect(html).toContain('src="/boot-preload.js"');
    expect(html).toMatch(/data-watchlog-boot-config="[^"]+"/);
  });

  it("returns the SPA shell with 404 for raw curl-style requests", async () => {
    const response = await fetch(`${baseUrl}/not-a-page`, { headers: { Accept: "*/*" } });

    expect(response.status).toBe(404);
    expect(await response.text()).toContain('<div id="root">');
  });

  it("returns 200 for root and 404 for all-slash non-root paths like production", async () => {
    const root = await fetch(`${baseUrl}/`);
    const slashes = await fetch(`${baseUrl}//`);

    expect(root.status).toBe(200);
    expect(slashes.status).toBe(404);
    expect(slashes.headers.get("content-type")).toContain("text/html");
    expect(await slashes.text()).toContain('<div id="root">');
  });

  it("passes public files and source modules through to Vite", async () => {
    const robots = await fetch(`${baseUrl}/robots.txt`);
    const sitemap = await fetch(`${baseUrl}/sitemap.xml`);
    const logo = await fetch(`${baseUrl}/brand/watchlog-icon.svg`);
    const main = await fetch(`${baseUrl}/src/main.tsx`);

    expect(robots.status).toBe(200);
    expect(await robots.text()).toContain("User-agent");
    expect(sitemap.status).toBe(200);
    expect(await sitemap.text()).toContain("<urlset");
    expect(logo.status).toBe(200);
    expect(logo.headers.get("content-type")).toContain("image/svg+xml");
    expect(main.status).toBe(200);
    expect(main.headers.get("content-type")).toMatch(/javascript/);
  });
});
