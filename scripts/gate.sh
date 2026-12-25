#!/usr/bin/env bash
# Quality gate as parallel jobs. Each job has a time limit and its own log.
# Usage: scripts/gate.sh [--no-docker]
# The Docker job runs the whole suite in parallel (docker/docker-compose.parallel.yml).
# Set TEST_WORKERS and TEST_CPUS to match the machine (defaults: 6).
# Exit 0 only when every job passes and the Docker stack is removed.
# Logs: $GATE_LOG_DIR (default: a new temp dir).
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

declare -A PIDS
status=0

# Stop every job (its whole process group), wait for it, then remove the stack.
# A failed removal makes the gate fail and prints the recovery command.
cleanup() {
  local code=$?
  trap - EXIT INT TERM
  for pid in "${PIDS[@]}"; do kill -TERM -- "-$pid" 2>/dev/null; done
  wait 2>/dev/null
  if [ "$WITH_DOCKER" = 1 ] && ! "${DC[@]}" down -v --remove-orphans >/dev/null 2>&1; then
    echo "FAIL cleanup: the stack may still run. Remove it with:" >&2
    echo "  ${DC[*]} down -v --remove-orphans" >&2
    [ "$code" = 0 ] && code=1
  fi
  exit "$code"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

start() { # name, time limit in seconds, command...
  local name=$1 limit=$2
  shift 2
  setsid timeout "$limit" "$@" >"$LOG_DIR/$name.log" 2>&1 &
  PIDS[$name]=$!
}

start lint 300 bash -c "$PY/ruff check . && $PY/ruff format --check . && $PY/pyright && $PY/bandit -q -r src/ scripts/ -c pyproject.toml"
start lock 120 uv lock --check
# Audit the locked versions (as CI does), not the local environment: it can be out of date.
# CVE-2026-137940 (pillow): no patched release yet. ci.yml has the full reason. Remove the ignore
# here, in ci.yml and in .claude/quality-gates.json together.
start audit 300 bash -c "uv export --locked --extra dev --no-emit-project -o $LOG_DIR/audit-requirements.txt >/dev/null && $PY/pip-audit -r $LOG_DIR/audit-requirements.txt --no-deps --disable-pip --ignore-vuln CVE-2026-137940"
start unit 900 bash -c "PYTHONPATH=src $PY/pytest -m 'not integration' -n auto --cov --cov-branch --cov-report=xml -q tests"
if [ "$WITH_DOCKER" = 1 ]; then
  DCQ="$(printf '%q ' "${DC[@]}")"
  start docker 1200 bash -c "$DCQ build test && $DCQ run --rm test"
fi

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
