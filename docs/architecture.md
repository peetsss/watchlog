# watchlog backend architecture

The current FastAPI backend, where state lives, and the invariants the code
relies on. The diagrams are the visual source of truth; their source paths in
[`docs/diagrams/README.md`](diagrams/README.md) win when a picture and the code
disagree.

## 1. Runtime shape

![Runtime topology](diagrams/architecture-runtime-dark.svg)

- One image runs every role: API, worker, beat and the one-shot migrator.
- The API binds `127.0.0.1:8000`; the host proxy is the public entry point.
- Redis DB 0 holds sessions, CSRF and rate limits; DB 1 is the Celery broker.
- Postgres is the source of truth for accounts, groups, lobbies, catalogue and
  mail state.

## 2. Code map

| Path | Responsibility |
| --- | --- |
| `app/main.py` | Composition root: settings, lifespan, middleware, routers, SPA serving |
| `app/api/routers/` | Thin HTTP/WebSocket endpoints; parsing and response schemas |
| `app/api/deps.py` | Auth, viewer resolution, TMDB client, settings and DB dependencies |
| `app/services/` | Accounts, groups, lobbies, invites, email and watch logic |
| `app/services/retrieval/` | Catalogue retrieval: filters, FTS/trigram, vector and hybrid ranking |
| `app/domain/lobby/` | Pure immutable `Game` state machine, stdlib only |
| `app/models/` | SQLAlchemy 2 models and constraints |
| `app/schemas/` | Pydantic contracts; the OpenAPI source |
| `app/realtime/` | WebSocket endpoint and Redis pub/sub hub |
| `app/tasks/` | Celery jobs for mail, cleanup, watch refresh and catalogue sync |
| `app/clients/` | Resend and TMDB HTTP clients |
| `app/core/` | Config, sessions, CSRF, limits, DB, errors, logging, headers |
| `alembic/` | Migrations; one head, checked in CI |
| `scripts/` | Startup, ingest, embeddings, admin and backups |

Routers depend on services and schemas; services depend on models, the lobby
engine and clients. The lobby engine depends only on the standard library.

## 3. Request lifecycle

![Request path](diagrams/dataflow-request-dark.svg)

Starlette runs the last-added middleware first:

1. `RequestContext` — request ID, access log, timing.
2. `GZip` — compresses text responses above 1024 bytes.
3. `SecurityHeaders` — CSP, frame/referrer policy, permissions, HSTS.
4. `TrustedHost` — `WATCHLOG_ALLOWED_HOSTS`; skipped in tests.
5. `RequestBodyLimit` — `413 request_too_large`.
6. `Session` — loads Redis session, refreshes TTL, sets `request.state`.
7. `CSRF` — header vs cookie and session; trusted `Origin`/`Referer`. Missing
   headers are allowed only when the double-submit token matches.

- A request-scoped `AsyncSession` uses `expire_on_commit=False`,
  `autoflush=False`. Lobby writes and guest claims use
  `LobbyUnit.commit_and_publish()`; group, invite and account routes use
  `SessionUnit.commit()`. Their services flush and leave the commit boundary to
  the route. Recording an effect marks the session, and `SessionUnit.commit()`
  raises rather than commit it unpublished. Batch jobs (catalogue import,
  embedding backfill) own their commit cadence through `BatchWriter`.
- Most reads do not write. Exceptions: movie-detail availability refresh, guest
  touch, `/api/auth/csrf` bootstrap and `/api/auth/session` cleanup.
- Errors use `{"error": {"code": "...", "message": "..."}}`. Unexpected errors
  return a generic 500; rate limits add `Retry-After`.

## 4. Identity, sessions and authorisation

![Identity and sessions](diagrams/identity-sessions-dark.svg)

| Kind | Identity | TTL |
| --- | --- | --- |
| `member` | `user_id` | 14 days |
| `guest` | `guest_id` | 24 hours |
| `anonymous` | none; CSRF bootstrap | 1 hour |

- Sessions are random and server-side in Redis, in an HttpOnly `SameSite=Lax`
  cookie. Production adds `Secure` and `__Host-wl_session`; the CSRF cookie stays
  readable. The browser cookie is reissued only after the periodic `last_seen`
  refresh and only on HTML/JSON responses; static assets and 304s are skipped.
  A cookie whose server-side session is gone is cleared, unless that same
  response establishes a new session. An in-flight request from another tab
  that still carries a superseded cookie can clear a newer cookie by name, so
  the SPA re-bootstraps on its next session call.
- Login, registration and guest creation rotate the session. Logout deletes the
  current one. Member sessions carry `users.session_epoch` captured at
  authentication; password reset/change and admin disable bump it, so stale
  sessions are rejected on their next request even if Redis cleanup fails.
  Redis revocation remains the fast cleanup path; if it is unreachable the
  password change stays and the response is 503 `session_revocation_failed`.
- `SessionGateway` owns load and refresh for both the HTTP middleware and the
  WebSocket handshake. A store failure means no session over HTTP and an
  internal-error close on the socket.
- Session, login, registration and `/api/me` return the same `SessionEnvelope`.
- `Viewer` is exactly one member or guest. Anonymous can read a join preview but
  cannot join, vote or hold a seat. `CurrentUser` needs a member;
  `LobbyViewer` accepts either; `VerifiedUser` adds the email gate.
- `viewer_session.py` owns active/claimed/expiry checks, the guest touch and the
  shared TTL/`last_seen` slide. An inactive member session is revoked and both
  auth cookies are cleared.

A guest is a `guests` row with an expiry. Active play extends it; expired guests
cannot be claimed. Registration or login claims automatically:

- seats become member seats; ready flags, votes and pick sets merge, with
  duplicates dropped; ready open rooms rebuild their pool from the updated
  seated signed-in members. Claiming locks the claiming user, pre-locks the
  movies in the guest seen log, then locks the guest, re-checks the seen log
  and retries in a savepoint if a concurrent vote added a movie, then locks
  all of its lobbies in sorted UUID order, before merging seats and the guest
  seen log;
- guest seen log rows merge into the member's personal entries in the same
  transaction: an absent entry or `want_to_watch` becomes `seen`, existing
  `seen`/`watched` entries and scores stay untouched, and the guest rows are
  deleted;
- a guest host becomes the surviving host;
- the row is marked claimed with a non-null expiry and never reused. A failed
  claim rolls back seats, votes and seen merges and aborts auth before rotation,
  so the seat can be retried.

## 5. Data model

![Data model](diagrams/data-model-dark.svg)

The data-model diagram predates `movie_embeddings`; the table list below is the
authority for the retrieval tables.

- **Identity/groups** — `users`, `guests`, `groups`, `group_memberships`,
  `group_movies`, `group_comments`.
- **Personal list** — `personal_entries` holds one canonical entry per member
  and movie with state `want_to_watch`, `seen` or `watched`; only `watched`
  carries a 1–10 score. `group_comments` preserves a group film's comment,
  spoiler flag and timestamps per member without owning a score.
  `guest_seen_entries` records guest Seen it votes (one per guest and movie, no
  score or status; cascades with the guest, expires with it and merges into
  personal entries on claim). Active members' scored personal entries drive
  club scores, score counts, watchlist averages, home club scores and
  group-watched status.
- **Catalogue** — `movies` with TMDB metadata, credits and trigger-maintained
  retrieval fields; `movie_embeddings` keyed by movie/model/digest.
- **Search** — `search_events` for query, click and add analytics (group and
  personal-list adds).
- **Lobby** — `lobbies` (including `pool_strategy`, `use_group_taste`,
  `use_member_taste`, `finalists` and the JSONB `winner_movie_ids` list; winners
  may be empty), `lobby_participants`, `lobby_ideas`, `lobby_votes`,
  `lobby_picks`. `lobby_ideas` holds a participant's pre-start genre, decade or
  title suggestion; it cascades with the participant and lobby. `lobby_picks`
  stores multiple finalist picks per participant, one row per lobby +
  participant + movie id, so a player can hold several finalist choices. There
  is no legacy single-winner column.
- **Mail/watch** — `group_invites`, `email_tokens`, `email_outbox`,
  `movie_watch_regions`, `movie_watch_providers`.

Constraints enforce one active lobby per group, one seat per member, unique
invite hashes, uppercase region codes, valid statuses and offer types, and that
open lobbies never enable group taste. Migration `000s` backfills canonical
personal entries from legacy reviews (latest score per member and movie), copies
comments/spoilers/timestamps into `group_comments`, and recomputes stored
`group_movies.status` from active members' canonical personal scores before
dropping `reviews`. Its downgrade restores reviews only from preserved
`group_comments` rows joined to the member's current canonical `watched` scored
personal entry for that film (including members who later left the group); it
cannot restore a review whose personal entry was later unscored or deleted and
does not synthesize reviews for post-upgrade scores without a preserved group
comment. Migration `000u` defaults existing group lobbies to group and member
taste on, open lobbies to member taste only, and enforces the open-room check
constraint.
![Lexical retrieval dataflow](diagrams/dataflow-retrieval-dark.svg)

`movies.search_vector`, `genres_arr` and `release_year` are maintained by
`movies_retrieval_fields_trigger`. `movie_embeddings` stores one vector per
movie/model/digest. `app/services/retrieval/` matches FTS/trigram or cosine over
`movie_embeddings` (HNSW), ranks and fuses the rankings with RRF:

```text
lexical: query -> filters -> FTS/trigram -> score -> limit
dense:   query -> query vector -> movie_embeddings (HNSW) -> cosine -> limit
hybrid:  lexical + dense -> RRF -> limit
```

The search endpoint uses local lexical retrieval by default. Hybrid is used
only when `WATCHLOG_EMBEDDING_QUERY_ENABLED` is on and a query vector is
available; otherwise it stays lexical. It falls back to TMDB when fewer than
three local hits qualify and records search events for queries, clicks and
adds. Run `just backfill-retrieval` and `just embed` after the migration.
Alembic is the only schema authority; `alembic check` fails CI on drift.

## 6. Lobby state machine

![Lobby state machine](diagrams/lobby-state-dark.svg)

The engine is a frozen `Game` with immutable transitions. Services load a
`Lobby`, build a `Game`, apply one transition and persist. The UI never computes
votes, reveals or winners.

- `group` rooms are members-only; `open` rooms allow guests. Group rooms seat
  every active member; members may rejoin while `ready`, then seats lock.
- The normal deck is 25 non-adult movies. Group rooms compute their pool at
  creation and restart from active members, excluding group films with status
  `watched` and any group film scored by an active member (any 1–10 score,
  regardless of group-watched threshold); unscored `up_next` watchlist films
  stay eligible, and personal entries on movies outside the group never exclude
  candidates. Open rooms compute and rebuild their pool from
  seated signed-in participants with active accounts (guests and members without
  usable vectors contribute nothing), always excluding every movie that any
  seated signed-in member has in personal status `seen` or `watched` —
  `want_to_watch` stays eligible and guest preferences or `guest_seen_entries`
  never exclude. Exclusions apply to both the taste-ranked and popular halves
  and to idea matches and fill/top-up in both room types. Group and open rooms
  compute on-demand taste vectors with no persisted vector table or cache:
  **group taste** averages embeddings of distinct group films scored 7 or more
  by active members plus past finished group-night winners (winners stay in
  regardless of score); each active member's **personal taste vector** averages
  their personal scores of 7 or more, and the **member average** averages those
  member vectors equally, skipping members without a usable vector. All
  embeddings must match the configured model, digest and dimensions; missing
  embeddings are skipped. With both `use_group_taste` and `use_member_taste`
  on, group rooms blend two-thirds group taste with one-third member average;
  if only one enabled vector is usable they use that vector alone, and
  otherwise fall back to the diverse popular deck. Open rooms keep
  `use_group_taste` false (DB check and request validation) while
  `use_member_taste` (the Players' taste switch) defaults on: when on, the deck
  uses the equal-weight member average of seated signed-in members alone; when
  off or with no usable vector it falls back to the diverse popular deck. The
  taste half `(size + 1) // 2` interleaves with the diverse popular half; the
  resolved strategy is stored on `lobbies.pool_strategy` (`taste` when a taste
  half is applied, otherwise `popular`; `random` remains only on legacy rows).
  Group defaults are both switches on.
- Building and rebuilding keep the deck stable during play. Group rooms build
  at creation/restart and rebuild when the host changes switches while `ready`.
  Open rooms rebuild while `ready` whenever seated participants change (join,
  non-host leave, guest-claim conversion or seat merge) or the host changes
  Players' taste; restart carries the previous switch and seats and computes a
  fresh pool. Synchronous eviction paths — account deletion, admin disable and
  expired-guest cleanup — also rebuild a ready open room after seat removal
  with the same selection rules (remaining seated active members, Players'
  taste switch, always-on seen/watched exclusions, on-demand taste vectors)
  using an explicit `PoolConfig` (embedding model/digest and pool options)
  resolved from settings at the HTTP and worker entry points. Every synchronous
  and asynchronous pool/rebuild service seam requires that `PoolConfig`; none
  resolves settings itself or falls back to an empty configuration. Deleted
  lobbies are unchanged,
  guests contribute nothing, and account deletion removes seats before its
  personal-entry deletion so the rebuild sees the post-removal seat set.
  Personal-list edits made outside the room do not trigger a live rebuild;
  they are picked up by the next rebuild or start. At start, an open room
  recomputes its pool once from the final remaining players (after unready
  non-hosts are removed) with the current switch and exclusions, then freezes;
  a group room keeps its creation-time pool without ideas. With ideas, matching
  titles and filters lead the deck and their fill/top-up uses the room's current
  switches, exclusions and fallback rules for both room types. No pool ever
  shifts during `playing` or `final_round`.
- With `WATCHLOG_DECK_TIER_ENABLED` on, every deck fill (popular, taste,
  genre/decade matches) is restricted to the deck-eligible tier — movies with a
  `Released` status, at least 500 TMDB votes, a score of at least 6.0 and a
  poster — and the popular half and match ordering use the evergreen Bayesian
  score `(v·R + 1000·C)/(v+1000)` (`v` votes, `R` TMDB score, `C` the tier mean
  recomputed per selection) with fresh popularity, votes and id as tiebreaks
  over a 25× candidate window. When fewer tier films exist than the deck needs,
  the remainder tops up from other released, poster-bearing, non-adult movies
  (votes/score gates relaxed) by the previous popularity order. Explicit title
  ideas bypass the tier gates but stay movie-only. The flag off restores the
  previous popularity ranking.
- The waiting room accepts up to three lobby ideas per participant while the
  room is `ready`. `PUT /api/lobby/{uuid}/ideas/` replaces the viewer's set,
  bumps `version`, and broadcasts a `lobby.changed` event with reason `ideas`.
  The cloud aggregates by normalised value and counts distinct people; it never
  carries identities. Ideas cascade away when the participant leaves and reset
  with the next night.
- On start, exact titles resolve through local retrieval and lead the deck.
  Idea matches fill up to 20 of the 25 deck slots, leaving at least the last
  five for the normal mix (a deck of five or fewer uses only normal fill);
  short decks top up from the normal pool using the room's current switches,
  exclusions and fallback (group/member blend and group lobby exclusions
  — watched or member-scored group films — for group rooms; Players' taste and
  seated seen/watched exclusions for open rooms). With no ideas, open rooms set
  a freshly computed pool and strategy
  from the final remaining players, while group rooms keep their creation-time
  pool. Titles resolve first and consume the
  20-film idea block; extra titles are skipped. Genre/decade ideas are weighted
  by distinct people; each matching idea gets a guaranteed seat (top-weighted
  ideas when there are more ideas than seats), and remaining seats split by
  D'Hondt highest averages, with equal-weight ties ordered by a stable
  lobby-id shuffle. Films matching two or more filter ideas lead the match
  block, ordered by matched-idea count, summed weight and the existing internal
  rank, and count toward every matched idea's seats. Remaining seats recompute
  weighted quotas among ideas with unused matches, including unused cross-genre
  films. Single-idea matches interleave across ideas in weight order, each in
  internal rank order; all matches precede the normal fill.
- `LobbyState` exposes `use_group_taste`, `use_member_taste` and capability
  `can_change_taste` (host while `ready`). The host-only `taste` action
  (`POST /api/lobby/{uuid}/taste/` or the WebSocket action) accepts one or both
  boolean flags, rejects non-booleans, unknown keys and open rooms enabling
  group taste with 400, rejects non-hosts with 403 `not_host` and non-ready
  rooms with 409 `invalid_state`, persists the switches, rebuilds the pool from
  current seated participants and switches (group blend for group rooms, open
  Players' taste and exclusions for open rooms, including guest hosts), bumps
  `version`, and broadcasts full lobby state with reason `taste`. Switches,
  seats and deck freeze when the night starts.
- Ready players are the players; unready non-host members are removed on start.
  The host always keeps a seat and cannot leave.
- Votes hide until everyone has voted. A unanimous `interested` movie becomes a
  finalist, up to 10.
- A signed-in member's accepted `watched` (“Seen it”) vote ensures a personal
  `seen` entry in the same lobby transaction: an absent entry is created,
  `want_to_watch` promotes to `seen`, and existing `seen`/`watched` entries and
  scores are untouched. A guest's accepted `watched` vote writes a
  `guest_seen_entries` row in the same transaction. Rejected or invalid votes
  write nothing, changing a vote away from Seen it keeps the entry, and the
  vote response and `LobbyState` shape stay unchanged. The SPA shows a signed-in
  member a skippable inline 1–10 score strip on the current movie after the
  accepted vote; it opens only once the member's personal list has loaded and
  prefills an existing `watched` score so saving an unchanged slider cannot
  overwrite it. Submitting writes `watched` plus score, skipping leaves the
  entry as is, and it closes on skip, submit, reveal or movie change. A vote
  that reveals the round suppresses the score strip because the room is
  auto-advancing.
- `next-round` moves on after a reveal; `advance` skips an unrevealed movie. Ten
  finalists or an exhausted pool enters the final round; no finalists finishes
  with no winners.
- The final round is a multi-select locked ballot: each player selects any
  non-empty subset of finalists (duplicates dropped) and locks the whole set
  once. Once locked, a player's set cannot change; a repeat pick is an accepted
  no-op, and empty sets or non-finalist ids are rejected. Picks stay hidden
  until every current player has locked a non-empty set; a leaving player's
  picks are pruned and the room reconciles, which can reveal picks or finish
  with no winners when no finalists remain.
- The host can `finalize` at any time in the final round. Early finalize uses
  only submitted pick sets; zero submissions finishes with no winners and no
  watchlist change. After picks are revealed any player can finalize. Finalize
  takes the intersection of the submitted pick sets of current players
  (restricted to finalists), so every finalist picked by every submitted player
  becomes a winner in finalist order — zero, one or many. There is no plurality,
  tie flag or lower-id tiebreak.
- Every group winner is added to the group watchlist as `source=movie_night`
  with the host participant's user id as suggester (`null` for a guest host);
  existing rows of any status are skipped, and inserts are idempotent and
  race-safe per movie. Finalize pre-authorizes the participant, host
  precondition and final-round status before taking pre-locks; ready, playing
  and finished rooms and non-participants are rejected before any user or
  movie locks are taken. For an authorized final-round call it then locks
  every user seated in a group room (in sorted id order, so a concurrent host
  transfer cannot introduce an unlocked suggester) and every movie in the
  room's pool and current finalists in sorted id order before the group and
  lobby locks, so a concurrent final-round transition from a playing room
  cannot introduce an unlocked finalist. A newly inserted winner row locks its
  host user before re-locking its movie and group, then recomputes canonical `watched`
  status from active members' personal scores inside the finalize transaction;
  replayed winner events stay idempotent.
  Manually added films keep `source=member`. Open lobbies show winners without
  watchlist changes, and a finish with no winners emits no group event and
  touches no watchlist rows.

| Action | Who | When |
| --- | --- | --- |
| `start`, `advance`, `end`, `restart` | Host | Per state |
| `taste` | Host | While `ready` |
| `next-round` | Any player | After reveal |
| `finalize` | Host, then any player | Host before picks reveal; any player after |

- `end` finishes an active lobby with no winners and clears its pick-reveal
  state; `restart` makes a new lobby and carries the previous room's taste
  switches into it (open rooms keep group taste off) and for open rooms carries
  the current seats and computes a fresh pool from those participants and the
  carried switch; the old room stays finished with its winners intact. Restart
  pre-locks seated open-room guests sorted before locking the old lobby and
  does not re-lock the already-held group or guests; expired or claimed guests
  are dropped. Each
  state change bumps `version`; REST returns `ETag: "v<version>"` and honours
  `If-None-Match`.
- Group `watched` means more than half of active members have a personal score
  for the movie; `seen` and `want_to_watch` entries never count. Inactive
  members keep membership but do not count toward threshold, seating or reads.
  Scoring, score changes or clearing, entry removal, joins/leaves and account
  state changes recompute affected groups in deterministic sorted order and can
  promote or demote. Manual group-film status updates remain available; the next
  threshold recomputation overwrites them.
- Row locks are taken in one order: **User → Movie → Guest → Group → Lobby →
  PersonalEntry → GuestSeenEntry**, and every multi-row set is locked in
  deterministic sorted id/UUID order. Personal-list writes (My list local/TMDB
  set, delete and group score upsert) lock the user, then the movie, discover
  affected active-member groups and lock them sorted, then lock/write the
  personal entry and recompute those already-locked groups. TMDB imports fetch
  movie details before taking the user lock, then lock the user, get-or-create
  the movie row and lock it, so no row lock is held across the network call.
  Group membership insertion locks the joining user before the group; group
  add-film fetches TMDB details before locking the adding user, then locks the
  user, gets-or-creates and locks the movie, then locks the group before
  ensuring `want_to_watch` or recomputing. Lobby votes pre-authorize the
  participant, playing status and hidden round before any pre-lock; the locked
  reload refreshes lobby and participant rows with `populate_existing` so a
  concurrent guest claim cannot leave stale participant state in the response.
  An authorized vote then pre-locks its movie before guests, the group when
  present, and the lobby, and a member Seen it vote also pre-locks the user
  before the movie so the later personal entry write respects the order. Picks
  pre-authorize the participant and final-round status, then pre-lock their
  selected movies (bounded to the finalist count) before the lobby. Accepted
  member Seen it votes ensure a `seen` personal entry after those locks,
  locking/updating only the personal entry (the vote path already holds the
  user, movie and group locks) and not recomputing group watched statuses
  because `seen` entries never count; guest Seen it votes write the guest-seen
  row after the guest lock via `lock_active_guest`, relying on the unique
  constraint plus savepoint recovery for duplicate inserts. Automatic
  no-score paths run only after their earlier locks are held. Guest
  claim locks the user, pre-locks the movies in the guest seen log, then the
  guest, re-checks the seen log under the guest lock and retries in a savepoint
  if a concurrent vote added a movie, then locks all its lobbies sorted before
  merging personal entries and locking/deleting guest seen rows; expired guest
  cleanup locks the guest then its lobbies sorted. Account deletion and
  admin disable/enable lock the user before groups and lobbies; deletion keeps
  last-member protection, locks affected groups sorted, evicts from lobbies
  sorted (rebuilding ready open-room pools from the remaining seats), deletes
  personal entries/comments/memberships/search events, recomputes the locked
  groups and deletes the user; admin disable recomputes groups before evicting
  lobbies; expired-guest cleanup locks the guest then its lobbies sorted.
  `lobby_intents.py` opens one `LobbyUnit`, runs one transition (actions needing
  settings dispatch through registered `LobbyCommand` settings handlers),
  projects state and commits once; the unit writes group winners to the
  watchlist inside that transaction, publishes recorded outcomes after the
  commit, and runs recorded post-commit effects (Group winner, finalist and
  winner prefetch) best-effort after the commit.
- Writers return their events on `SaveOutcome`; `LobbyUnit.record()` owns them,
  so an outer rollback discards them with the transaction. `LobbyRestarted` is
  returned by the restart outcome and recorded the same way. `LobbyUnit`
  requires a publisher at construction, and runs recorded prefetch effects
  best-effort after the commit. Clients get full state, not patches.

## 7. Realtime

![Lobby fan-out](diagrams/dataflow-lobby-dark.svg)

`/ws/lobby/<uuid>/` uses the session cookie and checks `Origin`. Close codes:

| Code | Meaning |
| --- | --- |
| `4401` | No valid session |
| `4403` | Not a member / untrusted origin |
| `4404` | Lobby not found |
| `4000` | Viewer left |
| `4001` | Restart moved the room |
| `1008` | More than 20 consecutive malformed/binary frames |
| `1011` | Transient revalidation failure; reconnect |

- Connect and every change send full `lobby.state`. A changed action may be
  answered by the broadcast; an unchanged one is acknowledged with current state.
- Descriptors send `lobby.left` + `4000`, or `lobby.restarted` + `4001`.
- Broadcasts revalidate the viewer but do not extend TTL or touch guests. The hub
  uses one Redis channel per lobby; cleanup uses the same codec. The SPA
  reconnects with backoff, ignores stale versions and falls back to REST.

## 8. Frontend shell and serving

![Frontend shell architecture](diagrams/architecture-frontend-dark.svg)

`app/main.py` serves the built SPA from `WATCHLOG_FRONTEND_DIR`: known routes
return 200 (`lobby.html` for lobby routes when built) and unknown paths return
the shell with 404. `app/spa_routes.json` is shared by the backend, Vite and
tests for route/status parity. The SPA is client-rendered, so the shell has no
route heading or main content until JS runs, but FastAPI injects route title,
description, robots, canonical and social metadata (including the landing
metadata for `/`) before serving the shell.

- **Routes and metadata.** `app-routes.ts` owns paths, chunks and prefetch
  policy; `route-loaders.ts` owns chunk loaders and lazy components via
  `lazyRoute`. `page-metadata.ts` imports the shared route copy from
  `app/page_metadata.json`, maps every route exhaustively to fallback metadata
  and applies it with `usePageMetadata` (low-level canonical/noindex:
  `useDocumentMetadata`). FastAPI renders the same fallback title,
  description, noindex robots meta and canonical/og:url into the served shell
  before JavaScript runs. Lobby metadata is noindex and `filmParamId` accepts
  only positive safe-integer decimal `?film=` values.
- **Boot and media.** `boot-preload.js` runs before React, reads the shared
  lobby-route, TMDB sizing and backdrop-size policy from the boot config
  attribute injected by the Vite plugin, fetches session then lobby data for
  members/guests, and preloads only the final/winner backdrop;
  `startup.ts`/`SessionProvider` share those queries single-flight with bounded
  timeouts and late-result supersession, and home chunk prefetch waits for the
  session mode so only the landing or app chunks load. Lobby preloads are
  owner-scoped and cleaned by `LobbyPage`. `tmdb-image.ts` bounds TMDB URLs;
  final/winner `.room-backdrop-image` is eager/high/preloaded, above-fold
  content posters may be eager/high, and below-fold, decorative and logo
  imagery is lazy/low.
- **Waiting cloud and motion.** `WordCloud.tsx` keeps geometry reads separate
  from DOM writes and runs one coalesced rAF over pure `word-cloud.ts` physics:
  at most one transform write per word per rendering frame with reads before
  writes; reduced motion uses a standalone geometry frame. `pushOutOfNote` and
  `settleStaticBody` keep words in bounds and clear of the empty note. Hover
  transforms are guarded by `(prefers-reduced-motion: no-preference)`.

## 9. Email and account flows

![Email outbox](diagrams/email-outbox-dark.svg)

1. A service hashes the token, stores `email_tokens` and writes `email_outbox` in
   one transaction.
2. Beat dispatches every 5 s; a claimed row gets a 60 s `queued` lease. The next
   dispatch recovers an expired lease.
3. A worker sends via Resend (or logs in development) and records
   `sent`/`failed`: max 8 attempts, backoff capped at one hour.

- Both claims enforce the ceiling; a recovered crash cannot become attempt 9 and
  is marked `failed` with `Retry limit reached`.
- Completion is fenced on status and attempt. Pending retries skip until due, so
  duplicate broker messages cannot bypass backoff. A late success from the
  original attempt is accepted from `pending`, `sending` or `queued` while its
  attempt number still matches; a newer attempt rejects it.
- Tokens are single-use and SHA-256 hashed; a new token invalidates the previous
  one. TTLs: verify 24 h, reset 1 h, email change 24 h. Email changes apply only
  after confirmation. Export is self-serve JSON and carries groups, personal
  entries and preserved group comments; deletion is support-assisted, locks the
  user, then affected groups sorted, evicts lobbies sorted (rebuilding ready
  open-room pools from the remaining seats), removes personal entries and group
  comments, recomputes the locked groups in sorted order and keeps last-member
  protection.

## 10. TMDB and watch availability

![Catalogue and availability](diagrams/dataflow-catalog-dark.svg)

The API uses async TMDB; Celery uses sync TMDB. Watch availability is a Postgres
snapshot, never a live list render.

- `movie_watch_regions` stores link, fetch time, last error and offer count;
  `movie_watch_providers` stores normalised offer types and provider metadata.
- Freshness is 24 h (`WATCHLOG_WATCH_PROVIDER_TTL_SECONDS`). Stale rows render
  with `stale: true` and refresh in the background or on detail.
- Movie detail backfills missing director, writers or cast from TMDB on a read
  and persists them; a response without credits is retried on a later read.
  `scripts/backfill_credits.py` covers the older catalogue.
- A failed fetch records `last_error`/`last_attempt_at` unless a newer snapshot
  landed in flight. Retry is gated 15 min unless forced. No snapshot means
  detail shows temporarily unavailable; compact lobby omits the badge.
- Snapshot writes lock the region row. Detail refreshes on demand; lobby
  finalists and winners use cache. Beat refreshes group watchlists daily
  (filtering stale/missing rows before the limit) and prefetches active
  finalists every 2 min; lobby post-commit prefetch warms finalists and all
  winner ids.
- TMDB/JustWatch require visible attribution. Availability is regional (`PL` by
  default). Sync clients pace to 10 req/s by default, honour `Retry-After`, and
  the backfill has a per-run budget.
- Ranking signals refresh on three cadences: the daily release-window sync above,
  a daily bulk popularity refresh from TMDB's public daily ID exports (streamed,
  previous-day fallback before publication, scoped to movies with at least 100
  votes), and a weekly promotion pass over vote-count-sorted discover slices
  (genre-sliced when the unsliced pass exceeds the 500-page cap) that imports
  titles crossing the 500-vote deck gate through the details path and refreshes
  score/votes/popularity on titles already held. Both signal jobs are flag-gated
  (`WATCHLOG_SIGNAL_DAILY_POPULARITY_ENABLED`, `WATCHLOG_SIGNAL_PROMOTION_ENABLED`)
  and every signal write stamps `movies.signals_refreshed_at`.
  `scripts/refresh_signals.py daily|promote` runs either pass manually.
- Recommendation evaluation (`scripts/eval_recommendations.py`) compares the
  `taste`, `popularity`, `fallback`, `evergreen`, `blended` and `random`
  strategies, reporting hit rate at pool size, genre diversity, member
  coverage/fairness, night-to-night repeat overlap and Tier-1 leakage counts;
  it refuses to run when embeddings, ranking signals or (for a non-zero blend
  weight) external scores are missing. `scripts/embed_movies.py --coverage`
  reports embedding coverage by tier (`tier_0` broad catalogue, `tier_1`
  deck-eligible, `tier_2` embedded tier) and vote bucket.
- With `WATCHLOG_EMBEDDING_TIER_ENABLED` on, embedding backfills and the nightly
  sweep select missing-or-stale vectors only for Tier 2 — deck-eligible films plus
  group watchlist films and every winner id from finished lobbies — ordered by
  vote count descending, with staleness still decided by the source-digest
  comparison. Bulk
  catalogue imports stop enqueueing per-title embedding tasks; the sweep owns bulk
  work. Sweep counters are `scanned`, `stale`, `embedded`, `unchanged` and
  `failed`. `scripts/prune_embeddings.py` deletes existing out-of-tier vectors and
  rebuilds the HNSW index (`--dry-run` reports counts without changing data;
  `--reindex` rebuilds the index even when nothing is pruned, recovering from a
  failed rebuild). The flag off restores whole-catalogue selection and import
  enqueueing.
- Deck-tier films also carry an internal-only multi-source quality signal from
  MDBList (never displayed): per-source ratings (IMDb, Letterboxd, Rotten
  Tomatoes critics/audience, Metacritic, Trakt) are stored in
  `movie_external_ratings`, and the movie row caches an own blend
  (`external_score`, TMDB excluded, sources weighted by log vote count over
  normalised scores) plus its sync time and MDBList's aggregate as an evaluation
  comparator. The fill (`scripts/fill_external_scores.py`, daily flag-gated job)
  works in batches of at most 200 TMDB ids ordered by evergreen rank, stops on
  the API's daily quota headers (clean stop), and refreshes titles weekly. The
  free tier allows 1,000 requests per day and counts one request per batch
  (verified against the live API: a 3-title batch decremented
  `X-RateLimit-Remaining` from 1000 to 999). Titles missing from a response are
  stamped synced with their stored per-source rows removed, so the table always
  reflects the last response. A Postgres advisory lock serialises fill runs: an
  overlapping run exits cleanly with `already_running=1` instead of colliding on
  the per-source rows. The
  blend enters the evergreen rank as `(1-w)·evergreen + w·external` with
  `WATCHLOG_EXTERNAL_BLEND_WEIGHT` defaulting to 0 and missing external data
  falling back to evergreen alone.

## 11. Background jobs

| Task | Schedule | Purpose |
| --- | --- | --- |
| `email.dispatch_outbox` | 5 s | Enqueue pending mail |
| `email.cleanup_tokens` | hourly :15 | Prune tokens 7 days after expiry/use |
| `email.cleanup_outbox` | daily 03:30 | Prune old sent/failed rows |
| `guests.cleanup_expired` | 5 min | Delete expired guests (cascading their guest seen log); transfer host or delete hostless rooms |
| `guests.cleanup_lobbies` | 15 min | Delete open rooms idle 24 h |
| `watch.refresh_stale` | daily 04:00 | Refresh stale group-watchlist data |
| `watch.prefetch_active_finalists` | 2 min | Warm live final-round and winner watch data |
| `catalog.sync_recent_movies` | daily 05:15 | Discover, insert, refresh movies |
| `catalog.sync_recent_series` | daily 05:25 | Discover, insert, refresh series |
| `catalog.refresh_daily_popularity` | daily 04:30 | Refresh popularity from the TMDB daily export (flag-gated) |
| `catalog.promote_catalogue` | weekly Mon 06:00 | Import/refresh high-vote movies at the deck gate (flag-gated) |
| `catalog.fill_external_scores` | daily 05:45 | Fill internal MDBList ratings for the deck tier (flag-gated) |

Workers initialise settings, logging, Sentry and a sync engine per process;
results are ignored. State lives in Postgres. Import/backfill commands live in
the [runbook](production-runbook.md#catalogue-and-watch-data).

## 12. Configuration and security

- Production requires a 32+ character non-default secret, DB credentials, HTTPS
  public URL, non-default hosts/origins containing that origin, docs disabled,
  and Resend with `MAIL_FROM` and an API key.
- Empty `WATCHLOG_TRUSTED_PROXY_IPS` warns and ignores `X-Forwarded-For`.
- Switches: rate limits on by default; verified-email gate on; legacy UUID join
  off; API docs off.
- Argon2 passwords, constant-time CSRF, session rotation, hashed tokens, hashed
  rate-limit identities, CSP/Permissions-Policy/HSTS, trusted hosts, no exception
  text in errors. Invite links last 7 days; a new link revokes the old one.

## 13. Failure and scale

The API is stateless; extra workers/containers are safe behind the proxy.
WebSockets need no sticky sessions because every process subscribes to Redis.

- **Lobby contention** is per room; writes take a row lock.
- **Redis loss** invalidates sessions and counters; clients re-authenticate.
- **Celery loss** delays mail and refresh; mail waits in `email_outbox`.
- **TMDB/Resend outage** degrades search, watch data or mail, not sign-in.
- **Proxy misconfiguration** is the main risk: no `/ws` upgrade falls back to
  REST; no `X-Forwarded-For` makes everyone share the proxy rate-limit identity.

Out of scope: notifications, user-facing scheduling, an admin UI; account
deletion is support-assisted; limits are fixed-window; one VPS, one Postgres,
one Redis; WebSockets are best-effort with REST recovery.

## 14. Extending the backend

- **Endpoint:** schema → service → thin router → `just openapi` → frontend types.
- **Schema:** model → `just revision "<message>"` → review/apply → `alembic check`.
- **Job:** add to `TASK_MODULES`, schedule in `app/celery_app.py`, test `.apply()`.
- Update the matching diagram when a flow changes.

## 15. Domain vocabulary

- **Movie** — a catalogue title; code and user-facing copy both say "movie".
- **Personal list / personal entry** — one member-owned private record per
  movie with state `want_to_watch`, `seen` or `watched`; **watched** carries the
  member's single 1–10 **personal score**, clearing the score moves it back to
  **seen**, and a lobby “Seen it” vote ensures `seen` without downgrading.
- **Club score** — the average of active group members' personal scores for a
  group film; **group watched** means more than half of active members have a
  personal score for it. **Group lobby exclusion** means a group film with
  status `watched` or any personal score from an active group member; such
  films never enter that group's lobby deck, while non-group scored films and
  unscored group films remain eligible.
- **Group comment** — a member's group-scoped comment and spoiler flag on a
  group film, preserved without owning a score.
- **Lobby idea** — a participant's pre-start `genre`, `decade` (or exact year) or
  `title` suggestion. The cloud aggregates normalised ideas and counts distinct
  people; identities never leave the server.
- **Finalist** — a movie that survives the vote rounds and reaches the final
  ballot; **Winner** — a finalist picked by every submitted player in the final
  round (the intersection of submitted pick sets, ordered by finalist order). A
  lobby records a `winner_movie_ids` list that may be empty when there is no
  unanimous pick. A group entry won by a movie night is labeled **Winner · date**;
  multiple winners from one movie night share the same label and date, and
  manual entries keep their member credit.
- **Guest seen log** — temporary guest-owned seen-only rows written by lobby
  “Seen it” votes; they expire with the guest and merge into personal entries
  when the guest claims an account.
- **Taste threshold** — a positive taste signal is a personal entry `watched`
  with a personal score of 7 or higher; lower scores, unscored seen entries and
  want-to-watch entries contribute nothing, and there are no negative signals.
- **Taste vector** — computed on demand from `movie_embeddings` matching the
  configured model, digest and dimensions; no persisted vectors, cache, refresh
  job or backfill. **Personal taste vector** averages a member's scored movies
  meeting the threshold; **group taste vector** averages distinct group films
  with active members' threshold scores plus past finished group winners
  (winners included regardless of score); **member average** averages eligible
  active members' personal taste vectors equally, first averaging each member's
  movies and skipping members without vectors.
- **Taste switches** — `lobbies.use_group_taste` and `lobbies.use_member_taste`:
  both default on for group rooms, both usable vectors blend two-thirds group
  with one-third member, a single enabled usable vector is used alone, and
  neither falls back to the **popular deck** (diverse popular picks). Open
  rooms keep group taste off and default Players' taste (`use_member_taste`)
  on: when on they rank the taste half from the equal-weight average of seated
  signed-in members' personal taste vectors, otherwise fall back to the popular
  deck, always excluding movies any seated signed-in member has seen or
  watched.
- **Popular deck** — the diverse popular fallback deck, excluding group films
  that are watched or scored by an active group member in group rooms and
  seated signed-in members' seen/watched movies in open rooms; it backs
  `pool_strategy = popular`.
