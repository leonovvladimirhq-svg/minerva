# Быстрый старт с Ollama (локальная LLM)

## Шаг 1: Установка Ollama

```bash
# Через Homebrew (рекомендуется для Mac)
brew install ollama

# Или скачайте установщик с https://ollama.ai
```

## Шаг 2: Запуск Ollama

```bash
ollama serve
```

Оставьте этот терминал открытым. Ollama будет работать на `http://localhost:11434`

## Шаг 3: Загрузка компактной модели

В новом терминале выполните одну из команд:

**Для самого быстрого старта (TinyLlama ~700MB):**
```bash
ollama pull tinyllama
```

**Для лучшего баланса качества/скорости (Phi-2 ~1.6GB):**
```bash
ollama pull phi
```

**Для хорошего качества (Gemma 2B ~1.4GB):**
```bash
ollama pull gemma:2b
```

## Шаг 4: Настройка проекта

Создайте файл `.env` в корне проекта:

```env
LLM_PROVIDER=ollama
LLM_MODEL=tinyllama
AUTH_USERNAME=admin
AUTH_PASSWORD=admin123
```

**Примечание:** Если выбрали другую модель, измените `LLM_MODEL` на `phi` или `gemma:2b`

## Шаг 5: Запуск системы

**Терминал 1 - Backend:**
```bash
./run_backend.sh
```

**Терминал 2 - Frontend:**
```bash
./run_frontend.sh
```

**Терминал 3 - Ollama (если еще не запущен):**
```bash
ollama serve
```

## Шаг 6: Проверка

1. Откройте `http://localhost:8501` в браузере
2. Войдите: `admin` / `admin123`
3. Загрузите тестовый документ
4. Задайте вопрос

## Проверка работы Ollama

```bash
# Проверить, что Ollama работает
curl http://localhost:11434/api/tags

# Протестировать модель
ollama run tinyllama "Привет, как дела?"

# Список загруженных моделей
ollama list
```

## Рекомендации моделей для MacBook Pro M2 Max

| Модель | Размер | Память | Скорость | Качество | Команда |
|--------|--------|--------|----------|----------|---------|
| **TinyLlama** | ~700MB | 1-2GB | ⭐⭐⭐⭐⭐ | ⭐⭐ | `ollama pull tinyllama` |
| **Phi-2** | ~1.6GB | 2-3GB | ⭐⭐⭐⭐ | ⭐⭐⭐ | `ollama pull phi` |
| **Gemma 2B** | ~1.4GB | 2-3GB | ⭐⭐⭐⭐ | ⭐⭐⭐ | `ollama pull gemma:2b` |
| **Llama 3.2 3B** | ~2.0GB | 3-4GB | ⭐⭐⭐ | ⭐⭐⭐⭐ | `ollama pull llama3.2:3b` |
| **Mistral 7B** | ~4.1GB | 5-6GB | ⭐⭐ | ⭐⭐⭐⭐⭐ | `ollama pull mistral` |

**Для PoC рекомендуется начать с TinyLlama** - самый быстрый и компактный вариант.

## Устранение проблем

### Ollama не запускается
```bash
# Проверьте процесс
ps aux | grep ollama

# Перезапустите
pkill ollama
ollama serve
```

### Модель не найдена
```bash
# Проверьте список моделей
ollama list

# Загрузите модель заново
ollama pull tinyllama
```

### Медленная работа
- Используйте более компактную модель (TinyLlama)
- Закройте другие приложения
- Убедитесь, что Ollama использует Metal (автоматически на Apple Silicon)

Подробнее см. `OLLAMA_SETUP.md`
