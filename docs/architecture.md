# watchlog backend architecture

How the FastAPI backend is put together, where state lives, and which invariants
the code relies on. This describes the current code, not an aspirational design.
The diagrams are the visual source of truth; their source paths in
[`docs/diagrams/README.md`](diagrams/README.md) win when a picture and the code
disagree.

## 1. Runtime shape

[Runtime topology](diagrams/architecture-runtime-dark.html)

One image runs every backend role: `scripts/api_entrypoint.py` starts Uvicorn,
the Celery command starts workers, a second process runs beat, and a one-shot
Compose service applies migrations before the API and workers start.

- The API publishes only on `127.0.0.1:8000` in production; the host proxy is
  the public entry point.
- Redis DB 0 holds sessions, CSRF state and rate-limit counters; DB 1 is the
  Celery broker.
- Postgres is the source of truth for accounts, groups, lobbies, the catalogue
  and email state.

## 2. Code map

| Path | Responsibility |
| --- | --- |
| `app/main.py` | Composition root: settings, lifespan, middleware, routers, SPA serving |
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

[Request path](diagrams/dataflow-request-dark.html)

Starlette runs the last-added middleware first, so a request passes through:

1. `RequestContextMiddleware` — request ID, structured access logging, timing.
2. `SecurityHeadersMiddleware` — CSP, frame and referrer policy, permissions,
   HSTS in production.
3. `TrustedHostMiddleware` — `WATCHLOG_ALLOWED_HOSTS`; skipped in tests.
4. `RequestBodyLimitMiddleware` — `413 request_too_large` for oversized bodies.
5. `SessionMiddleware` — loads the Redis session, refreshes its TTL, exposes
   `SessionData` on `request.state`.
6. `CSRFMiddleware` — for unsafe methods, checks the header against the CSRF
   cookie and the session, then accepts a trusted `Origin` or `Referer`. A
   request with neither header is allowed only when the double-submit token
   already matches.

A request-scoped `AsyncSession` comes from `app/core/db.py`
(`expire_on_commit=False`, `autoflush=False`). Mutating services own their
transaction; multi-step flows use `app/core/uow.py` so one failure rolls back
every step (registration and guest login). Most reads do not write; exceptions
are the movie-detail availability refresh, the guest-session touch, the
`GET /api/auth/csrf` session bootstrap and the `GET /api/auth/session`
invalid-session cleanup. Lobby mutations receive a session whose `db.info`
carries the publisher, so state changes can broadcast after commit.

All errors use `{"error": {"code": "invalid_request", "message": "..."}}`.
`AppError`, lobby errors, validation errors, HTTP errors and unexpected
exceptions are mapped in `app/core/errors.py`; unexpected exceptions return a
generic 500. Rate-limit responses add `Retry-After`.

## 4. Identity, sessions and authorisation

[Identity and sessions](diagrams/identity-sessions-dark.html)

| Kind | Identity | Default TTL |
| --- | --- | --- |
| `member` | `user_id` | 14 days |
| `guest` | `guest_id` | 24 hours |
| `anonymous` | none; bootstraps CSRF | 1 hour |

Session IDs are random and server-side in Redis, sent in an HttpOnly,
`SameSite=Lax` cookie. Production adds `Secure` and the `__Host-` prefix and uses
`__Host-wl_session`; the CSRF cookie stays readable by the SPA. Login,
registration and guest creation rotate the session; logout deletes the current
one; password reset/change revoke all. If revocation is unreachable, the password
change is kept, cookies are cleared, and the response is 503
`session_revocation_failed`.

`Viewer` (`app/services/identity.py`) is exactly one of a member or a guest.
Anonymous callers can read a join preview but cannot join, vote or hold a seat.
`CurrentUser` needs a member; `LobbyViewer` accepts either; `VerifiedUser` adds
the soft email gate for group creation, invites and joining.

`app/services/viewer_session.py` resolves principals: active, claimed and expiry
checks; guest touch; and `refresh_session`, which slides the Redis TTL and
`last_seen` for HTTP and WebSocket auth. An inactive member session revokes the
Redis row and clears both auth cookies on that response.

A guest is a row in `guests` with an expiry. Active play extends it; an expired
guest cannot be claimed. Registration or login claims automatically:

- guest seats become member seats; ready flags, votes and the pick merge into an
  existing seat, with duplicates dropped;
- a guest host becomes the surviving host;
- the row is marked claimed with a non-null expiry and never reused; a failed
  claim aborts auth before the member session rotates, so the seat can be retried.

## 5. Data model

[Data model](diagrams/data-model-dark.html)

- **Identity and groups** — `users`, `guests`, `groups`, `group_memberships`,
  `group_movies`, `reviews`.
- **Catalogue** — `movies` (local TMDB metadata, genres, credits, optional
  embeddings).
- **Lobby** — `lobbies`, `lobby_participants`, `lobby_votes`, `lobby_picks`.
- **Mail and availability** — `group_invites`, `email_tokens`, `email_outbox`,
  `movie_watch_regions`, `movie_watch_providers`.

Constraints carry the invariants: one active lobby per group, one seat per
member per lobby, unique invite token hashes, two-letter uppercase region codes,
valid lobby statuses and offer types. `movies.embeddings` exists because the
schema supports it, but retrieval/RAG is not shipped on this branch. Alembic is
the only schema authority; `alembic check` fails CI on drift.

## 6. Lobby state machine

[Lobby state machine](diagrams/lobby-state-dark.html)

The domain model is a frozen `Game` dataclass with immutable transitions in
`app/domain/lobby/engine.py`. Services load a `Lobby`, build a `Game`, apply one
transition and persist it. The UI never computes a vote, reveal or winner.

- A room is `group` (members only) or `open` (guests allowed). Group rooms seat
  every active member; members may rejoin while `ready`, then seats lock.
- The pool is 25 random non-adult movies, excluding the group’s watchlist. Ready
  players are the players; unready non-host members are removed on start. The
  host always keeps a seat and cannot leave.
- Votes stay hidden until everyone has voted. A unanimously `interested` movie
  becomes a finalist, up to 10.
- `next-round` moves on after a reveal; `advance` skips an unrevealed movie. Ten
  finalists or an exhausted pool enters the final round; no finalists finishes
  without a winner.
- Final picks stay hidden until everyone has picked. `finalize` awards the
  most-picked finalist; ties go to the lower movie id. An early finalize with no
  picks also finishes without a winner. Group winners join the group watchlist.

| Action | Who | When |
| --- | --- | --- |
| `start`, `advance`, `end`, `restart` | Host | Per the state machine |
| `next-round` | Any player | After the current reveal |
| `finalize` | Host, then any player | Host until every pick is in |

`restart` creates a new lobby and emits a restart event; the old room stays
finished. Every state change increments `version`; REST state exposes
`ETag: "v<version>"` and honours `If-None-Match`.

Group watch status is derived: a movie becomes `watched` once more than half of
the current active members have scored it. Inactive accounts keep their
membership but do not count toward the threshold, seating or reads. Membership
changes can promote or demote; scoring only promotes. Home-log timestamps use
active members’ reviews.

Lobby writes take a row lock and serialize per room; guest writers lock
Guest → Group → Lobby (`lock_active_guest`). HTTP and WebSocket writes enter
through `lobby_intents.py`: one intent binds the publisher, defers commits, runs
one transition, commits, projects state and flushes events. `LobbyRestarted` is
queued in the restart commit, so a successor cannot commit without its event.
Rollback discards events; publishing without a publisher is an error; a deferred
session turns `PUBLISH` into `QUEUE`. Clients receive full state, not patches.

## 7. Realtime

[Lobby fan-out](diagrams/dataflow-lobby-dark.html)

`/ws/lobby/<uuid>/` authenticates from the session cookie, checks the `Origin`
header against trusted origins, and closes with:

| Code | Meaning |
| --- | --- |
| `4401` | No valid session |
| `4403` | Not a member / untrusted origin |
| `4404` | Lobby not found |
| `4000` | The viewer left |
| `4001` | A restart moved the room |
| `1011` | Transient session revalidation failure; the client reconnects |

On connect and after every change the server sends `lobby.state` with full
personalised state. A changed action may be answered by the broadcast; an
unchanged action is acknowledged with current state. The descriptor decides
whether the socket sends `lobby.left` and closes `4000`, or sends
`lobby.restarted` and closes `4001`.

Every broadcast revalidates the viewer; passive broadcasts do not extend the
session TTL or touch guest expiry. The hub uses one Redis channel per lobby
(`watchlog:lobby:<uuid>`); cleanup publishes through the same `channel_for` and
`serialize_event` codec via `publish_events_sync`. The SPA reconnects with
backoff, ignores stale versions and falls back to `GET /api/lobby/<uuid>/`.

## 8. Email and account flows

[Email outbox](diagrams/email-outbox-dark.html)

1. A service hashes the token, stores it in `email_tokens` and writes an
   `email_outbox` row in the same transaction.
2. `app/services/email_outbox.py` owns claim, leases, attempt ceiling, retry
   clock, terminal state and cleanup. Beat dispatches every 5 seconds; a claimed
   row gets a 60-second `queued` lease, and the next dispatch recovers an expired
   lease.
3. A worker sends through Resend (or logs in development) and records
   `sent`/`failed` with backoff: up to 8 attempts, capped at one hour.

Both claims enforce the attempt ceiling; a recovered crash cannot become attempt
9 and is marked `failed` with `Retry limit reached`. Completion is fenced on the
row’s status and attempt, so a slow attempt cannot overwrite a newer outcome.
Pending rows whose retry is not due are skipped, so duplicate broker messages
cannot bypass backoff.

Tokens are single-use, SHA-256 hashed, and replacing one invalidates the previous
token for that purpose. TTLs: verification 24 h, password reset 1 h, email change
24 h. Changing email writes the new address only after it confirms. Export is
self-serve JSON; deletion is support-assisted for the first release.

## 9. TMDB and watch availability

[Catalogue and availability](diagrams/dataflow-catalog-dark.html)

The API uses an async TMDB client; Celery uses a sync client. Watch availability
is a Postgres snapshot, never a live request from a list render:

- `movie_watch_regions` stores the JustWatch link, fetch time, last error and
  offer count; `movie_watch_providers` stores normalised
  `flatrate`/`free`/`ads`/`rent`/`buy` offers with provider metadata.
- Freshness is 24 hours (`WATCHLOG_WATCH_PROVIDER_TTL_SECONDS`). Stale rows
  render with `stale: true` and refresh in the background or on the next detail
  request.
- A failed fetch records `last_error` and `last_attempt_at` unless a newer
  snapshot landed in flight. Retry is gated for 15 minutes unless forced. A
  failed row with no snapshot shows temporarily unavailable in detail; the
  compact lobby view omits the badge.
- Snapshot writes lock the region row before replacing providers. The detail
  sheet refreshes on demand; lobby finalists use cached rows.
- Beat refreshes group-watchlist movies daily, prefetches active finalists every
  two minutes, and filters stale or missing default-region rows before applying
  the refresh limit. `just watch-providers` backfills on demand.

TMDB metadata and JustWatch offers require visible attribution; removing it can
revoke API access. Availability is regional (`PL` by default). TMDB limits
requests to roughly 40 per second per IP; sync clients pace to
`WATCHLOG_TMDB_RATE_LIMIT_PER_SECOND` (10 by default), honour `Retry-After` on
409/429 and back off on server errors. The backfill has a per-run request budget.

## 10. Background jobs

| Task | Schedule | Purpose |
| --- | --- | --- |
| `email.dispatch_outbox` | 5 s | Enqueue pending email rows |
| `email.cleanup_tokens` | hourly at :15 | Prune tokens 7 days after expiry or use |
| `email.cleanup_outbox` | daily 03:30 | Prune old sent/failed rows |
| `guests.cleanup_expired` | 5 min | Delete expired guests, transfer host or delete hostless rooms |
| `guests.cleanup_lobbies` | 15 min | Delete open rooms idle for 24 h |
| `watch.refresh_stale` | daily 04:00 | Refresh stale group-watchlist availability |
| `watch.prefetch_active_finalists` | 2 min | Warm availability for live final rounds |
| `catalog.sync_recent_movies` | daily 05:15 | Discover, insert and refresh movies |
| `catalog.sync_recent_series` | daily 05:25 | Discover, insert and refresh series |

Workers initialise their own settings, logging, Sentry and sync engine per
process. Results are ignored; state lives in Postgres. Import and backfill
commands live in the [runbook](production-runbook.md#catalogue-and-watch-data).

## 11. Configuration and security

`Settings` uses the `WATCHLOG_` prefix and standard `POSTGRES_*` aliases.
Production validation requires a secret of at least 32 non-default characters,
a database URL or `POSTGRES_PASSWORD`, an HTTPS `WATCHLOG_PUBLIC_URL`,
non-default hosts/origins containing that origin, and docs disabled. Mail must
be Resend with `MAIL_FROM` and an API key. An empty
`WATCHLOG_TRUSTED_PROXY_IPS` warns and ignores `X-Forwarded-For`.

| Setting | Default | Effect |
| --- | --- | --- |
| `WATCHLOG_RATE_LIMIT_ENABLED` | `true` | Redis fixed-window limits per route |
| `WATCHLOG_REQUIRE_VERIFIED_EMAIL` | `true` | Soft gate on group creation, invites and joining |
| `WATCHLOG_LEGACY_GROUP_JOIN_ENABLED` | `false` | Keeps the old UUID join endpoint off |
| `WATCHLOG_DOCS_ENABLED` | `false` | Serves `/api/docs` and `/api/openapi.json` |

Security controls: Argon2 passwords, constant-time CSRF comparison, session
rotation, hashed invite and email tokens, hashed rate-limit identities,
CSP/Permissions-Policy/HSTS, trusted hosts and an error envelope that never leaks
exception text. Invite links last seven days; creating one revokes the group’s
previous live link.

## 12. Failure and scale

The API is stateless; extra `WEB_CONCURRENCY` workers or containers are safe
behind the proxy. WebSockets need no sticky sessions because every process
subscribes to the Redis channel.

- **Lobby contention** is per room; writes take a row lock.
- **Redis loss** invalidates sessions and counters; clients re-authenticate.
  Postgres remains the source of truth and the hub reconnects subscriptions.
- **Celery loss** delays email and refresh; mail waits in `email_outbox`.
- **TMDB or Resend outage** degrades search, watch data or email, not sign-in,
  groups or a running lobby.
- **Proxy misconfiguration** is the main risk: without WebSocket upgrades the
  app falls back to REST; without `X-Forwarded-For` everyone shares the proxy’s
  rate-limit identity.

Known limitations: notifications, user-facing scheduling and an admin UI are out
of scope; account deletion is support-assisted; rate limiting is fixed-window;
the deployment is one VPS, one Postgres and one Redis; WebSocket delivery is
best-effort and REST state is the recovery path.

## 13. Extending the backend

For a new endpoint: add a schema, put the transaction in a service, add a thin
router, regenerate `docs/openapi.json` with `just openapi`, then regenerate the
frontend types. For a schema change: edit the model, run
`just revision "<message>"`, review and apply the migration, then run
`alembic check`. For a new job: add the module to `TASK_MODULES`, register a
schedule in `app/celery_app.py`, and test it with `.apply()`. Update the matching
diagram when a flow changes.
