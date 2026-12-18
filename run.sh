#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
  echo "[Maru Note] 가상환경(.venv)을 생성하고 패키지를 설치합니다..."
  python3 -m venv .venv
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r requirements.txt
elif ! .venv/bin/python -c "import PySide6, PySide6.QtSvg, PySide6.QtNetwork, markdown, bs4, pymupdf, docx" >/dev/null 2>&1; then
  echo "[Maru Note] 필요한 패키지를 설치/업데이트합니다..."
  .venv/bin/python -m pip install -r requirements.txt
fi

exec .venv/bin/python main.py "$@"
