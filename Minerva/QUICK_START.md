# 🚀 Быстрый запуск системы

## Простой способ (рекомендуется)

Запустите один скрипт, который запустит всё:

```bash
cd /Users/itaraskin/hse_rag/poc
./start_all.sh
```

Скрипт автоматически:
1. ✅ Проверит и запустит Ollama
2. ✅ Проверит и загрузит модель tinyllama
3. ✅ Запустит Backend на порту 8000
4. ✅ Запустит Frontend на порту 8501

После запуска откройте в браузере:
```
http://localhost:8501
```

**Учетные данные:**
- Username: `admin`
- Password: `admin123`

## Ручной запуск (если нужен контроль)

### Терминал 1: Ollama
```bash
ollama serve
```

### Терминал 2: Загрузка модели
```bash
ollama pull tinyllama
```

### Терминал 3: Backend
```bash
cd /Users/itaraskin/hse_rag/poc
./run_backend.sh
```

### Терминал 4: Frontend
```bash
cd /Users/itaraskin/hse_rag/poc
./run_frontend.sh
```

## Проверка статуса

```bash
# Проверить Ollama
curl http://localhost:11434/api/tags

# Проверить Backend
curl http://localhost:8000/health

# Проверить процессы
ps aux | grep -E "uvicorn|streamlit|ollama" | grep -v grep
```

## Остановка системы

Нажмите `Ctrl+C` в терминале, где запущен скрипт, или:

```bash
pkill -f "uvicorn|streamlit|ollama"
```

## Решение проблем

### "Ollama не установлен"
```bash
brew install ollama
```

### "Зависимости не установлены"
```bash
cd /Users/itaraskin/hse_rag/poc
pip3 install -r requirements.txt
```

### "Порт занят"
```bash
# Освободить порт 8000
lsof -ti:8000 | xargs kill -9

# Освободить порт 8501
lsof -ti:8501 | xargs kill -9
```

Подробнее см. `START_SYSTEM.md`
