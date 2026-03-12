# ── Лёгкий образ для HSE RAG System (без torch/sentence-transformers) ──
# Используем slim-образ Python (~50 МБ вместо ~900 МБ у полного)
FROM python:3.11-slim

# Отключаем буферизацию Python (логи сразу в stdout)
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Системные зависимости (минимум для pdfplumber и сборки пакетов)
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        build-essential \
        && \
    rm -rf /var/lib/apt/lists/*

# Копируем и устанавливаем зависимости отдельным слоем (кэш Docker)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Копируем код приложения
COPY backend/ ./backend/
COPY frontend/ ./frontend/
COPY data/ ./data/

# Порты: 8000 — бэкенд, 8501 — фронтенд
EXPOSE 8000 8501

# Точка входа — через docker-compose (разные команды для backend и frontend)
CMD ["python", "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
