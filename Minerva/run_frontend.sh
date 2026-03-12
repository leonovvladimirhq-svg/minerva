#!/bin/bash
# Скрипт для запуска frontend

cd "$(dirname "$0")"

# Активация виртуального окружения если существует
if [ -d "venv" ]; then
    source venv/bin/activate
fi

export BACKEND_URL="${BACKEND_URL:-http://localhost:8000}"
export AUTH_USERNAME="${AUTH_USERNAME:-admin}"
export AUTH_PASSWORD="${AUTH_PASSWORD:-admin123}"
export STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

streamlit run frontend/app.py --server.port 8501 --server.address 0.0.0.0 --server.headless=true
