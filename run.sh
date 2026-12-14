#!/usr/bin/env bash
# NEON DEPTHS — one command to play.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x .venv/bin/python ]; then
  echo "First run: creating virtual environment..."
  if command -v uv >/dev/null 2>&1; then
    uv venv .venv >/dev/null
    uv pip install --python .venv/bin/python "textual>=5.0" >/dev/null
  else
    python3 -m venv .venv
    .venv/bin/pip install --quiet --upgrade pip
    .venv/bin/pip install --quiet "textual>=5.0"
  fi
  echo "Ready."
fi

exec .venv/bin/python -m game "$@"
