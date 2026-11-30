# watchlog deployment guide

First-time server setup and the release pipeline for the single-VPS Docker
Compose deployment. Day-two operations live in the
[production runbook](production-runbook.md).

[Release pipeline](diagrams/release-pipeline-dark.html)

TLS is terminated by a reverse proxy on the host; everything else runs in
Compose. The VPS only pulls images. It never builds.

## Host reverse proxy

The proxy is configured on the server, outside this repository. Our VPS uses
Caddy; any proxy works if it:

- serves the domain in `WATCHLOG_PUBLIC_URL` on 80/443 with a valid certificate;
- forwards to `127.0.0.1:8000`;
- supports WebSocket upgrades on `/ws`; cap frames to 64 KiB and set a
  connection/message limit at the proxy as the outer guard;
- caps request bodies at 1 MiB; the app returns `413` and the proxy limit is the
  first line of defence;
- sets `X-Forwarded-For` (rate limits key on the client IP) and
  `X-Forwarded-Proto` (scheme);
- leaves port 8000 closed at the firewall, so the proxy is the only entry point.

Set `WATCHLOG_TRUSTED_PROXY_IPS` to the proxy address as seen by the API:
comma-separated exact IPs or CIDRs. With an empty value the API ignores
`X-Forwarded-For` entirely and rate limits key on the proxy IP. Find the Docker
gateway with `docker network inspect watchlog_watchlog`; a value such as
`172.18.0.0/16` is accepted.

Do not use `0.0.0.0/0`; that would let untrusted peers forge the client IP.

After proxy changes, reload it and confirm the site and `/ws` still work. On our
VPS that is `sudo systemctl reload caddy`, with logs in
`journalctl -u caddy -f`.

## VPS bootstrap

1. Create a `deploy` user and add it to the `docker` group. Docker group access
   is effectively root; protect the key and the VPS login accordingly.
2. Clone the repository to `/srv/watchlog` with a deploy key or token. The
   workflow runs `git fetch origin main` and resets the working tree to it.
3. Create `.env` from `.env.template`, fill the production secrets and domain
   values, and keep it out of Git:

   ```bash
   chmod 600 .env
   ```

4. Log in to GHCR as the deploy user with a token that can read packages:

   ```bash
   docker login ghcr.io -u <github-user>
   ```

   Make the package public instead if you prefer anonymous pulls.
5. Configure the host reverse proxy and firewall as described above.
6. Deploy the current release manually:

   ```bash
   cd /srv/watchlog
   export WATCHLOG_IMAGE=ghcr.io/<owner>/watchlog:v<current-version>
   docker compose pull
   docker compose up -d --remove-orphans
   curl -fsS http://127.0.0.1:8000/ready
   ```

Check `git tag --list` before deploying. If the release tag already exists,
promote it instead of creating it again.

## GitHub settings

- Keep `main` as the default branch. Feature PRs target `dev`.
- Protect `dev` and `main`: require pull requests, the `backend`, `frontend`,
  `image-check` and `PR title` checks, and disable force pushes.
- Allow only squash merges on `main`. The deploy job requires the commit body to
  contain `chore(release): vX.Y.Z`, which is the promotion PR title. Squash keeps
  the subject clean; a merge commit also passes but is noisier.
- Add a repository secret `AUTOMATION_TOKEN`: a fine-grained PAT with
  `contents: write`, `issues: write` and `pull-requests: write`. It is required:
  release-please and the promotion workflow refuse to run without it, so
  bot-created PRs always trigger checks.

Create a `production` environment (Settings → Environments) and add these
environment secrets:

| Secret | Value |
| --- | --- |
| `VPS_HOST` | VPS hostname or IP |
| `VPS_USER` | `deploy` |
| `VPS_SSH_KEY` | private ed25519 key for the deploy user |
| `VPS_KNOWN_HOSTS` | output of `ssh-keyscan -H <VPS_HOST>` |
| `VPS_PORT` | optional, defaults to `22` |
| `VPS_APP_DIR` | optional, defaults to `/srv/watchlog` |

Add required reviewers to the environment if production deploys should wait for
approval.

Generate the key pair on a trusted machine:

```bash
ssh-keygen -t ed25519 -f watchlog-deploy -C watchlog-deploy
ssh-keyscan -H <VPS_HOST>
```

Put the public key in the deploy user’s `~/.ssh/authorized_keys`, the private key
in `VPS_SSH_KEY`, and the keyscan output in `VPS_KNOWN_HOSTS`.

## Release pipeline

Release and promotion are explicit manual actions:

1. Run the **Release** workflow from `dev` with the version you want.
2. Review and merge the release-please PR on `dev`.
3. Run the **Release** workflow from `dev` again with the same version.
   Release-please tags the merged release commit; `release-image.yml` builds and
   pushes the image and creates the GitHub release.
4. Run the **Promote release** workflow from `dev` with the same version.
5. Review and merge the promotion PR into `main` with squash. The deploy job
   verifies the image and ships it.

Nothing is released or promoted by a normal `dev` push. The version input is
authoritative; release-please does not choose a bump. Select `dev` as the
workflow ref for both manual runs so the newest workflow definition is used.

### First production release

The first production release was tagged manually as `v0.1.0`; later releases use
the Release workflow. If that tag already exists, do not run `git tag v0.1.0`
again. Run **Promote release** with the tag’s version, merge the promotion PR
into `main`, and let the deploy job verify the image.

### Release files

| File | Why it exists |
| --- | --- |
| `release-please-config.json` | Release type, changelog path, version-bump rules and the extra files updated with the version |
| `.release-please-manifest.json` | Last released version per package; release-please reads it with `--manifest-file` |
| `CHANGELOG.md` | Generated from conventional commits in the release PR; do not hand-edit |

The deploy job reads the version from `pyproject.toml`. It does not read
`CHANGELOG.md` or the manifest.

### Workflows

| Workflow | Trigger | Does |
| --- | --- | --- |
| `ci.yml` | PRs and pushes to `dev`/`main` | Checks; Docker build check on PRs; deploy on `main` |
| `release.yml` | Manual dispatch with a version | Release-please release PR |
| `release-image.yml` | Tag `v*` | Image build/push; GitHub release |
| `promote.yml` | Manual dispatch with a version | Promotion PR to `main` |
| `pr-title.yml` | PRs to `dev`/`main` | Conventional PR title check |
