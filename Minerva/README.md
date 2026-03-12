# HSE RAG PoC — Q&A система для методологов Школы коммуникаций

Прототип вопросно-ответной системы LLM + RAG для методологов Школы коммуникаций НИУ ВШЭ. Система реализует логику работы реальных методологов: выгрузка дисциплин, анализ учебных планов, поиск дублирования тем.

## Возможности

### Типы вопросов (логика методологов)

| Тип | Описание | Пример |
|-----|----------|--------|
| **Q5** | Список всех дисциплин программы | «Выгрузи все дисциплины РИСО» |
| **Q9** | Дисциплины, изученные к курсу/модулю | «Какие дисциплины изучены к 3 курсу РИСО?» |
| **Q12** | Поиск дублирования тем | «Проверь дублирование тем Перфоманс маркетинг РИСО» |
| **Q13** | Детальный анализ дублирования (+ аннотации, ПРО) | «Детальный анализ дублирования Основы маркетинга РИСО» |
| **General** | Произвольные вопросы по документам | «Какие элементы контроля у Копирайтинга?» |

### Технические возможности

- **Side-by-side comparison** — параллельное сравнение Ollama и OpenAI GPT-5.2
- **Hybrid search** — BM25 + Dense embeddings с Reciprocal Rank Fusion
- **Domain-aware chunking** — разбиение ПУД по разделам (аннотация, темы, оценивание, ПРО)
- **Structured store** — SQLite с 389 дисциплинами, 189 компетенциями, 1744 связями
- **Парсинг таблиц УП** — извлечение структуры из PDF через pdfplumber
- **Duplication detector** — поиск пересечений тем через embedding cosine similarity
- **Agentic RAG** — multi-step reasoning с переформулировкой запросов
- **Question classifier** — автоматическая маршрутизация Q5/Q9/Q12/Q13/general

## Стек

| Компонент | Технология |
|-----------|------------|
| Backend | FastAPI (Python 3.13) |
| Frontend | Streamlit |
| Vector DB | ChromaDB (persistent) |
| Embeddings | intfloat/multilingual-e5-large (1024d) |
| LLM (локальная) | Ollama — qwen3:30b-a3b (MoE, 3B active) |
| LLM (облачная) | OpenAI GPT-5.2 |
| Structured store | SQLite |
| PDF parsing | pdfplumber |

## Быстрый старт

### 1. Установка

```bash
cd poc
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 2. Ollama

```bash
brew install ollama
ollama serve                    # в отдельном терминале
ollama pull qwen3:30b-a3b      # ~18 GB, требует 32 GB RAM
```

### 3. Настройка

Создайте `.env` на основе `.env.example`:

```env
LLM_MODEL=qwen3:30b-a3b
OLLAMA_NUM_CTX=16384
OPENAI_API_KEY=sk-...          # для side-by-side режима
OPENAI_MODEL=gpt-5.2
COMPARISON_MODE=true
EMBEDDINGS_MODEL=intfloat/multilingual-e5-large
AUTH_USERNAME=admin
AUTH_PASSWORD=admin123
```

### 4. Запуск

```bash
# Терминал 1 — Backend
source venv/bin/activate
python -m backend.main

# Терминал 2 — Frontend
source venv/bin/activate
streamlit run frontend/app.py --server.port 8501
```

Или одной командой: `./start_all.sh`

### 5. Загрузка документов

Откройте http://localhost:8501, войдите (`admin`/`admin123`), загрузите документы через интерфейс.

Для наполнения structured store из УП:
```bash
python populate_structured.py
```

## Структура проекта

```
poc/
├── backend/
│   ├── app/
│   │   ├── auth.py                    # HTTP Basic Auth
│   │   ├── document_loader.py         # Парсинг документов + parse_up_table()
│   │   ├── models.py                  # Pydantic-модели
│   │   ├── structured_store.py        # SQLite store (дисциплины, компетенции)
│   │   └── rag/
│   │       ├── pipeline.py            # RAG pipeline (hybrid search, ChromaDB)
│   │       ├── llm_service.py         # Ollama + OpenAI (side-by-side)
│   │       ├── question_classifier.py # Классификатор Q5/Q9/Q12/Q13
│   │       ├── duplication_detector.py# Детектор дублирования тем
│   │       ├── agent.py              # Agentic RAG (multi-step)
│   │       └── embeddings.py         # Embedding utilities
│   ├── config.py                      # Settings (pydantic-settings)
│   └── main.py                        # FastAPI app + /api/chat endpoint
├── frontend/
│   └── app.py                         # Streamlit UI (side-by-side comparison)
├── data/                              # Документы (ОП, УП, ПУД) — не в git
│   ├── op/                            # Образовательные программы
│   ├── up/                            # Учебные планы (PDF)
│   └── pud/                           # Программы учебных дисциплин
├── populate_structured.py             # Скрипт заполнения SQLite из УП PDF
├── requirements.txt
├── .env.example
└── start_all.sh
```

## Данные

Система работает с 21 документом (7 программ x 3 типа):

| Программа | Уровень | Дисциплин |
|-----------|---------|-----------|
| РИСО | бакалавриат | 127 |
| ГЦК | бакалавриат | 63 |
| СПК | бакалавриат | 72 |
| ИК | магистратура | 63 |
| КвГСиНКО | магистратура | 29 |
| УСК | магистратура | 18 |
| ЦКиПА | магистратура | 29 |

## Производительность (MacBook M2 Max 32 GB)

| Запрос | qwen3:30b-a3b | GPT-5.2 |
|--------|---------------|---------|
| Q5 (72 дисциплины) | ~87с | ~11с |
| Q9 (35 дисциплин) | ~57с | ~7с |
| Q12 (дублирование) | ~63с | ~9с |
| Q13 (детальный анализ) | ~98с | ~27с |

## Следующие шаги

После тестирования с методологами — сбор обратной связи и доработка перед MVP.
