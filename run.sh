#!/usr/bin/env bash
# Запуск ядра-дашборду (Етап 0).
set -e
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi

# Демо-дані (додаються лише якщо база порожня)
.venv/bin/python -m app.seed

echo "→ Відкрий http://127.0.0.1:8000"
.venv/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
