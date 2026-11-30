import { readFileSync } from "node:fs";

const required = readFileSync(new URL("../../.nvmrc", import.meta.url), "utf8").trim();
const requiredMajor = Number.parseInt(required, 10);
const currentMajor = Number(process.versions.node.split(".")[0]);

if (!Number.isInteger(requiredMajor) || currentMajor !== requiredMajor) {
  console.error(`watchlog needs Node ${required} (found ${process.version}). Run 'nvm use' first.`);
  process.exit(1);
}
