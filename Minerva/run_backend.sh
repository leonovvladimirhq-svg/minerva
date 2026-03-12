#!/bin/bash
# Скрипт для запуска backend

cd "$(dirname "$0")"

# Активация виртуального окружения если существует
if [ -d "venv" ]; then
    source venv/bin/activate
fi

export PYTHONPATH="${PYTHONPATH}:$(pwd)"

python -m uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
