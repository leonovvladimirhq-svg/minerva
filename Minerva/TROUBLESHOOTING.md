# Решение проблем с запуском

## Проблема: localhost:8501 не открывается

### Симптомы
- Safari показывает "Can't Connect to the Server"
- Процесс streamlit запущен, но порт 8501 не слушается

### Решение 1: Перезапуск Frontend

```bash
cd /Users/itaraskin/hse_rag/poc

# Остановить все процессы
pkill -f streamlit

# Запустить frontend заново
source venv/bin/activate
export BACKEND_URL="http://localhost:8000"
export AUTH_USERNAME="admin"
export AUTH_PASSWORD="admin123"
streamlit run frontend/app.py --server.port 8501 --server.address 0.0.0.0
```

### Решение 2: Проверка портов

```bash
# Проверить, что порты свободны
lsof -ti:8501 | xargs kill -9
lsof -ti:8000 | xargs kill -9

# Перезапустить всю систему
./start_all.sh
```

### Решение 3: Проверка логов

```bash
# Проверить логи backend
cd /Users/itaraskin/hse_rag/poc
cat backend.log | tail -50

# Проверить ошибки streamlit в терминале, где он запущен
```

### Решение 4: Ручной запуск всех компонентов

**Терминал 1: Ollama**
```bash
ollama serve
```

**Терминал 2: Backend**
```bash
cd /Users/itaraskin/hse_rag/poc
source venv/bin/activate
export PYTHONPATH="${PYTHONPATH}:$(pwd)"
python -m uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
```

**Терминал 3: Frontend**
```bash
cd /Users/itaraskin/hse_rag/poc
source venv/bin/activate
export BACKEND_URL="http://localhost:8000"
export AUTH_USERNAME="admin"
export AUTH_PASSWORD="admin123"
streamlit run frontend/app.py --server.port 8501 --server.address 0.0.0.0
```

### Решение 5: Проверка зависимостей

```bash
cd /Users/itaraskin/hse_rag/poc
source venv/bin/activate

# Проверить установку streamlit
python -c "import streamlit; print(streamlit.__version__)"

# Переустановить streamlit если нужно
pip install --upgrade streamlit
```

## Типичные проблемы

### Проблема: "Address already in use"
**Решение:**
```bash
lsof -ti:8501 | xargs kill -9
lsof -ti:8000 | xargs kill -9
```

### Проблема: "ModuleNotFoundError"
**Решение:**
```bash
cd /Users/itaraskin/hse_rag/poc
source venv/bin/activate
pip install -r requirements.txt
```

### Проблема: Backend не отвечает
**Решение:**
```bash
# Проверить backend
curl http://localhost:8000/health

# Если не отвечает, перезапустить
cd /Users/itaraskin/hse_rag/poc
source venv/bin/activate
./run_backend.sh
```

### Проблема: Ollama не запущен
**Решение:**
```bash
# Проверить Ollama
curl http://localhost:11434/api/tags

# Если не отвечает
ollama serve
```

## Быстрая диагностика

```bash
# Проверить все компоненты
echo "=== Проверка Ollama ==="
curl -s http://localhost:11434/api/tags > /dev/null && echo "✅ Ollama работает" || echo "❌ Ollama не работает"

echo "=== Проверка Backend ==="
curl -s http://localhost:8000/health > /dev/null && echo "✅ Backend работает" || echo "❌ Backend не работает"

echo "=== Проверка Frontend ==="
curl -s http://localhost:8501 > /dev/null && echo "✅ Frontend работает" || echo "❌ Frontend не работает"

echo "=== Проверка процессов ==="
ps aux | grep -E "uvicorn|streamlit|ollama" | grep -v grep
```

## Полный перезапуск

```bash
cd /Users/itaraskin/hse_rag/poc

# Остановить все
pkill -f "uvicorn|streamlit|ollama"

# Подождать
sleep 2

# Запустить заново
./start_all.sh
```
