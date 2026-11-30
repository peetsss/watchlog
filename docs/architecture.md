# watchlog backend architecture

A working description of how the FastAPI backend is put together, where state
lives, and which invariants the code relies on. It describes the current code,
not an aspirational design.

## 1. Runtime shape

One image runs every backend role. `scripts/api_entrypoint.py` starts Uvicorn
for the API; the Celery command starts workers; a second Celery process runs
beat. Migrations run as a one-shot Compose service before the API and workers
start.

```text
Browser
  ├── HTTPS /api/* ───────┐
  └── WSS   /ws/* ────────┤
                          ▼
                 host reverse proxy          (TLS, configured outside the repo)
                          │
                          ▼
                    FastAPI / Uvicorn       ── PostgreSQL 18 + pgvector
                          │                 ── Redis 8 (sessions, pub/sub, broker DB 1)
                          │
                    Celery worker + beat    ── Resend (email)
                                            ── TMDB / JustWatch (watch data)
```

In production the API publishes only on `127.0.0.1:8000`; the host proxy is the
public entry point. Redis databases are split by convention: DB 0 for sessions,
CSRF and rate limits, DB 1 for the Celery broker.

## 2. Code map

| Path | Responsibility |
| --- | --- |
| `app/main.py` | Composition root: settings, lifespan resources, middleware, routers, SPA serving |
| `app/api/routers/` | Thin HTTP/WebSocket endpoints; request parsing and response schemas |
| `app/api/deps.py` | Authentication, viewer resolution, TMDB client, settings and DB dependencies |
| `app/services/` | Business logic and transactions: accounts, groups, lobbies, invites, email, watch data |
| `app/domain/lobby/` | Pure, immutable lobby state machine (`Game`) with no database or framework imports |
| `app/models/` | SQLAlchemy 2 models and table constraints |
| `app/schemas/` | Pydantic request/response contracts; the source of the OpenAPI document |
| `app/realtime/` | WebSocket endpoint and the Redis-backed lobby pub/sub hub |
| `app/tasks/` | Celery tasks for email, guest cleanup, watch-provider refresh and catalogue sync |
| `app/clients/` | Outbound HTTP clients for Resend and TMDB |
| `app/core/` | Config, sessions, CSRF, rate limits, DB engine, errors, logging, security headers |
| `alembic/` | Versioned schema migrations; one head, checked in CI |
| `scripts/` | Operational entrypoints: API startup, ingest, embeddings, admin, backups |

Dependencies point inward: routers depend on services and schemas; services
depend on models, the lobby engine and clients. The lobby engine depends on
nothing but the standard library.

## 3. Request lifecycle

Middleware is registered in `app/main.py`. Starlette runs the last-added
middleware first, so a request passes through:

1. `RequestContextMiddleware` — request ID, structured access logging, timing.
2. `SecurityHeadersMiddleware` — CSP, `X-Frame-Options`, `Referrer-Policy`,
   Permissions-Policy; HSTS in production.
3. `TrustedHostMiddleware` — `WATCHLOG_ALLOWED_HOSTS`; skipped in tests.
4. `RequestBodyLimitMiddleware` — rejects oversized declared or streamed bodies
   with `413 request_too_large`; allowed HTTP bodies are buffered up to the
   configured limit before parsing.
5. `SessionMiddleware` — reads the session cookie from Redis, refreshes its TTL,
   and exposes `SessionData` on `request.state`.
6. `CSRFMiddleware` — for unsafe methods, checks the `X-CSRF-Token` header equals
   both the CSRF cookie and the session’s CSRF value, then validates `Origin`
   (falling back to `Referer`).
7. Router → dependencies → service → SQLAlchemy session.

A request-scoped `AsyncSession` comes from `app/core/db.py`
(`expire_on_commit=False`, `autoflush=False`). Mutating modules flush and own
their transaction; multi-step request flows wrap the sequence in
`app/core/uow.py` so one failure rolls back every step (registration and guest
login use it). Read endpoints do not write, except the on-demand
watch-availability refresh in the movie detail module and the guest-session
touch that extends an active guest’s expiry. Lobby mutations additionally
receive a session whose `db.info` carries the pub/sub publisher, so state changes
can be broadcast after the transaction.

All errors use one envelope:

```json
{"error": {"code": "invalid_request", "message": "The request body or parameters are invalid."}}
```

`AppError`, lobby-domain errors, validation errors, HTTP errors and unexpected
exceptions are mapped centrally in `app/core/errors.py`; unexpected exceptions
log with the request ID and return a generic 500. Rate-limit responses add
`Retry-After`.

## 4. Identity, sessions and authorisation

There are three session kinds in `SessionData`:

| Kind | Identity | Default TTL |
| --- | --- | --- |
| `member` | `user_id` | 14 days |
| `guest` | `guest_id` | 24 hours |
| `anonymous` | none; used to bootstrap CSRF | 1 hour |

Session IDs are random, stored server-side in Redis, and sent in an HttpOnly,
`SameSite=Lax` cookie. Production adds `Secure` and the `__Host-` prefix and
uses the `__Host-wl_session` name; the CSRF cookie stays readable by the SPA.
Login, registration and guest claim rotate the session ID. Password reset and
password change revoke every session for the user. If the revocation store is
unreachable, the password change is kept, cookies are cleared, and the response
is 503 `session_revocation_failed`; some server-side sessions may survive until
their TTL. Clients should treat the password as changed and sign in again.

`Viewer` (`app/services/identity.py`) is exactly one of a member or a guest.
Anonymous callers can read a join preview but cannot join, vote or hold a seat.
`CurrentUser` requires a member session; `LobbyViewer` accepts either identity;
`VerifiedUser` additionally enforces the soft email gate used by group creation,
invite links and joining a group.

Every entry point resolves principals through `app/services/viewer_session.py`:
`resolve_member` and `resolve_guest` apply the active, claimed and expiry rules,
`resolve_viewer` touches a guest and builds the `Viewer`, and `refresh_session`
slides the Redis TTL and `last_seen` on the same schedule for HTTP middleware and
WebSocket authentication. The session cookie is refreshed on every authenticated
response so its browser lifetime follows the server-side TTL. When a member
session is found inactive, the dependency revokes the Redis row and the session
middleware clears both auth cookies on that response, so `/me`, `/auth/session`
and the WebSocket agree on what "revoked" means.

A guest is a row in `guests` with an expiry. Active play extends the expiry; an
expired guest cannot be claimed. When a guest registers or logs in, claim runs
automatically:

- guest lobby participants are converted to member participants;
- if the member was already in the room, ready flags merge and the guest’s
  votes and pick move to the existing participant, with duplicates dropped;
- if the guest was host, the surviving participant becomes host;
- the guest row is marked claimed, gets a non-null expiry at claim time and is
  never reused. Keeping the expiry non-null prevents a later user-delete FK
  `SET NULL` from making the claimed row look active again.

This is the invariant behind “claim keeps your votes, picks and host seat”. If the
claim raises, login/registration abort before rotating to a member session, so the
guest seat stays available for a retry. If the guest has expired or was already
claimed, the claim returns no guest and auth continues without the seat.

## 5. Data model

| Table | Purpose |
| --- | --- |
| `users` | Accounts, email state, region, password hash, active flag |
| `guests` | Temporary identities with expiry and claim marker |
| `groups` | Clubs with name and description; the creator becomes an `admin` member |
| `group_memberships` | Membership and `admin`/`member` role |
| `group_movies` | Watchlist rows with status (`up_next`, `watched`) |
| `reviews` | One member score and optional comment per watchlist film |
| `movies` | Local TMDB catalogue, genres, credits, metadata, optional embeddings |
| `lobbies` | Room type, status, JSONB pool/finalists, host, winner, version |
| `lobby_participants` | Member or guest seat, display name, ready flag, host link |
| `lobby_votes` | One choice per participant per pool film |
| `lobby_picks` | One final-round pick per participant |
| `group_invites` | SHA-256 hashed invite tokens with expiry and revocation |
| `email_tokens` | SHA-256 hashed verification/reset/change tokens |
| `email_outbox` | Transactional email queue with status and retry metadata |
| `movie_watch_regions` | Availability snapshot per movie and region, TTL metadata |
| `movie_watch_providers` | Normalised offers per region/movie/type/provider |

Constraints carry important invariants: one active lobby per group, one seat per
member per lobby, unique invite token hashes, two-letter uppercase region codes,
valid lobby statuses and offer types. `movies.embeddings` exists because the
catalogue schema supports it, but retrieval/RAG is not part of the product.
Alembic is the only schema authority; `alembic check` fails CI on drift.

## 6. Lobby state machine

The domain model is a frozen `Game` dataclass with immutable transitions in
`app/domain/lobby/engine.py`. Services load a `Lobby`, build a `Game`, apply one
transition and persist the result. The UI never computes a vote, reveal or
winner.

```text
ready ──start──▶ playing ──last film / advance──▶ final_round ──finalize──▶ finished
                    │                               │
                    └── advance / next-round ───────┘
```

Rules:

- A room is `group` (members only) or `open` (guests allowed).
- Group rooms start with every current active member in a seat. A member who
  leaves may rejoin while the room is still `ready`; once it starts, seats are
  locked.
- The pool is 25 random non-adult films, excluding the group’s existing
  watchlist for group rooms.
- Ready players are the players; unready members are removed on start. The host
  cannot leave.
- Each playing film receives one vote per player: `interested`, `watched` or
  `not_interested`. Votes stay hidden until everyone has voted.
- A unanimously `interested` film is added to the finalists, up to 10.
- `next-round` moves to the next film after a reveal; `advance` skips an
  unrevealed film. Reaching 10 finalists or exhausting the pool enters the final
  round; if no film qualified, the room finishes without a winner.
- In the final round each player picks one finalist. Picks stay hidden until all
  picks are in.
- `finalize` awards the winner to the most-picked finalist; ties break
  deterministically by the lower movie id. For group rooms the winner is written
  to the group watchlist.
- `start`, `advance`, `end` and `restart` are host-only; `next-round` is open to
  any player after the reveal. `finalize` is host-only until every pick is in,
  then any player may trigger it.
- `restart` creates a new lobby and emits a restart event; the old room stays
  finished.
- Every mutation increments `version`. REST state responses expose an `ETag` of
  `"v<version>"` and support `If-None-Match`.

Group watch status: a movie moves to `watched` once more than half of the
current active members have scored it. Inactive accounts keep their membership
row but do not count toward the threshold, seating or group reads. Recomputing
after a membership change can promote or demote a movie to match the current
membership; scoring only promotes. A manual status override is replaced by the
next membership change. Home-log timestamps use only active members’ reviews.

Lobby writes take a row lock (`SELECT … FOR UPDATE`) and are serialised per
room. Guest-seat writers lock the Guest row before the group and lobby rows
(Guest → Group → Lobby); `lock_active_guest` is the entry point for that guard.
HTTP and WebSocket writes enter through `app/services/lobby_intents.py`: the
intent binds the publisher, defers the store's commits, runs the transition,
commits once, projects the personalised state after commit and flushes queued
events. Restart creates its successor and queues `LobbyRestarted` inside that
same commit, so a successor cannot be committed without its event. Create, join
and action are separate intent families; the store remains usable standalone for
workers and direct service tests.

Lobby events are queued on the session, discarded on an outer rollback and
flushed after commit; a savepoint rollback leaves the queue to its caller, which
discards the prefix it owns. A publish without a bound publisher is an error
rather than a silent no-op. A deferred session turns a `PUBLISH` policy into
`QUEUE` until the intent commits. After commit, a `LobbyChanged` or
`LobbyRestarted` event is published to Redis; clients receive the full
personalised state, not a patch.

## 7. Realtime

`/ws/lobby/<uuid>/` authenticates from the same session cookie, checks the
`Origin` header against trusted origins, and closes with:

| Code | Meaning |
| --- | --- |
| `4401` | No valid session |
| `4403` | Not a member / untrusted origin |
| `4404` | Lobby not found |
| `4000` | The viewer left |
| `4001` | A restart moved the room |
| `1011` | Session revalidation failed transiently; the client reconnects |

On connect and after every change the server sends `lobby.state` with the full
personalised state. An accepted action always produces a reply: a changed action
may be answered by the broadcast event, an unchanged action is acknowledged with
the current state, and the descriptor's effect decides whether the socket sends
`lobby.left` and closes `4000`, or sends `lobby.restarted` and closes `4001`.
Every broadcast revalidates the viewer before sending state; passive broadcasts
do not extend the session TTL or touch a guest expiry.
The hub uses one Redis channel per lobby (`watchlog:lobby:<uuid>`) so multiple API
processes see the same events. The worker cleanup path publishes through the same
`channel_for` and `serialize_event` codec via `publish_events_sync`, so the API
and Celery cannot drift on channel name or payload. The SPA reconnects with
backoff, ignores stale versions and falls back to `GET /api/lobby/<uuid>/` when
the socket is unavailable.

## 8. Email and account flows

Email is transactional, not fire-and-forget:

1. The service hashes the token, stores it in `email_tokens` and writes a row to
   `email_outbox` in the same database transaction.
2. `app/services/email_outbox.py` owns the delivery lifecycle: claim, leases,
   attempt ceiling, retry clock, terminal state and cleanup. Beat enqueues
   `watchlog.email.dispatch_outbox` every 5 seconds; a claimed row is marked
   `queued` with a 60-second lease, and the next dispatch recovers a queued row
   whose lease expired, covering a crash before the broker enqueue.
3. A worker claims rows, sends through Resend (or logs in development), and
   records `sent`/`failed` with attempts and backoff (up to 8 attempts, capped at
   one hour). Both the dispatch claim and the send claim enforce the attempt
   ceiling, so a crashed attempt recovered from the queue cannot become attempt
   9; it is marked `failed` with `Retry limit reached`. Completion writes are
   fenced on the row's current status and attempt number, so a slow attempt
   cannot overwrite a newer outcome. Pending rows whose retry is not due yet are
   skipped, so duplicate broker messages cannot bypass the backoff.

Tokens are single-use, SHA-256 hashed at rest, and replacing a token invalidates
the previous one for that purpose. TTLs: verification 24 h, password reset 1 h,
email change 24 h. Password reset and password change revoke all sessions.
Changing email writes the new address only after the new address confirms.
Account export is self-serve JSON; deletion is support-assisted for the first
release.

## 9. TMDB and watch availability

The API uses an async TMDB client; Celery tasks use a synchronous client. Watch
availability is a Postgres snapshot, never a live request from a list render:

- `movie_watch_regions` holds the JustWatch deep link, fetch time, last error and
  offer count per movie/region.
- `movie_watch_providers` holds normalised `flatrate`/`free`/`ads`/`rent`/`buy`
  offers with provider id, name, logo path and display priority.
- Cached data is fresh for 24 hours (`WATCHLOG_WATCH_PROVIDER_TTL_SECONDS`).
  Stale rows render immediately with `stale: true` and refresh in the background
  or on the next detail request.
- A failed fetch records `last_error` and `last_attempt_at`, unless a newer
  snapshot landed while the attempt was in flight. The same movie/region is not
  retried for 15 minutes unless a refresh is forced. A failed row with no
  previous snapshot makes the detail sheet show temporarily unavailable rather
  than “nothing streaming”; the compact lobby view omits the badge.
- Snapshot writes take a row lock on `movie_watch_regions` before replacing
  providers, so API and Celery refreshes cannot interleave.
- The film sheet refreshes on demand. Lobby finalists use cached rows only.
- Beat refreshes group-watchlist movies daily and prefetches active finalists
  every two minutes. The daily query selects stale or missing default-region
  rows only, skips recent failures and movies without a TMDB id, and applies the
  refresh limit after that filter. `just watch-providers` backfills on demand.

TMDB metadata and JustWatch availability require visible attribution; removing
it can revoke API access. Availability is regional (`PL` by default) and can
change.

TMDB rate-limits requests to roughly 40 per second per IP. The sync clients
pace themselves to `WATCHLOG_TMDB_RATE_LIMIT_PER_SECOND` (10 by default), honour
`Retry-After` on 409/429 responses and back off on server errors. One refresh
policy is shared by the film-detail GET, the daily worker, the stale sweep and
the backfill CLI: freshness and a 15-minute failure backoff gate the fetch, and
a region-row lock makes the first upsert race-safe. The backfill also honours a
per-run request budget so a large import can be spread over several runs instead
of one long marathon.

## 10. Background jobs

| Task | Schedule | Purpose |
| --- | --- | --- |
| `email.dispatch_outbox` | 5 s | Enqueue pending email rows |
| `email.cleanup_tokens` | hourly at :15 | Delete expired tokens |
| `email.cleanup_outbox` | daily 03:30 | Prune old sent/failed rows |
| `guests.cleanup_expired` | 5 min | Delete expired guests, transfer host or delete empty open rooms |
| `guests.cleanup_lobbies` | 15 min | Delete open rooms idle for 24 h |
| `watch.refresh_stale` | daily 04:00 | Refresh stale group-watchlist availability |
| `watch.prefetch_active_finalists` | 2 min | Warm availability for live final rounds |
| `catalog.sync_recent_movies` | daily 05:15 | Discover newly released movies, insert new, refresh scores |
| `catalog.sync_recent_series` | daily 05:25 | Discover newly premiered series, insert new, refresh scores |

Workers initialise their own settings, logging, Sentry and sync SQLAlchemy
engine per process. Results are ignored; state lives in Postgres.

## 11. Configuration and security

`Settings` is a Pydantic settings object with the `WATCHLOG_` prefix and
standard `POSTGRES_*` aliases. Production validation refuses the development
secret and secrets shorter than 32 characters, requires a public URL, non-empty
allowed hosts and trusted origins that include the public URL’s origin, and,
when Resend is enabled, both `MAIL_FROM` and an API key. Notable switches:

| Setting | Default | Effect |
| --- | --- | --- |
| `WATCHLOG_RATE_LIMIT_ENABLED` | `true` | Redis fixed-window limits per route |
| `WATCHLOG_REQUIRE_VERIFIED_EMAIL` | `true` | Soft gate on group creation, invites and joining |
| `WATCHLOG_LEGACY_GROUP_JOIN_ENABLED` | `false` | Keeps the old UUID join endpoint off |
| `WATCHLOG_DOCS_ENABLED` | `false` | Serves `/api/docs` and `/api/openapi.json` |

Security controls: Argon2 password hashing, constant-time CSRF comparison,
session rotation on privilege changes, hashed invite and email tokens, rate
limits keyed on hashed identities, CSP/Permissions-Policy/HSTS headers, trusted
hosts, and an error envelope that never leaks exception text. Invite links are
valid for seven days; creating one revokes the group’s previous live link.

## 12. Testing strategy

- `pytest` creates `watchlog_test`, applies Alembic migrations once per session
  and truncates tables between tests. API tests use a real Postgres and Redis
  engine; only the TMDB client and external mailer are replaced.
- `MemorySessionStore` and `MemoryLobbyHub` replace Redis for API tests; the
  memory rate limiter replaces the Redis script.
- The lobby engine has its own pure unit tests and needs no fixtures.
- Celery tasks are tested by calling `.apply()` with a worker runtime pointed at
  the test database.
- Playwright flows in `frontend/` exercise the SPA against a running dev stack;
  they are intentionally separate from `just check`. The DB helpers refuse a
  non-local `WATCHLOG_URL` unless `WATCHLOG_ALLOW_REMOTE_VERIFY=1`.

## 13. Data operations

Lists, lobby pools and film detail rows read films from the local `movies`
table. Title search is a live TMDB call that attaches local movie ids to the
results, and a detail request refreshes stale watch availability on demand. A
TMDB outage therefore degrades search and fresh availability, but does not
empty the catalogue, lists or lobby pools. The cost is an explicit import step
after a fresh deploy.

```bash
just ingest --dry-run                 # parse the TMDB CSV without writing
just ingest --min-votes 50 --limit 50000
just sync-catalog --dry-run           # show the release-date gap and counts
just sync-catalog                     # fill the gap, month by month, resumable
just watch-providers --scope popular --limit 500
just seed                             # development only
```

- `ingest_tmdb.py` reads the bundled-format TMDB CSV. The 582 MB file is not in
  the Docker build context, so upload it and mount it when importing on a server.
- `sync_catalog.py` fills the gap between the newest release date in the
  catalogue and today: discovery is paginated and split when a month exceeds
  TMDB's per-query result cap, and only `Released` titles with an overview are
  imported. `--min-votes` keeps zero-vote noise out (0 by default, matching the
  daily job's `WATCHLOG_TMDB_SYNC_MIN_VOTE_COUNT`), and `--max-requests`
  spreads a large backfill over several runs; the daily beat job keeps the
  catalogue current afterwards. The CSV import is movies-only, so run the
  backfill once after a fresh import.
- `copy_movies.py` copies the catalogue from a legacy database; it is kept for
  migrations, not for normal deploys.
- `embed_movies.py` fills `movies.embeddings`. Retrieval is not part of this
  release, so importing without embeddings is supported. The embedding client
  defaults to `OLLAMA_URL` (`http://127.0.0.1:11434`) and can be overridden in
  the environment for a different Ollama endpoint.
- `backfill_watch_providers.py` warms availability snapshots; the daily task
  keeps them fresh afterwards.
- `seed_dev_data.py` creates demo users, films and a club. Never run it in production.

Backups, restore and provider backfill procedures live in
`docs/production-runbook.md`.

## 14. Scaling and failure behaviour

The API is stateless: sessions, CSRF state and rate-limit counters live in Redis;
lobbies and account data live in Postgres. Extra Uvicorn workers
(`WEB_CONCURRENCY`) or extra API containers are safe behind the proxy. WebSocket
clients do not need sticky sessions because every process subscribes to the
Redis lobby channel.

- **Lobby contention** is per room. Writes take a row lock, so fights are limited
  to players acting on the same room at the same time, which is the scale the
  product targets.
- **Redis loss** invalidates sessions and the rate-limit counters; clients
  re-authenticate. Postgres remains the source of truth. The hub reconnects its
  subscriptions on demand.
- **Celery loss** delays email and provider refresh. Email waits in
  `email_outbox`; stale watch rows still render with `stale: true`.
- **TMDB or Resend outage** degrades search, watch data or email, but not
  sign-in, groups or a running lobby.
- **Proxy misconfiguration** is the main deployment risk: without WebSocket
  upgrades the app falls back to REST; without `X-Forwarded-For` all users share
  the proxy’s rate-limit identity.

## 15. Decisions and trade-offs

| Decision | Why | Cost |
| --- | --- | --- |
| Server-side sessions in Redis | Instant revocation, rotation and per-device control without JWT blocklists | Redis is required for login; a flush signs everyone out |
| Guests as first-class identities | A room can start with only a display name; no throwaway accounts | Two identity paths, claim logic and expiry cleanup |
| Pure immutable lobby engine | The rules are deterministic and testable without a database | Explicit mapping between `Game` and ORM rows |
| Lobby snapshot plus normalised votes/picks | Fast state reload, simple versioning and an audit trail | Pool/finalists are JSONB, so membership is enforced in code |
| Full state over WebSocket | Reconnect-safe and avoids client-side patch bugs | More bytes per update than deltas |
| Redis pub/sub hub | Multiple API processes can serve the same room | No durable event log; clients refetch full state on reconnect |
| Transactional email outbox + Celery | Mail cannot be lost when a transaction commits | Delivery is eventual; worker and beat must be healthy |
| Opaque hashed tokens for email and invites | Revocable, single-use, no JWT secret sprawl | A database lookup per use and periodic cleanup |
| Soft email verification | People can play immediately; only group actions are gated | Unverified accounts remain usable and can host open rooms |
| Fixed-window Redis rate limits | One atomic Lua script, cheap and easy to reason about | Bursts at window boundaries; not a token bucket |
| One image for API, worker, beat and migrate | One build, one set of dependencies, one deploy artefact | Worker images carry web dependencies and vice versa |
| Async SQLAlchemy in the API, sync in Celery | Each runtime gets the natural driver model | Two engines, session factories and TMDB clients |
| Watch availability snapshots in Postgres | Fast lists and finalists, resilient to TMDB latency | Staleness and refresh jobs; availability can lag TMDB |
| Region on the user, `PL` by default | Simple product model and one cached region per user | No per-request region switch or travel mode |
| Alembic migration as a deploy step | Startup is predictable; no racing migrations between replicas | A deploy must run migrations before the new code |
| FastAPI serves the built SPA | Same origin for cookies, CSRF and WebSockets | Frontend build is coupled to the backend image |
| Real Postgres and Redis in tests | Catches constraint, transaction and serialization bugs | Slower suite; services must be running |
| Legacy UUID join kept behind a flag | Existing tests and old links remain diagnosable | A disabled attack surface that must stay disabled |
| Rightmost `X-Forwarded-For` hop | A client cannot pre-seed the address the proxy saw | Assumes one trusted proxy and a loopback-only API |

## 16. Known limitations

- Notifications, scheduling, RAG and an admin UI are out of scope for this
  release.
- Account deletion is support-assisted; self-serve export is available.
- Any group member can revoke the group’s invite link. Admin-only revocation is
  an open product decision.
- The frontend has Playwright end-to-end flows and a Vitest unit/component
  layer; page layouts and gestures are still covered mainly by the end-to-end
  scripts.
- TMDB metadata is `en-US`, the catalogue is English, and the default watch
  region is `PL`.
- Rate limiting is fixed-window; there is no token bucket or global concurrency
  limit.
- The deployment is a single VPS with one Postgres and one Redis. There is no
  high-availability setup.
- WebSocket delivery is best-effort; the REST state endpoint is the recovery
  path, not an event replay log.

## 17. Extending the backend

For a new endpoint: add or extend a Pydantic schema, put the transaction in a
service, add a thin router, regenerate `docs/openapi.json` with `just openapi`,
then regenerate the frontend types. For a schema change: edit the model, run
`just revision "<message>"`, review the migration, apply it, and run
`alembic check`. For a new background job: add the task module to
`TASK_MODULES`, register a schedule in `app/celery_app.py`, and test it with
`.apply()`.
