#!/usr/bin/env bash
# Rolls the documenso app container to the image in deploy/docker-compose.image.yml.
# Run by .forgejo/workflows/deploy.yml on the edge primary through `edge-ssh run documenso-stack deploy.sh incoming`.
# The job first syncs the checked-in compose files to $STACK_DIR/incoming and this script to $STACK_DIR.
#
#   deploy.sh <dir with the new compose files>      relative to the stack folder, e.g. incoming
#   deploy.sh prune                                 only delete old pre-deploy dumps (see prune_dumps), then stop
#   deploy.sh prune --dry-run                       only list what it would delete
#
# What it does, in order. Any failure after step 5 rolls back to the previous files and image.
#   1. Read the new image reference. Refuse a downgrade (version in the tag, compared with sort -V).
#   2. Pull the new image by digest.
#   3. Dump the database (pg_dumpall inside the db container) to $STACK_DIR/predeploy/, then delete old dumps.
#   4. Save the stack's current compose files to $STACK_DIR/.rollback/.
#   5. Copy the checked-in compose files into the stack and `up -d documenso`.
#   6. Wait for the container to be healthy and to run the pulled image.
#
# A rollback restores the old image. It does NOT undo database migrations that already ran. If the
# new version migrated the schema, read its rollback note in fork/README.md. Restoring the dump from step 3 is the
# last resort: it loses everything signed since.
set -euo pipefail

src="${1:?usage: deploy.sh <dir with docker-compose*.yml> | prune [--dry-run]}"
STACK_DIR="${STACK_DIR:-/home/derek/documenso-stack}"
APP=documenso-app
DB=documenso-db
KEEP_DUMPS=5
# Deleted data must be gone from every backup within 90 days (TDP-1557). The nightly backup copies predeploy/ and
# keeps its copies for 4 weeks, so a dump may stay here for 45 days at most.
DUMP_MAX_DAYS=30        # every dump but the newest
NEWEST_DUMP_MAX_DAYS=45 # the newest one, the last way back
HEALTH_WAIT_SECONDS="${HEALTH_WAIT_SECONDS:-300}" # first boot runs the Prisma migrations
FILES=(docker-compose.yml docker-compose.azure-kv.yml docker-compose.image.yml)

die() { echo "deploy: $*" >&2; exit 1; }

# v2.21.1-tdp.3 -> 2.21.1.3, so sort -V orders it. Empty output means "no version in the string".
sortable_version() {
  grep -oE 'v[0-9]+\.[0-9]+\.[0-9]+-tdp\.[0-9]+' <<<"$1" | head -n1 | sed -E 's/^v//; s/-tdp\./\./'
}

# True when $1 is older than $2.
older_than() {
  [[ "$1" != "$2" && "$(printf '%s\n%s\n' "$1" "$2" | sort -V | head -n1)" == "$1" ]]
}

# Keeps at most KEEP_DUMPS dumps, none older than DUMP_MAX_DAYS, except that the newest stays until it is
# NEWEST_DUMP_MAX_DAYS old. Only a run of this script deletes anything: a daily `deploy.sh prune` is what holds
# the limit when there is no deploy for weeks.
prune_dumps() {
  local dump max n=0
  while IFS= read -r dump; do
    n=$((n + 1))
    max=$DUMP_MAX_DAYS
    ((n == 1)) && max=$NEWEST_DUMP_MAX_DAYS
    if ((n > KEEP_DUMPS)) || [[ -n "$(find "$dump" -mmin +$((max * 24 * 60)))" ]]; then
      if [[ "${1:-}" == --dry-run ]]; then
        echo "would delete: $dump"
      else
        rm -f -- "$dump"
        echo "deleted old dump: $dump"
      fi
    fi
  done < <(find "$STACK_DIR/predeploy" -maxdepth 1 -type f -name 'documenso-*.sql.gz' -exec ls -1t {} +)
}

compose() {
  local args=() f
  for f in "${FILES[@]}"; do
    [[ -f "$STACK_DIR/$f" ]] && args+=(-f "$STACK_DIR/$f")
  done
  docker compose --project-directory "$STACK_DIR" "${args[@]}" "$@"
}

wait_healthy() { # wait_healthy <image id the container must run, or empty>
  local want="$1" deadline=$((SECONDS + HEALTH_WAIT_SECONDS)) status have
  while ((SECONDS < deadline)); do
    status="$(docker inspect -f '{{.State.Health.Status}}' "$APP" 2>/dev/null || echo missing)"
    have="$(docker inspect -f '{{.Image}}' "$APP" 2>/dev/null || true)"
    if [[ "$status" == healthy && ( -z "$want" || "$have" == "$want" ) ]]; then return 0; fi
    sleep 3
  done
  return 1
}

if [[ "$src" == prune ]]; then
  [[ -d "$STACK_DIR/predeploy" ]] || die "$STACK_DIR/predeploy is missing"
  [[ $# -eq 1 || ( $# -eq 2 && "$2" == --dry-run ) ]] || die "usage: deploy.sh prune [--dry-run]"
  prune_dumps "${2:-}"
  exit 0
fi

[[ -f "$src/docker-compose.image.yml" ]] || die "$src/docker-compose.image.yml is missing"
new_ref="$(sed -nE 's/^[[:space:]]*image:[[:space:]]*([^[:space:]#]+).*/\1/p' "$src/docker-compose.image.yml" | head -n1)"
[[ "$new_ref" == *@sha256:* ]] || die "image reference is not pinned by digest: '$new_ref'"

# 1. Downgrade guard. The database may already be migrated by a newer version.
new_v="$(sortable_version "$new_ref")"
[[ -n "$new_v" ]] || die "no version (vX.Y.Z-tdp.N) in the new image tag: $new_ref"
if docker inspect "$APP" >/dev/null 2>&1; then
  cur_ref="$(docker inspect -f '{{.Config.Image}}' "$APP")"
  cur_v="$(sortable_version "$cur_ref")"
  [[ -n "$cur_v" ]] || die "cannot read a version from the running image '$cur_ref'; refusing to guess"
  if older_than "$new_v" "$cur_v"; then
    die "refusing to deploy $new_v over the running $cur_v (a downgrade; the schema may be newer)"
  fi
  echo "version check: running $cur_v -> new $new_v"
fi

# 2. Pull first, so a bad reference fails before anything changes.
docker pull "$new_ref"
want_id="$(docker image inspect -f '{{.Id}}' "$new_ref")"

# 3. Database dump.
mkdir -p "$STACK_DIR/predeploy"
dump="$STACK_DIR/predeploy/documenso-$(date +%Y%m%dT%H%M%S).sql.gz"
db_user="$(docker exec "$DB" printenv POSTGRES_USER)"
(umask 077; docker exec -u postgres "$DB" pg_dumpall --clean --if-exists -U "$db_user" | gzip > "$dump") ||
  { rm -f "$dump"; die "the database dump failed; nothing was changed"; }
[[ -s "$dump" ]] || die "the database dump is empty: $dump"
echo "database dump: $dump"
prune_dumps

# 4. Save the current state.
rm -rf "$STACK_DIR/.rollback"; mkdir -p "$STACK_DIR/.rollback"
for f in "${FILES[@]}"; do
  [[ -f "$STACK_DIR/$f" ]] && cp -a "$STACK_DIR/$f" "$STACK_DIR/.rollback/$f"
done
had_running=0; docker inspect "$APP" >/dev/null 2>&1 && had_running=1

rollback() {
  echo "deploy: ROLLING BACK" >&2
  for f in "${FILES[@]}"; do
    if [[ -f "$STACK_DIR/.rollback/$f" ]]; then cp -a "$STACK_DIR/.rollback/$f" "$STACK_DIR/$f"; else rm -f "$STACK_DIR/$f"; fi
  done
  if ((had_running)); then
    compose up -d documenso || true
    if wait_healthy ""; then echo "deploy: rolled back; the app is healthy on the previous image" >&2
    else echo "deploy: ROLLBACK DID NOT BECOME HEALTHY. Look at the host now." >&2; fi
  fi
  echo "deploy: database dump from before this deploy: $dump" >&2
  echo "deploy: a rollback does not undo migrations. If the schema changed, read the rollback note in fork/README.md first." >&2
  echo "deploy: restoring the dump loses everything signed since it was taken." >&2
  docker logs --tail=60 "$APP" >&2 || true
}

# 5. Switch.
for f in "${FILES[@]}"; do
  [[ -f "$src/$f" ]] || die "$src/$f is missing" # nothing has changed yet
done
for f in "${FILES[@]}"; do cp -f "$src/$f" "$STACK_DIR/$f"; done
compose config -q || { rollback; die "the compose files do not validate"; }
compose up -d documenso || { rollback; die "docker compose up failed"; }

# 6. Verify.
if wait_healthy "$want_id"; then
  echo "$new_ref" > "$STACK_DIR/.deployed-image"
  echo "deploy: documenso is healthy on $new_ref"
else
  rollback
  die "documenso did not become healthy on $new_ref within ${HEALTH_WAIT_SECONDS}s"
fi
