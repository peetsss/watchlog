# Glossary

Terms used in the watchlog backend. Prefer these names in code, commits and
architecture discussions.

- **Catalogue**: the local `movies` table. Lists, lobby pools and film detail
  rows read from here; title search and stale availability refresh still call
  TMDB at request time.
- **Catalogue sync**: the discover, split-window and import process that keeps
  the catalogue current. Implemented by `CatalogSync`; used by the daily Celery
  task and the resumable backfill script.
- **Catalogue client**: the interface a catalogue sync needs from TMDB:
  `discover(...)` and `get_details(...)`. Defined as `CatalogueClient`; adapters
  are `SyncTMDBClient`, the budget adapter in the backfill script and test
  fakes.
- **TMDB payload**: the loosely typed JSON TMDB returns. All coercions live in
  `app/clients/tmdb_payload.py`; do not add another local `_as_*` copy.
- **Watch availability**: cached JustWatch offers per movie and region. Freshness
  is one rule, `is_fresh(fetched_at, ttl_seconds)`; stale rows render with
  `stale: true`. One refresh policy gates on freshness and a 15-minute failure
  backoff, and owns the region-row lock and snapshot upsert. Failed refreshes back off for 15 minutes via `last_error` and
  `last_attempt_at`.
- **Backfill**: an operator-driven run over a date range or movie scope, as
  opposed to the daily incremental job.
- **Final-round prefetch**: warming watch availability for a lobby's finalists.
  REST and WebSocket actions call an injected `PrefetchFinalistsDep` only on a
  transition into the final round or the finished state; production wires the
  Celery enqueue, tests wire a no-op.
- **Lobby store**: the module that loads a `Game` from a lobby's rows, saves a
  transition, bumps the version and publishes the event. Game transitions,
  joins, leaves, guest claim and expiry cleanup save through it.
- **Lobby intent**: `app/services/lobby_intents.py`, the use-case boundary for
  HTTP and WebSocket lobby writes. It defers store commits, executes one
  transition, commits once, projects state after commit and flushes queued
  events. Create, join and action are separate entry points.
- **Lobby projector**: the module that builds `LobbyState`, `LobbySummary` and
  `JoinPreview` from lobby rows. It never writes.
- **Action descriptor**: a `LobbyAction` entry owning an action's aliases,
  payload validator, handler and transport effect. `perform_action` returns an
  `ActionResult` with the lobby, whether the version changed and the effect;
  REST and WebSocket render their own status, body, reply or close from it.
  Prefetch remains a caller-owned effect.
- **Group watch status**: the rule that a film is watched once more than half of
  the current active members have scored it. One module owns the threshold,
  status rule and recompute; inactive accounts do not count or take seats.
- **Viewer resolver**: the module that turns a session into a `Viewer`, owning
  active/claimed/expiry checks, guest touch, the identity key and the viewer's
  watch region. It also owns `refresh_session`, the shared session TTL and
  `last_seen` slide used by HTTP middleware and WebSocket authentication.
- **Unit of work**: `app/core/uow.py`. Multi-step request flows flush inside the
  block and commit once at the end, so a failure rolls back every step and
  discards queued lobby events.
- **Event policy**: `LobbyEventPolicy` in `app/services/lobby_events.py`.
  `PUBLISH` commits and publishes, `QUEUE` leaves the event and the commit for
  the caller, `NONE` writes without an event. A deferred session
  (`defer_commits`) downgrades `PUBLISH` to `QUEUE` so one lobby intent owns the
  commit. Queued events are discarded on an outer rollback; savepoint callers
  discard their own prefix.
- **Event publisher**: `publish` (async, through the bound hub) and
  `publish_events_sync` (worker adapter) in `app/realtime/hub.py`. Both use
  `channel_for` and the one `serialize_event` codec.
- **Email outbox**: `app/services/email_outbox.py`, the delivery lifecycle for
  queued mail: claim, lease, attempt ceiling, retry clock, terminal state and
  cleanup. Account flows queue rows through `queue_email`; the worker tasks are
  thin adapters over the lifecycle.
- **Group read model**: bulk loaders plus one projection builder for group
  details, watchlists and home log entries.
- **Pool selector**: the seam that chooses a lobby pool. `RandomPoolSelector` is
  the production adapter; tests inject a deterministic one.
