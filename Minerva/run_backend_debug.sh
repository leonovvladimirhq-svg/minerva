#!/bin/bash
# Запуск backend с логами в реальном времени (для отладки PoC).
# Уровень: LOG_LEVEL=DEBUG — максимум деталей; INFO — по умолчанию.

cd "$(dirname "$0")"
[ -d "venv" ] && source venv/bin/activate
export PYTHONPATH="${PYTHONPATH}:$(pwd)"
export LOG_LEVEL="${LOG_LEVEL:-DEBUG}"
echo "Логи в реальном времени (LOG_LEVEL=$LOG_LEVEL). Остановка: Ctrl+C"
python -m uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
