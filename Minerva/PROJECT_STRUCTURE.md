# Структура проекта PoC

```
hse_rag/
├── backend/                    # Backend приложение
│   ├── __init__.py
│   ├── config.py              # Конфигурация приложения
│   ├── main.py                 # FastAPI приложение (точка входа)
│   └── app/
│       ├── __init__.py
│       ├── auth.py             # Простая авторизация
│       ├── document_loader.py  # Загрузка и парсинг документов
│       ├── models.py           # Модели данных Pydantic
│       └── rag/
│           ├── __init__.py
│           ├── embeddings.py  # Генерация эмбеддингов
│           ├── llm_service.py  # Сервис для работы с LLM
│           └── pipeline.py    # RAG pipeline
│
├── frontend/                   # Frontend приложение
│   └── app.py                 # Streamlit веб-интерфейс
│
├── data/                      # Локальное хранилище документов
│   ├── op/                    # Образовательные программы
│   ├── up/                    # Учебные планы
│   └── pud/                   # Программы учебных дисциплин
│
├── vector_db/                  # Векторная БД (Chroma)
│
├── .env                        # Конфигурация (создать из .env.example)
├── .env.example               # Пример конфигурации
├── .gitignore                 # Git ignore правила
│
├── requirements.txt           # Python зависимости
├── README.md                  # Основная документация
├── QUICKSTART.md              # Быстрый старт
├── PROJECT_STRUCTURE.md       # Этот файл
│
├── run_backend.sh            # Скрипт запуска backend
└── run_frontend.sh            # Скрипт запуска frontend
```

## Основные компоненты

### Backend (FastAPI)

- **main.py** - Главный файл приложения с API endpoints
- **config.py** - Настройки из переменных окружения
- **document_loader.py** - Парсинг .docx, .pdf, .xlsx файлов
- **rag/pipeline.py** - RAG pipeline для поиска и генерации ответов
- **rag/llm_service.py** - Интеграция с LLM (Yandex GPT, GigaChat, Ollama)
- **rag/embeddings.py** - Генерация эмбеддингов через sentence-transformers
- **auth.py** - Простая HTTP Basic авторизация

### Frontend (Streamlit)

- **app.py** - Веб-интерфейс с чатом и загрузкой документов

### API Endpoints

- `GET /` - Корневой endpoint
- `GET /health` - Проверка здоровья системы
- `POST /api/documents/upload` - Загрузка документа
- `GET /api/documents` - Список загруженных документов
- `POST /api/chat` - Отправка сообщения и получение ответа
- `GET /api/index/status` - Статус индексации

## Поток данных

1. **Загрузка документа:**
   - Пользователь загружает файл через веб-интерфейс
   - Backend парсит файл (извлекает текст)
   - Текст разбивается на чанки
   - Чанки индексируются в векторную БД

2. **Запрос пользователя:**
   - Пользователь задает вопрос в чате
   - Backend выполняет векторный поиск по запросу
   - Найденные релевантные чанки передаются в LLM
   - LLM генерирует ответ на основе контекста
   - Ответ возвращается пользователю с указанием источников

## Технологии

- **Backend:** FastAPI, Python 3.11+
- **Frontend:** Streamlit
- **RAG:** LangChain, ChromaDB
- **Embeddings:** sentence-transformers (rubert-tiny2)
- **LLM:** Yandex GPT / GigaChat / Ollama
- **Document Parsing:** python-docx, pdfplumber, openpyxl
