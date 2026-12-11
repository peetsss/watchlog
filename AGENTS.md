# watchlog

- Architecture: `docs/architecture.md`; diagrams: `docs/diagrams/README.md`.
- Domain terms: `GLOSSARY.md`.
- Backend checks: `just check`. SPA checks: `just frontend-check`.
- Full local gate: `just check`, `just frontend-check`, then `just frontend-verify` with the dev stack.
- Tests share the `watchlog_test` database; run them serially.
- UI changes: start the dev stack and run `just frontend-verify` before reporting. CI runs `verify:all` in the `browser` job.
- Feature review: run `just review-evidence` and include the log path in the brief. Review subagents may not have shell access; the log is the evidence.
- Production: `/srv/watchlog` on the VPS. Use `docs/production-runbook.md`. Embeddings and admin run inside the API container (`docker compose exec api python scripts/...`), not through `just` on the host.
- Plans and local state: `docs/retrieval-handoff.md`, `docs/retrieval-roadmap.md` and `docs/session-handoff.md` are local/untracked. Read them from `/home/peets/Documents/personal/watchlog/docs/`; never commit them.
- Commits: small and focused. If `just check` and `just frontend-check` are green, commit with `SKIP_PRECOMMIT=1`; otherwise let the hook run.
