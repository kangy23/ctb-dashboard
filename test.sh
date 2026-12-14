#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
test -x .venv/bin/python || { echo './install.sh 를 먼저 실행하세요.' >&2; exit 1; }
command -v node >/dev/null || { echo '테스트에는 Node.js가 필요합니다.' >&2; exit 1; }
scratch="$(mktemp -d)"
trap 'rm -rf -- "$scratch"' EXIT
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-${XDG_CACHE_HOME:-$HOME/.cache}/ms-playwright}"
unset TMUX TMUX_PANE CODEX_HOME CLAUDE_CONFIG_DIR CTB_HISTORY_DIR CTB_PORTABLE_INDEX CTB_NEW_CONTINUE CTB_CLAUDE_USAGE CTB_HELP_LOGIN_SHELL CTB_CLAUDE_BIN CTB_CODEX_BIN CTB_CONTROL_SECRET CTB_FOCUS_SECRET
export HOME="$scratch/home" TMUX_TMPDIR="$scratch/tmux" CTB_STATE_DIR="$scratch/state"
export CTB_CONTROL_AUDIT_LOG="$scratch/audit.log"
mkdir -p "$HOME" "$TMUX_TMPDIR"
export GIT_AUTHOR_NAME="Dashboard Tester" GIT_AUTHOR_EMAIL="test@example.invalid"
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
.venv/bin/python -m pytest -q --tb=short "$@"
