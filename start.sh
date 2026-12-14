#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
if [[ ! -x .venv/bin/python || ! -s .env ]]; then
  echo './install.sh 를 먼저 실행하세요.' >&2
  exit 1
fi
unset PYTHONPATH
export CTB_DASHBOARD_SOURCE="$PWD"
export PATH="$PWD/.venv/bin:$PATH"
exec .venv/bin/python tools/start.py
