import { readFileSync, statSync } from "node:fs";
import path from "node:path";
import { spaShellStatus } from "./src/lib/spa-routes.ts";

function isPassthroughPath(pathname) {
  if (["/api", "/ws", "/health"].includes(pathname)) return true;
  return ["/api/", "/ws/", "/health/", "/@", "/src/", "/node_modules/", "/__vite"].some((prefix) =>
    pathname.startsWith(prefix),
  );
}

function isFile(filePath) {
  try {
    return statSync(filePath).isFile();
  } catch {
    return false;
  }
}

function isExistingFile(root, publicDir, pathname) {
  for (const base of [publicDir, root]) {
    const resolved = path.resolve(base, `.${pathname}`);
    if (resolved !== base && !resolved.startsWith(`${base}${path.sep}`)) continue;
    if (isFile(resolved)) return true;
  }
  return false;
}

export function spaDevStatus() {
  let root = process.cwd();
  let publicDir = path.join(root, "public");
  return {
    name: "spa-dev-status",
    apply: "serve",
    configResolved(config) {
      root = config.root;
      publicDir = config.publicDir || path.join(root, "public");
    },
    configureServer(server) {
      server.middlewares.use(async (req, res, next) => {
        if (req.method !== "GET" && req.method !== "HEAD") return next();
        const rawUrl = req.url ?? "/";
        const pathname = rawUrl.split(/[?#]/, 1)[0] ?? "/";
        if (isPassthroughPath(pathname) || isExistingFile(root, publicDir, pathname)) return next();

        try {
          const shell = readFileSync(path.join(root, "index.html"), "utf8");
          let transformUrl = "/";
          try {
            if (decodeURIComponent(rawUrl).length) transformUrl = rawUrl;
          } catch {
            transformUrl = "/";
          }
          const html = await server.transformIndexHtml(transformUrl, shell);
          res.statusCode = spaShellStatus(pathname);
          res.setHeader("Content-Type", "text/html; charset=utf-8");
          res.setHeader("Cache-Control", "no-cache");
          res.end(req.method === "HEAD" ? undefined : html);
        } catch (error) {
          next(error);
        }
      });
    },
  };
}
