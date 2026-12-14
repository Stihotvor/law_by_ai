#!/usr/bin/env bash
# Quality gate as parallel jobs. Each job has a time limit and its own log.
# Usage: scripts/gate.sh [--no-docker]
# The Docker job runs the whole suite in parallel (docker/docker-compose.parallel.yml).
# Set TEST_WORKERS and TEST_CPUS to match the machine (defaults: 6).
# Exit 0 only when every job passes. Logs: $GATE_LOG_DIR (default: a new temp dir).
set -u

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT" || exit 2
PY="${PY:-.venv/bin}"
LOG_DIR="${GATE_LOG_DIR:-$(mktemp -d -t gate.XXXXXX)}"
mkdir -p "$LOG_DIR" || exit 2
PROJECT="lawgate-$$"
DC=(docker compose -p "$PROJECT" --profile test -f docker/docker-compose.yml -f docker/docker-compose.parallel.yml)
WITH_DOCKER=1
[ "${1:-}" = "--no-docker" ] && WITH_DOCKER=0

cleanup() { [ "$WITH_DOCKER" = 1 ] && "${DC[@]}" down -v --remove-orphans >/dev/null 2>&1; }
trap cleanup EXIT

declare -A PIDS
start() { # name, time limit in seconds, command...
  local name=$1 limit=$2
  shift 2
  ( timeout "$limit" "$@" >"$LOG_DIR/$name.log" 2>&1 ) &
  PIDS[$name]=$!
}

start lint 300 bash -c "$PY/ruff check . && $PY/ruff format --check . && $PY/pyright && $PY/bandit -q -r src/ scripts/ -c pyproject.toml"
start unit 900 bash -c "PYTHONPATH=src $PY/pytest -m 'not integration' -n auto --cov --cov-branch --cov-report=xml -q tests"
if [ "$WITH_DOCKER" = 1 ]; then
  DCQ="$(printf '%q ' "${DC[@]}")"
  start docker 1200 bash -c "$DCQ build test && $DCQ run --rm test"
fi

status=0
for name in "${!PIDS[@]}"; do
  if wait "${PIDS[$name]}"; then
    echo "PASS $name"
  else
    echo "FAIL $name (log: $LOG_DIR/$name.log)"
    status=1
  fi
done

if [ "$status" = 0 ]; then
  if "$PY/diff-cover" coverage.xml --compare-branch=origin/main --fail-under=90 >"$LOG_DIR/diff-cover.log" 2>&1; then
    echo "PASS diff-cover"
  else
    echo "FAIL diff-cover (log: $LOG_DIR/diff-cover.log)"
    status=1
  fi
  if "$PY/coverage" report --include='src/agents/*' --fail-under=100 >"$LOG_DIR/agents-cov.log" 2>&1; then
    echo "PASS src/agents coverage"
  else
    echo "FAIL src/agents coverage (log: $LOG_DIR/agents-cov.log)"
    status=1
  fi
fi
echo "logs: $LOG_DIR"
exit "$status"
