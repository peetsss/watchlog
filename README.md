<p align="center">
  <img src="logo/watchlog-horizontal-dark.svg" alt="watchlog" width="420" />
</p>

<p align="center">
  <strong>A quieter place for movie people.</strong><br />
  Group watchlists, club scores, and a real-time movie-night lobby.
</p>

<p align="center">
  <a href="https://watchlog.org/"><strong>Check it out live at watchlog.org</strong></a>
</p>

<p align="center">
  <img alt="Python 3.14" src="https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white" />
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-0.163-009688?logo=fastapi&logoColor=white" />
  <img alt="React 19" src="https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=111111" />
  <img alt="TypeScript" src="https://img.shields.io/badge/TypeScript-7-3178C6?logo=typescript&logoColor=white" />
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-pgvector-4169E1?logo=postgresql&logoColor=white" />
  <img alt="Redis" src="https://img.shields.io/badge/Redis-8-DC382D?logo=redis&logoColor=white" />
</p>

![watchlog landing page](docs/screenshots/landing.jpg)

## What it is

watchlog turns the group chat, streaming-service hunt and spreadsheet into one
room. A club keeps a shared watchlist and scores; a movie night runs film by
film, then unanimous finalists picked by everyone become the night's winners.

- **Groups and watchlists** — invite by link, track films and keep the crew's
  history together.
- **Guest nights** — host or join an open room with just a display name, then
  claim the account later without losing votes or the host seat.
- **Live lobby** — ready up, vote film by film, reveal the ballot together, then
  shortlist unanimous picks and pick any subset of finalists; every movie
  everyone picks becomes a winner and joins the club watchlist.
- **Scores and availability** — member-only club averages, plus TMDB/JustWatch
  availability cached per region.
- **Accounts** — verification, password reset, email change, session revocation
  and self-serve data export.

## Screens

| The club | The reel |
| --- | --- |
| ![group watchlist](docs/screenshots/group.jpg) | ![lobby voting](docs/screenshots/lobby.jpg) |

| Groups | Mobile |
| --- | --- |
| ![groups](docs/screenshots/groups.jpg) | <img src="docs/screenshots/mobile-home.jpg" alt="mobile home" width="260" /> |

## Quick start

Work on `dev`; feature PRs target `dev`. `main` only receives release
promotions.

Docker + Docker Compose, [uv](https://docs.astral.sh/uv/), Node 26 (`.nvmrc`) and npm, and
[just](https://github.com/casey/just).

```bash
cp .env.template .env        # add TMDB_ACCESS_TOKEN for live film search
uv sync
just hooks                   # backend checks + frontend tests/build before each commit
just dev                     # API, Postgres, Redis, Celery
just seed                    # demo users and films; password: correct horse
just frontend                # Vite on http://localhost:5173
```

SPA <http://localhost:5173> · API <http://localhost:8001> ·
Swagger <http://localhost:8001/api/docs>

The dev stack binds loopback only. Rate limits are disabled and docs are
enabled, so do not expose it to an untrusted network. For a phone on the LAN,
run `npm run dev -- --host 0.0.0.0` explicitly.

Development mail prints to the worker logs. Set `WATCHLOG_MAIL_BACKEND=resend`
and the Resend values for real email.

## Production

Development happens on `dev`; `main` is production. Releases and promotions are
manual workflow dispatches, and the VPS only pulls images. The first production
release was tagged manually; later releases go through the Release workflow.

Local production build:

```bash
just prod
```

First-time server setup and the release pipeline live in the
[deployment guide](docs/deployment.md). Day-two operations live in the
[production runbook](docs/production-runbook.md).

## Tests

```bash
just check                         # backend: lint, formatting, Alembic drift, pytest
just frontend-check                # frontend: Biome lint/format, typecheck, tests, build
cd frontend && npm run verify:all  # Playwright flows against the dev stack
```

The Playwright suite needs the dev stack, a seeded demo club (`just seed`) and
Vite running. `just frontend-verify` checks Node 26 and the SPA URL first
(`WATCHLOG_URL`, default `http://localhost:5173`). It uses installed Chrome
(`CHROME_PATH`) and mutates the local dev database; screenshots go to
`/tmp/watchlog-verify` (`WATCHLOG_OUT`).

## Documentation

- [Backend architecture](docs/architecture.md) — the runtime, request path,
  identity, data model, lobby state machine and background jobs, with diagrams.
- [Data-flow diagrams](docs/diagrams/README.md) — the visual source of truth for
  every flow in the architecture.
- [Deployment guide](docs/deployment.md) — first-time server setup, GitHub
  settings and the release pipeline.
- [Production runbook](docs/production-runbook.md) — deploy, rollback, restore,
  admin CLI and incident checks.
- [OpenAPI contract](docs/openapi.json) — regenerate with `just openapi` and
  `npm run api:types`.

## License

Copyright (c) 2026 peetsss. All rights reserved.

This repository is publicly available for viewing and evaluation purposes only.

No permission is granted to copy, modify, distribute, or use this software
without prior written permission.
