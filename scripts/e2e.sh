#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname "$0")/.."
if [ ! -f docker/.env ]; then
  echo "docker/.env not found. Copy docker/.env.example to docker/.env and run again." >&2
  exit 2
fi
exec 9>"${TMPDIR:-/tmp}/law-by-ai-e2e.lock"
if ! flock -n 9; then
  echo "Another scripts/e2e.sh run is active on this host. Wait for it to end, then run again." >&2
  exit 6
fi
for v in POSTGRES_PASSWORD LAWBYAI_OWNER_PASSWORD LAWBYAI_APP_PASSWORD REDIS_PASSWORD MINIO_SECRET_KEY INIT_ADMIN_PASSWORD AUTH_COOKIE_KEY; do
  export "$v=$(openssl rand -hex 24)"
done
export E2E_UID="$(id -u)" E2E_GID="$(id -g)"
mkdir -p test-results
chmod 700 test-results
dc() { docker compose -p law-by-ai-e2e -f docker/docker-compose.yml -f docker/docker-compose.e2e.yml "$@"; }
rc=0
trap 'rc=130; exit' INT TERM
trap 'dc down -v --remove-orphans >/dev/null 2>&1; exit $rc' EXIT
if ! dc build e2e app init; then
  rc=3
elif ! dc up -d --wait app; then
  rc=4
  dc logs app >&2
else
  dc run --rm e2e
  rc=$?
fi
