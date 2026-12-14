#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
for program in python3 tmux git; do
  command -v "$program" >/dev/null || { printf '먼저 %s 설치가 필요합니다.\n' "$program" >&2; exit 1; }
done
if ! command -v pdfinfo >/dev/null || ! command -v pdftoppm >/dev/null; then
  echo 'PDF 미리보기를 사용하려면 poppler-utils를 설치해 주세요.' >&2
fi
python3 -c 'import sys; assert sys.version_info >= (3, 10), "Python 3.10 이상이 필요합니다."'
if [[ ! -x .venv/bin/python ]]; then python3 -m venv .venv; fi
.venv/bin/python -m pip install --disable-pip-version-check -q -e .
.venv/bin/python - <<'PY'
from pathlib import Path
import secrets
path=Path(".env")
if path.is_symlink():
    raise SystemExit(".env의 실제 파일 위치를 확인해 주세요.")
if not path.exists():
    with path.open("x") as f:
        f.write("CTB_CONTROL_SECRET="+secrets.token_urlsafe(36)+"\n")
elif "CTB_CONTROL_SECRET=" not in path.read_text():
    raise SystemExit("기존 .env 파일에 CTB_CONTROL_SECRET 값을 설정하세요.")
path.chmod(0o600)
PY
printf '%s\n' '설치가 완료됐습니다. ./start.sh 로 실행하세요.' '첫 제어 요청에는 .env의 CTB_CONTROL_SECRET 값이 필요합니다.'
