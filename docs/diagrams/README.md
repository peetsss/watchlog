# Data-flow diagrams

Self-contained HTML diagrams of how data moves through watchlog. Open any HTML
file directly in a browser; each one embeds its own CSS and SVG and uses the
dark editorial skin from Diagram Design. Fonts load from Google Fonts with
system fallbacks, so the diagrams still open offline. The Markdown pages embed
the SVG versions; the HTML files add the page shell and fonts.

These describe the current working tree, not an aspirational design. The source
paths listed below are the authority if a diagram and the code disagree.

## Set

| File | What it shows |
| --- | --- |
| [`architecture-runtime-dark.svg`](architecture-runtime-dark.svg) · [HTML](architecture-runtime-dark.html) | Runtime topology: browser → proxy → FastAPI, PostgreSQL, Redis, Celery and the external TMDB/Resend edge. |
| [`architecture-frontend-dark.svg`](architecture-frontend-dark.svg) · [HTML](architecture-frontend-dark.html) | Frontend shell flow: shared routes → shell serving → boot-preload → React SPA → waiting cloud, plus media and metadata policy. |
| [`dataflow-request-dark.svg`](dataflow-request-dark.svg) · [HTML](dataflow-request-dark.html) | The synchronous request path: middleware, session/CSRF, dependency-resolved viewer, router → service, the service transaction, commit, and the after-commit publish to Redis. |
| [`identity-sessions-dark.svg`](identity-sessions-dark.svg) · [HTML](identity-sessions-dark.html) | Anonymous, guest and member session states; login, guest start, claim merging the seat, votes and guest seen log into the member's personal list, logout, expiry and password revocation. |
| [`data-model-dark.svg`](data-model-dark.svg) · [HTML](data-model-dark.html) | The table clusters and the foreign-key edges that carry identity, group, lobby, personal list, mail and watch data, including `personal_entries`, `guest_seen_entries` and the lobby `use_group_taste`/`use_member_taste` switches. |
| [`lobby-state-dark.svg`](lobby-state-dark.svg) · [HTML](lobby-state-dark.html) | The `ready → playing → final_round → finished` machine, its exits, and who may call each action, including the host-only `taste` action while `ready`; open pools rebuild while ready and recompute once at start before freezing. |
| [`dataflow-lobby-dark.svg`](dataflow-lobby-dark.svg) · [HTML](dataflow-lobby-dark.html) | The lobby write and fan-out sequence: action → row lock → pure `Game` transition → saved version and Seen it personal seen entry or guest seen log in the vote transaction → Redis pub/sub → personalised `lobby.state` to every connected client; ready open-room participant or Players' taste changes rebuild the pool before start. |
| [`dataflow-group-dark.svg`](dataflow-group-dark.svg) · [HTML](dataflow-group-dark.html) | The group watchlist path: add a movie via TMDB, ensure the adder's personal `want_to_watch` entry, score into `personal_entries`, derive `watched` from the active-member personal-score threshold, preserve `group_comments`, and project watchlists/home back to the SPA. |
| [`email-outbox-dark.svg`](email-outbox-dark.svg) · [HTML](email-outbox-dark.html) | The outbox state machine: same-transaction enqueue, dispatch and send leases, attempt ceiling, backoff and fenced completion. |
| [`watch-availability-dark.svg`](watch-availability-dark.svg) · [HTML](watch-availability-dark.html) | The watch snapshot lifecycle: missing, fresh, stale, failed and backed off, and what each state renders. |
| [`dataflow-catalog-dark.svg`](dataflow-catalog-dark.svg) · [HTML](dataflow-catalog-dark.html) | The two background catalogue pipelines: `CatalogSync` into `movies`, and TMDB/JustWatch offers into the watch snapshot tables. |
| [`dataflow-retrieval-dark.svg`](dataflow-retrieval-dark.svg) · [HTML](dataflow-retrieval-dark.html) | The lexical search path: query, normalise, filters, FTS and trigram match, weighted rank and limit; the trigger and backfill maintain the search columns. |
| [`dataflow-recommendations-dark.svg`](dataflow-recommendations-dark.svg) · [HTML](dataflow-recommendations-dark.html) | The lobby deck path: group creation/restart pools with the on-demand group taste vector and equal-weight member average blended two-thirds/one-third under host Group taste and Member taste switches, excluding group films that are watched or scored by any active member; open pools using the equal-weight average of seated signed-in members' personal taste vectors under the host's Players' taste switch or diverse popular fallback, with always-on seen/watched exclusions (want-to-watch stays eligible; guests ignored); cosine ranking, interleaved popular half, ready-room rebuilds, start-time recompute and freeze, and the idea filters, matches and top-up stored on the lobby. |
| [`dataflow-async-dark.svg`](dataflow-async-dark.svg) · [HTML](dataflow-async-dark.html) | The transactional email outbox and the guest-cleanup publisher: same-transaction enqueue, Celery dispatch/retry through Resend, and `LobbyChanged` fan-out after expired-guest cleanup. |
| [`release-pipeline-dark.svg`](release-pipeline-dark.svg) · [HTML](release-pipeline-dark.html) | The dev → release PR → tag → image → promote → main → VPS pipeline, with its two manual gates. |

## Reading the diagrams

- Arrows are orthogonal. Blue means HTTP/WebSocket, an auth transition or an
  external call; coral marks the focal change boundary, a manual gate or a
  headline result; dashed strokes are after-commit, async, return, schedule or
  expiry edges.
- Sequence time runs top to bottom. Solid arrows are calls; dashed arrows are
  returns; dashed arrows with an open head are async events.
- State diagrams read left to right or top to bottom; the label on an edge is the
  action that causes the transition.
- `stale` in the catalogue and watch diagrams means the snapshot is older than
  `WATCHLOG_WATCH_PROVIDER_TTL_SECONDS`; it still renders, with `stale: true`.

## Sources

- Frontend shell and cloud: `app/main.py`, `app/spa_routes.json`,
  `app/page_metadata.json`, `frontend/index.html`,
  `frontend/public/boot-preload.js`, `frontend/vite.config.ts`,
  `frontend/vite-plugin-{spa-dev,boot-config,lobby-shell}.js`,
  `frontend/src/lib/{app-routes,route-loaders,page-metadata,startup,media-policy,tmdb-image}.ts`,
  `frontend/src/pages/lobby/{WordCloud.tsx,word-cloud.ts}`.
- Runtime and request path: `app/main.py`, `app/core/session_middleware.py`,
  `app/core/csrf.py`, `app/api/deps.py`,
  `app/services/viewer_session.py`, `app/services/lobby_store.py`.
- Identity and sessions: `app/core/sessions.py`, `app/core/session_middleware.py`,
  `app/api/routers/auth.py`, `app/services/auth.py`, `app/services/guest.py`,
  `app/services/personal_list.py`, `app/models/personal.py`,
  `app/services/viewer_session.py`.
- Data model: `app/models/`, `alembic/versions/`.
- Lobby: `app/realtime/ws_lobby.py`, `app/realtime/hub.py`,
  `app/domain/lobby/engine.py`, `app/domain/lobby/actions.py`,
  `app/services/lobby_membership.py`, `app/services/lobby_actions.py`,
  `app/services/lobby_lifecycle.py`, `app/services/lobby_pool.py`,
  `app/services/lobby_unit.py`, `app/services/lobby_events.py`,
  `app/services/lobby_store.py`, `app/services/lobby_projection.py`,
  `app/services/lobby_ideas.py`, `app/domain/lobby/ideas.py`,
  `app/services/personal_list.py`, `frontend/src/pages/lobby/PlayingRoom.tsx`,
  `frontend/src/pages/lobby/WaitingRoom.tsx`, `frontend/src/components/StartNightDialog.tsx`.
- Group watchlist: `app/api/routers/groups.py`, `app/services/groups.py`,
  `app/services/group_status.py`, `app/services/group_reads.py`,
  `app/services/personal_list.py`, `app/models/personal.py`,
  `app/models/group.py`, `app/services/movies.py`, `app/services/home.py`.
- Email: `app/services/email_tokens.py`, `app/services/email_outbox.py`,
  `app/services/account.py`, `app/services/mail.py`, `app/tasks/email.py`.
- Watch availability: `app/services/watch_providers.py`,
  `app/services/movies.py`, `app/tasks/watch_providers.py`,
  `scripts/backfill_watch_providers.py`.
- Catalogue: `app/celery_app.py`, `app/tasks/catalog.py`,
  `app/services/catalog.py`, `scripts/sync_catalog.py`.
- Retrieval: `app/services/retrieval/`,
  `alembic/versions/000d_movies_retrieval.py`,
  `scripts/backfill_retrieval_fields.py`, `scripts/eval_retrieval.py`.
- Recommendations: `app/services/recommendations.py`,
  `app/services/lobby_pool.py`, `app/services/lobby_ideas.py`,
  `app/domain/lobby/ideas.py`, `app/services/lobby_lifecycle.py`,
  `app/services/lobby_actions.py`, `app/services/lobby_store.py`,
  `app/services/guest.py`, `app/models/personal.py`,
  `app/models/embedding.py`, `scripts/eval_recommendations.py`,
  `scripts/seed_recommendation_eval.py`,
  `alembic/versions/000h_lobby_pool_strategy.py`,
  `alembic/versions/000i_lobby_ideas.py`,
  `alembic/versions/000r_lobby_taste_switches.py`.
- Async jobs: `app/celery_app.py`, `app/services/account.py`,
  `app/services/mail.py`, `app/tasks/email.py`, `app/tasks/guests.py`,
  `app/realtime/hub.py`.
- Release pipeline: `.github/workflows/ci.yml`, `.github/workflows/release.yml`,
  `.github/workflows/release-image.yml`, `.github/workflows/promote.yml`,
  `release-please-config.json`, `.release-please-manifest.json`.
