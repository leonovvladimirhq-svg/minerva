# Инструкция по запуску системы

## Проблема: Backend и Frontend не запущены

Если вы видите ошибку "Safari Can't Connect to the Server" для `localhost:8501`, это означает, что система не запущена.

## Пошаговая инструкция запуска

### Шаг 1: Установка зависимостей (если еще не установлены)

```bash
cd /Users/itaraskin/hse_rag/poc
pip3 install -r requirements.txt
```

### Шаг 2: Настройка окружения

```bash
cd /Users/itaraskin/hse_rag/poc
cp .env.example .env
# Отредактируйте .env при необходимости
```

### Шаг 3: Запуск Ollama (Терминал 1)

```bash
# Проверьте, установлен ли Ollama
which ollama || echo "Ollama не установлен. Установите: brew install ollama"

# Запустите Ollama
ollama serve
```

Оставьте этот терминал открытым. Ollama будет работать на `http://localhost:11434`

### Шаг 4: Загрузка модели (Терминал 2)

Откройте новый терминал:

```bash
# Загрузите компактную модель
ollama pull tinyllama

# Проверьте, что модель загружена
ollama list
```

### Шаг 5: Запуск Backend (Терминал 3)

Откройте новый терминал:

```bash
cd /Users/itaraskin/hse_rag/poc
./run_backend.sh
```

Вы должны увидеть:
```
INFO:     Uvicorn running on http://0.0.0.0:8000
INFO:     Application startup complete.
```

### Шаг 6: Запуск Frontend (Терминал 4)

Откройте новый терминал:

```bash
cd /Users/itaraskin/hse_rag/poc
./run_frontend.sh
```

Вы должны увидеть:
```
You can now view your Streamlit app in your browser.
Local URL: http://localhost:8501
```

### Шаг 7: Открыть в браузере

Откройте Safari или другой браузер и перейдите на:
```
http://localhost:8501
```

## Быстрая проверка статуса

Выполните в терминале:

```bash
# Проверить Ollama
curl http://localhost:11434/api/tags

# Проверить Backend
curl http://localhost:8000/health

# Проверить процессы
ps aux | grep -E "uvicorn|streamlit|ollama" | grep -v grep
```

## Решение проблем

### Проблема: "Backend не запущен"

**Решение:**
1. Убедитесь, что вы в папке `poc`
2. Проверьте, что зависимости установлены: `pip3 list | grep fastapi`
3. Запустите backend: `./run_backend.sh`
4. Проверьте логи на наличие ошибок

### Проблема: "Ollama не запущен"

**Решение:**
1. Установите Ollama: `brew install ollama`
2. Запустите: `ollama serve`
3. Проверьте: `curl http://localhost:11434/api/tags`

### Проблема: "Модель не найдена"

**Решение:**
```bash
ollama pull tinyllama
ollama list  # Проверьте список моделей
```

### Проблема: "Порт уже занят"

**Решение:**
```bash
# Найти процесс на порту 8000
lsof -ti:8000 | xargs kill -9

# Найти процесс на порту 8501
lsof -ti:8501 | xargs kill -9
```

## Альтернативный способ запуска (все в одном скрипте)

Создайте файл `start_all.sh`:

```bash
#!/bin/bash
cd "$(dirname "$0")"

# Запуск Ollama в фоне
ollama serve &
OLLAMA_PID=$!

# Ждем запуска Ollama
sleep 2

# Запуск Backend в фоне
export PYTHONPATH="${PYTHONPATH}:$(pwd)"
python3 -m uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000 &
BACKEND_PID=$!

# Ждем запуска Backend
sleep 3

# Запуск Frontend
export BACKEND_URL="http://localhost:8000"
export AUTH_USERNAME="admin"
export AUTH_PASSWORD="admin123"
streamlit run frontend/app.py --server.port 8501 --server.address 0.0.0.0

# При завершении убить процессы
trap "kill $OLLAMA_PID $BACKEND_PID" EXIT
```

Затем запустите:
```bash
chmod +x start_all.sh
./start_all.sh
```

## Порядок остановки системы

1. Нажмите `Ctrl+C` в терминале с frontend
2. Нажмите `Ctrl+C` в терминале с backend
3. Нажмите `Ctrl+C` в терминале с Ollama

Или используйте:
```bash
pkill -f "uvicorn|streamlit|ollama"
```
