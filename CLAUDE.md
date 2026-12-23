# TDPdf signing server (Derek's Documenso fork)

Self-hosted Documenso built from upstream + `fork/patches/`, deployed with `deploy/`, backed up by `backup/`.
Runs on doodlessd. See `README.md`, `fork/README.md`, `deploy/README.md`, `backup/README.md`.

## Alerting
Alerts go to ntfy (https://alert.thedoodleproject.net, topic tdpdf) via SigNoz channel
ntfy-tdpdf. Rules live in scripts/signoz/ and are applied by name; never create rules in the UI.
CI failure notices use the NTFY_URL secret. Tokens are never committed. Mattermost is retired.
Source of truth: K3s docs/current-state.md "alerting moved from Mattermost to ntfy".

Repo specifics:
- Two services send telemetry through oltp-relay to SigNoz: the backup job (service.name `doodlessd-backup`,
  `backup/lib-otlp.sh`) and the Documenso server (service.name `documenso`, fork patches 0009 and 0013: traces,
  logs and the `documenso.*` measures). Signing tokens are redacted before export (`docker/otel/redact.mjs`,
  patch 0012). Do not add a rule that queries data that does not exist.
- Rules: `scripts/signoz/alert_rules.py`. Apply: `scripts/signoz/apply_alert_rules.py` (`--check` runs
  every query against real data, `--apply` writes). It defaults to channel `ntfy-tdpdf` and exits
  loudly if that channel is missing. Tests: `python3 -m unittest discover -s tests/signoz -v`.
- Forgejo is canonical (TDP-809): work, PRs and CI happen at git.cluster.thedoodleproject.net/doodlemania2/documenso.
  The public GitHub repo is a read-only push mirror (Actions, issues, wiki and projects off); the README and the
  sign.tdpdf.com source link keep pointing at it for the AGPL offer. Never push or merge on GitHub.
- CI is in `.forgejo/workflows/`. `ci.yml` runs on every PR and on push to main, on Forgejo runners (tdp-linux). Five checks are required by branch protection on main: `shellcheck`, `patches`,
  `compose`, `python`, `secrets`. Rename a job only together with the protection rule.
  `image-build.yml` runs `PUSH=0 fork/build.sh` by hand or weekly, on the doodlemanage build
  runner (label `tdp-build-documenso`, repo variable `BUILD_RUNNER`). Never add a `pull_request` or
  `pull_request_target` trigger to it or to `deploy.yml`: the runners hold the Docker socket and the edge key.
- Both workflows post failures to ntfy with the `NTFY_URL` secret (plain-text POST with
  Title/Priority/Tags, `|| true`). Any new workflow must do the same.
- Main is protected: a PR is required, the five checks must pass, the branch must be up to date,
  no force push, no deletion. Admin enforcement is OFF so Derek can merge in an emergency.
- `deploy.yml` builds, pins and deploys on a merge to main that changes `fork/pins.env`,
  `fork/build.sh`, `fork/patches/` or `deploy/docker-compose*.yml`. Build runs on doodlemanage, deploy
  on a runner labelled `edge-deploy-documenso` (doodlemanage or doodlessd2). It reaches the edge primary
  only through `/etc/edge-deploy/edge-ssh` (`sync`, `login`, `run`); that key is root on the edge, so the job
  must never run on a pull request. The script is `deploy/doodlessd/deploy.sh`.
  `deploy/docker-compose.image.yml` is written by the workflow (a `[skip ci]` commit to main); never edit it by hand.
  `deploy.sh` refuses a downgrade, dumps the database first, and rolls back on a failed health check.
  Needs secrets `FLEET_REGISTRY_USERNAME`, `FLEET_REGISTRY_TOKEN`, `EDGE_REGISTRY_USERNAME`, `EDGE_REGISTRY_PASSWORD`, `NTFY_URL`, `SOCIALS_TOKEN`.
- The stack on doodlessd runs three compose files, in this order: `docker-compose.yml`,
  `docker-compose.azure-kv.yml`, `docker-compose.image.yml`.

## Upstream adoption is Derek's call, every time
Never bump `fork/pins.env` to a new upstream release (or deploy one) on your own initiative. When a
new Documenso release exists, tell Derek what changed (release notes, migrations, v2 API changes,
patch conflicts) and wait for a yes. The v2.18.0 -> v2.21.1, v2.21.1 -> v2.22.0 and v2.22.0 -> v2.23.1 syncs were done at his request.

## Worktrees

Follow the shared convention in `/Volumes/Data/repos/CLAUDE.md`:

- Create: `/Volumes/Data/repos/_tools/wt new documenso <issue#>-<slug> [branch]`. It freshens the primary and cuts `/Volumes/Data/repos/documenso.worktrees/<issue#>-<slug>` from `origin/main`.
- Reclaim: `/Volumes/Data/repos/_tools/wt done documenso <issue#>-<slug>` once the branch has landed on `main`.
- Leave the primary checkout on `main` and clean. Do not use `git stash`, because all worktrees share one stash stack.
