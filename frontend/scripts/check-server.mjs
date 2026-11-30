const base = process.env.WATCHLOG_URL ?? "http://localhost:5173";

try {
  const response = await fetch(base, { signal: AbortSignal.timeout(2_000) });
  if (!response.ok) throw new Error(`status ${response.status}`);
} catch {
  console.error(`watchlog e2e needs the SPA at ${base}; start it with 'just frontend' first.`);
  process.exit(1);
}
