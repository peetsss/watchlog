# watchlog production runbook

Day-two operations for the single-VPS Docker Compose deployment. TLS is
terminated by a reverse proxy on the host; everything else runs in Compose.
First-time setup lives in the [deployment guide](deployment.md).

## Required environment

Compose reads `.env`. The production values are:

| Variable | Value |
| --- | --- |
| `WATCHLOG_ENV` | `prod` |
| `WATCHLOG_SECRET_KEY` | long random value; required by production validation |
| `WATCHLOG_PUBLIC_URL` | `https://watchlog.example` |
| `WATCHLOG_ALLOWED_HOSTS` | public host plus `127.0.0.1,localhost` |
| `WATCHLOG_TRUSTED_ORIGINS` | public origin |
| `WATCHLOG_TRUSTED_PROXY_IPS` | proxy address as seen by the API, e.g. `172.18.0.0/16` |
| `WATCHLOG_MAX_REQUEST_BODY_BYTES` | `1048576` |
| `POSTGRES_PASSWORD` | long random value |
| `TMDB_ACCESS_TOKEN` | v4 read access token (v3 `TMDB_API_KEY` is the fallback) |
| `WATCHLOG_MAIL_BACKEND` | `resend` |
| `WATCHLOG_MAIL_FROM` | verified sender, e.g. `watchlog <hello@watchlog.org>` |
| `WATCHLOG_RESEND_API_KEY` | Resend key |
| `WATCHLOG_SENTRY_DSN` | optional Sentry DSN |

`WATCHLOG_SECRET_KEY` is reserved for signing use; rotating it does not revoke
sessions today, but production validation requires it. Keep
`127.0.0.1,localhost` in `WATCHLOG_ALLOWED_HOSTS`; the container health check and
the deploy readiness probe connect through loopback. Full defaults live in
`.env.template`; the validation rules live in
[architecture §12](architecture.md#12-configuration-and-security).

The deploy workflow writes the current release tag to `.env` as
`WATCHLOG_IMAGE`, so later Compose commands use the same image. Manual runs must
export it, for example `WATCHLOG_IMAGE=ghcr.io/<owner>/watchlog:v<version>`.

Do not store these values in Git. On the VPS, protect the file with:

```bash
chmod 600 .env
```

## Deploy

A release promotion runs the checks and then the deploy job:

1. reads the version from `pyproject.toml`;
2. requires the commit body to contain `chore(release): v<version>`;
3. verifies `ghcr.io/<owner>/watchlog:v<version>` exists;
4. SSHes to the VPS, fetches `main`, writes `WATCHLOG_IMAGE` to `.env`, pulls the
   image and runs `docker compose up -d --remove-orphans`;
5. waits up to 120 seconds for `/ready`, then fails with container logs if the
   API does not answer.

`docker compose up` runs the one-shot `migrate` service and then starts the API,
worker and beat. In production `/ready` returns only the status; dependency
detail is kept for development and tests.

For a manual deploy:

```bash
cd /srv/watchlog
export WATCHLOG_IMAGE=ghcr.io/<owner>/watchlog:v<version>
docker compose pull
docker compose up -d --remove-orphans
curl -fsS http://127.0.0.1:8000/ready
```

Confirm `migrate` exited 0 and the worker and beat containers are running.
Release and promotion are manual workflow dispatches; the VPS only pulls images.
The [deployment guide](deployment.md) has the full sequence.

![Release pipeline](diagrams/release-pipeline-dark.svg)

## Rollback

Deploy the previous version tag without rebuilding:

```bash
cd /srv/watchlog
export WATCHLOG_IMAGE=ghcr.io/<owner>/watchlog:v<previous>
docker compose pull
docker compose up -d --remove-orphans
```

Check whether the release added a migration. Do not auto-downgrade a schema the
old image cannot read; restore the database backup if a schema rollback is
required. Do not run `docker compose down -v` during rollback: it deletes named
data volumes.

Redis stores sessions and rate-limit counters. Set a `maxmemory` appropriate for
the host, use `noeviction`, and alert when used memory exceeds roughly 70%. Do
not use an eviction policy that silently discards rate-limit keys.

## Backup and restore

Recommended policy: one backup per day at 02:30 UTC, keep 14 days locally, copy
each dump off-host, and test a restore on staging once a quarter. Adjust the
schedule to the host’s disk budget, but do not leave the database without a
recent dump.

```bash
set -a
source .env
set +a
WATCHLOG_BACKUP_VIA_DOCKER=1 \
WATCHLOG_BACKUP_DIR=/srv/watchlog/backups \
WATCHLOG_BACKUP_RETENTION_DAYS=14 \
just backup
```

Set `WATCHLOG_BACKUP_REMOTE` to an rclone target to copy the dump off-host. The
script keeps the local dump for `WATCHLOG_BACKUP_RETENTION_DAYS` (14 by default),
writes a `0600` file inside a `0700` directory, and prints the path it wrote.

Restore into the running database container:

```bash
set -a
source .env
set +a
docker compose exec -T database pg_restore \
  -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
  --clean --if-exists --no-owner \
  < /srv/watchlog/backups/watchlog_v2-<timestamp>.dump
```

Database dumps contain emails, password hashes and email outbox payloads;
encrypt them at rest if the host or backup target is shared. A backup that has
never been restored is not a backup.

## Admin commands

Run the CLI inside the API container:

```bash
set -a
source .env
set +a
docker compose exec api python scripts/admin.py user disable alice
docker compose exec api python scripts/admin.py user enable alice
docker compose exec api python scripts/admin.py user delete alice
docker compose exec api python scripts/admin.py user revoke-sessions alice
docker compose exec api python scripts/admin.py group delete <group-uuid>
docker compose exec api python scripts/admin.py group revoke-invites <group-uuid>
docker compose exec api python scripts/admin.py email requeue --recipient alice@example.com
docker compose exec api python scripts/admin.py email requeue --id 123
```

`user disable` removes the user from active lobbies (promoting a replacement
host or deleting a hostless room), recomputes watched statuses for their groups,
publishes the lobby events and bumps the session epoch, so existing member
sessions are rejected on their next request even if Redis retains the keys.
`user enable` recomputes those statuses; it does not restore the old sessions.
`user revoke-sessions` bumps the epoch and deletes the Redis keys; run it as the
fast cleanup path or for an immediate forced logout. `group delete` publishes a `lobby_deleted` event for each active
lobby before the cascade removes it.

## Email

- Verify the sending domain in Resend and configure SPF, DKIM and DMARC before
  launch.
- Transactional mail is written to `email_outbox` in the same transaction as the
  token; the Celery email dispatcher sends it. The full lifecycle is in
  [architecture §9](architecture.md#9-email-and-account-flows).
- Failed rows are visible in the outbox and can be requeued with the admin CLI.
  Use `email requeue` after fixing the underlying Resend or rendering problem.
- Account security emails (password reset/change) should never be disabled.
- The console mailer is development/test only. Production refuses to start with
  `WATCHLOG_MAIL_BACKEND=console`.

## Catalogue and watch data

Lists, lobby pools and movie detail rows read from the local `movies` table.
Title search is a live TMDB call. Import the bundled TMDB CSV, then fill the gap
with the resumable catalogue sync:

```bash
just ingest --dry-run                 # parse the CSV without writing
just ingest --min-votes 50 --limit 50000
just sync-catalog --dry-run           # show the release-date gap and counts
just sync-catalog                     # fill the gap, month by month, resumable
```

The 582 MB CSV is not in the Docker build context. Upload it and mount it when
importing on a server. `sync_catalog.py` discovers paginated releases, splits a
month when it exceeds TMDB’s per-query cap, and imports only `Released` titles
with an overview. The daily beat job keeps the catalogue current afterwards.

Warm watch availability after an import:

```bash
just watch-providers --scope watchlists --limit 500
just watch-providers --scope popular --limit 500
```

Backfill credits on catalogue rows with a missing director, writer or cast.
Movie detail also fills them lazily on read:

```bash
docker compose exec api python scripts/backfill_credits.py --scope missing --limit 500
```

- TMDB movie metadata and images require a TMDB credential. Prefer the v4 access
  token; if both are set, the access token wins.
- Watch availability comes from TMDB’s `/watch/providers`, powered by JustWatch.
  Snapshots live in `movie_watch_regions` and `movie_watch_providers`; the daily
  task refreshes group-watchlist providers and the worker prefetches active
  finalists and lobby winners.
- `embed_movies.py` fills `movie_embeddings` for the configured model and
  digest. Dense retrieval is live; query-time hybrid is opt-in and defaults off.
  Compose defaults `WATCHLOG_OLLAMA_URL` to `host.docker.internal:11434`; the
  host-run CLI uses `127.0.0.1:11434`.
- Do not call JustWatch directly. Keep the TMDB and JustWatch attribution
  visible in the app; removing it can revoke API access.

## Deck data rollout

Deck ranking changes are flag-gated; the previous ranking path is one flag flip
away. The flags and rollback values live in `.env` and are passed by Compose:

| Variable | Default | Rollback |
| --- | --- | --- |
| `WATCHLOG_DECK_TIER_ENABLED` | `false` | set `false` (restores raw popularity ordering) |
| `WATCHLOG_SIGNAL_DAILY_POPULARITY_ENABLED` | `false` | set `false` |
| `WATCHLOG_SIGNAL_PROMOTION_ENABLED` | `false` | set `false` |
| `WATCHLOG_MDBLIST_FILL_ENABLED` | `false` | set `false` |
| `WATCHLOG_EXTERNAL_BLEND_WEIGHT` | `0` | set `0` (evergreen alone) |
| `WATCHLOG_EMBEDDING_TIER_ENABLED` | `false` | set `false` (whole-catalogue selection and import enqueue return) |

Roll out in order and observe each step before the next:

1. Record evaluation evidence on a production snapshot (do not use the synthetic
   corpus alone for this gate):

   ```bash
   docker compose exec api python scripts/eval_recommendations.py --source groups --out-dir /tmp/deck-eval
   ```

   The report covers `taste`, `popularity`, `fallback`, `evergreen`, `blended`
   and `random` with hit rate at pool size, genre diversity, member
   coverage/fairness, repeat overlap and leakage counts. Pass
   `--blend-weight 0.25` to evaluate a candidate weight; the harness exits
   non-zero when embeddings, ranking signals or required external scores are
   missing.
2. Enable `WATCHLOG_DECK_TIER_ENABLED=true`.
3. Enable `WATCHLOG_SIGNAL_DAILY_POPULARITY_ENABLED=true` and
   `WATCHLOG_SIGNAL_PROMOTION_ENABLED=true`.
4. Set `MDBLIST_API_KEY`, confirm the internal-only setup with MDBList guidance,
   then enable `WATCHLOG_MDBLIST_FILL_ENABLED=true`. Keep
   `WATCHLOG_EXTERNAL_BLEND_WEIGHT=0` until evaluation evidence supports a
   non-zero weight; raise it in small steps with the report from step 1.
5. Prune out-of-tier embeddings and enable the embedding tier:

   ```bash
   docker compose exec api python scripts/embed_movies.py --coverage
   docker compose exec api python scripts/prune_embeddings.py --dry-run
   docker compose exec api python scripts/prune_embeddings.py
   ```

   Then set `WATCHLOG_EMBEDDING_TIER_ENABLED=true`. If a rebuild fails after the
   prune commit, run `scripts/prune_embeddings.py --reindex`.
6. `scripts/embed_movies.py --coverage` is the coverage report by tier
   (`tier_0`, `tier_1`, `tier_2`) and vote bucket, with movie, embedded and
   coverage counts; use it before and after the prune.

If deck quality regresses, revert the affected flag in `.env` and restart the
API, worker and beat containers. Embedding vectors are additive except for the
explicit prune; the previous ranking paths need no schema change.

## Retrieval

Migration `000d` adds the lexical fields, search-document function and trigger.
The trigger fills new and updated rows; existing rows need the backfill. Creating
the GIN indexes takes a write lock on `movies`, so run the migration in a
maintenance window on a large catalogue. The `pg_trgm` and `unaccent` extensions
must be installable by the database owner.

```bash
just backfill-retrieval
```

It is resumable (2000 rows per batch) and ends with `VACUUM (ANALYZE) movies`.
Verify before serving traffic:

```sql
select count(*) from movies where search_vector is null;
```

It must return 0. The 77,677-row local catalogue takes about eight minutes.

`just eval-retrieval` defaults to `naive,lexical`; pass
`--strategies naive,lexical,vector,hybrid` to compare all four. Vector and
hybrid need the Ollama runtime and a populated `movie_embeddings` table.

### Dense retrieval

Migration `000e` adds `movie_embeddings`; `000f` is destructive and drops the
legacy `movies.embeddings` column and its HNSW index. `DROP COLUMN` takes an
`ACCESS EXCLUSIVE` lock on `movies`. A downgrade recreates an empty column, not
the 8B vectors; treat the vector cutover as one-way.

Deploy applies `000e` and `000f` together. Immediately after the deploy:

```bash
just embed --limit 500   # smoke
just embed               # full catalogue
just embed --verify      # exits non-zero when coverage is zero
```

`just embed --verify` reports coverage and nearest neighbours for the configured
model and digest. The dense stage is live. Set
`WATCHLOG_EMBEDDING_REFRESH_ENABLED=true` only after the backfill; it gates both
the per-insert refresh and the nightly sweep. `WATCHLOG_EMBEDDING_QUERY_ENABLED`
gates query-time hybrid; it defaults false, so the search box stays lexical.
Enable it for semantic discovery; it falls back to lexical when the table is
empty.

Compose passes the embedding settings to the API, worker and beat;
`WATCHLOG_OLLAMA_URL` defaults to `host.docker.internal:11434`. Ollama listens
on `127.0.0.1` by default, so bind it to a container-reachable interface
(`OLLAMA_HOST=0.0.0.0:11434`, firewalled to the Docker subnet) or run it as a
service on the `watchlog` network before enabling refresh. The model digest is
an operator label, not the Ollama artifact hash; re-pull the tag and bump the
digest when the model bytes change.

The backfill is resumable and re-embeds rows whose source document changed. The
HNSW index is created with the table. `movie_embeddings` is the only vector
store; after a digest cutover, delete retired rows when they are no longer
needed:

```sql
delete from movie_embeddings where model_digest <> :active;
```

## Search

The API searches the local catalogue (lexical, or hybrid when a query embedding
is available) and falls back to TMDB when fewer than three local hits remain.
Query embeddings are cached in Redis for 24 hours. If Redis is unavailable, the
cache is bypassed and Ollama is still used; if Ollama is unavailable or slow,
the request stays lexical.

`search_events` records the query, media type, year, strategy, result ids,
latency and TMDB fallback, plus frontend click/add interactions. Rows older than
`WATCHLOG_SEARCH_EVENT_RETENTION_DAYS` (90) are deleted by the nightly
`cleanup-search-events` task. The table stores query text and a pseudonymous
viewer key; it has no IP address or user agent.

## Account deletion

For the first release, account deletion is support-assisted. Ask the user to
export their data from Account settings, then run:

```sh
docker compose exec api python scripts/admin.py user delete alice
```

The command removes the account from active rooms and publishes the resulting
Lobby events, deletes the member's personal entries, group comments, memberships
and search events, recomputes watched statuses in sorted group order and deletes
the user. It refuses when the account is the last member of a group; transfer or
delete that group first.

## Logging

Uvicorn access logs are disabled in the API entrypoint and the dev stack. The
app request log includes the method, redacted path and client IP; tokens in
invite paths and query strings are replaced with `[REDACTED]`.

If the host proxy keeps access logs, redact or disable the invite and token
paths there too. Do not forward token-bearing URLs to a third-party log service.

## Incident checks

| Symptom | Check |
| --- | --- |
| API unavailable | Host proxy, API logs, `/ready`, database and Redis health |
| WebSocket issues | Proxy upgrading `/ws`, Redis health, `wss://` in the CSP |
| Port 8000 reachable publicly | Stop the stack and fix the loopback publish rule; direct API access bypasses TLS and spoofs client IPs |
| Email missing | `email_outbox.status`, worker logs and the Resend dashboard |
| Watch data missing | Provider snapshot row, TMDB credential and Celery worker logs |
| Suspicious account | Disable the user, revoke sessions and review group invites |
| Deploy failed | `migrate` and API logs, image tag, `/ready`, then roll back |
