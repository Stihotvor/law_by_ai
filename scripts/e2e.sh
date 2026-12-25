#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname "$0")/.."
if [ ! -f docker/.env ]; then
  echo "docker/.env not found. Copy docker/.env.example to docker/.env and run again." >&2
  exit 2
fi
for cmd in docker flock openssl; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "$cmd not found. Install it, then run again." >&2
    exit 2
  fi
done
# One fixed lock path: the Compose project name is fixed too, whatever TMPDIR is.
exec 9>/tmp/law-by-ai-e2e.lock
if ! flock -n 9; then
  echo "Another scripts/e2e.sh run is active on this host. Wait for it to end, then run again." >&2
  exit 6
fi
for v in POSTGRES_PASSWORD LAWBYAI_OWNER_PASSWORD LAWBYAI_APP_PASSWORD REDIS_PASSWORD MINIO_SECRET_KEY INIT_ADMIN_PASSWORD AUTH_COOKIE_KEY QDRANT_API_KEY MEMGRAPH_PASSWORD; do
  export "$v=$(openssl rand -hex 24)"
done
export E2E_UID="$(id -u)" E2E_GID="$(id -g)"
mkdir -p test-results
chmod 700 test-results
# Old artefacts must not look like evidence of this run.
rm -rf test-results/run
dc() { docker compose -p law-by-ai-e2e -f docker/docker-compose.yml -f docker/docker-compose.e2e.yml "$@"; }
rc=0
trap 'rc=130; exit' INT TERM
cleanup() {
  if ! dc down -v --remove-orphans >/dev/null 2>&1; then
    echo "Cleanup failed. Remove the stack with: docker compose -p law-by-ai-e2e down -v --remove-orphans" >&2
    [ "$rc" -eq 0 ] && rc=7
  fi
  exit "$rc"
}
trap cleanup EXIT
images="law-by-ai:e2e law-by-ai-e2e-app law-by-ai-e2e-init"
old_ids=$(for i in $images; do docker image inspect -f '{{.Id}}' "$i" 2>/dev/null; done)
if ! dc build e2e app init; then
  rc=3
elif ! dc up -d --wait app celery-worker; then
  rc=4
  dc logs app celery-worker >&2
else
  dc run --rm e2e
  rc=$?
fi
# A rebuild moves each tag to a new image and leaves the old one untagged on
# disk. Remove only those old images: an ID that a tag still names stays.
new_ids=$(for i in $images; do docker image inspect -f '{{.Id}}' "$i" 2>/dev/null; done)
for id in $old_ids; do
  case " $new_ids " in *"$id"*) continue ;; esac
  # Any other tag (for example a dev image with the same ID) keeps the image.
  [ "$(docker image inspect -f '{{len .RepoTags}}' "$id" 2>/dev/null)" = "0" ] || continue
  docker image rm "$id" >/dev/null 2>&1 || true
done
