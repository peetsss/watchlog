import { existsSync, readFileSync } from "node:fs";

const nvmrc = new URL("../../.nvmrc", import.meta.url);
const packageJson = new URL("../package.json", import.meta.url);
const range = existsSync(nvmrc)
  ? readFileSync(nvmrc, "utf8").trim()
  : JSON.parse(readFileSync(packageJson, "utf8")).engines.node;
const requiredMajor = Number.parseInt(range.match(/\d+/)?.[0] ?? "", 10);
const currentMajor = Number(process.versions.node.split(".")[0]);

if (!Number.isInteger(requiredMajor) || currentMajor !== requiredMajor) {
  console.error(`watchlog needs Node ${range} (found ${process.version}). Run 'nvm use' first.`);
  process.exit(1);
}
