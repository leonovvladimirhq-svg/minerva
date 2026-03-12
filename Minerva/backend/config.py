"""Конфигурация приложения"""
import os
import logging
from pydantic_settings import BaseSettings
from typing import Literal


def setup_logging(level: str = None):
    """Настройка логирования в консоль в реальном времени (для отладки PoC)."""
    lvl = (level or os.getenv("LOG_LEVEL", "INFO")).upper()
    log_level = getattr(logging, lvl, logging.INFO)
    fmt = "%(asctime)s | %(levelname)-5s | %(name)s | %(message)s"
    date_fmt = "%H:%M:%S"
    logging.basicConfig(
        level=log_level,
        format=fmt,
        datefmt=date_fmt,
        handlers=[logging.StreamHandler()],
        force=True,
    )
    logging.getLogger("backend").setLevel(log_level)
    return logging.getLogger("backend")


class Settings(BaseSettings):
    """Настройки приложения"""
    
    # LLM Configuration
    llm_provider: Literal["yandex_gpt", "gigachat", "ollama", "openai"] = "ollama"
    llm_api_key: str = ""
    llm_model: str = "llama3.1:8b"  # Llama 8B через Ollama (ollama pull llama3.1:8b)
    llm_base_url: str = "https://llm.api.cloud.yandex.net/foundationModels/v1/completion"
    ollama_base_url: str = "http://localhost:11434"  # URL для Ollama (можно изменить в .env)
    ollama_num_ctx: int = 16384  # Контекстное окно Ollama (дефолт Ollama=2048, недостаточно для Q5/Q9/Q12)

    # OpenAI Configuration
    openai_api_key: str = ""
    openai_model: str = "gpt-5.2"
    openai_assistant_id: str = ""  # Кэш ID ассистента (чтобы не пересоздавать при рестарте)
    
    # Embeddings Configuration
    embeddings_provider: Literal["openai", "local"] = "openai"  # openai = API (лёгкий), local = rubert-tiny2 (тяжёлый)
    embeddings_model: str = "text-embedding-3-small"  # OpenAI: text-embedding-3-small/large; Local: cointegrated/rubert-tiny2
    embeddings_device: str = "cpu"  # Только для local провайдера
    
    # Vector Database
    vector_db_path: str = "./vector_db"
    vector_db_collection: str = "hse_documents"
    # RAG: макс. расстояние (Chroma L2) для чанка — выше = отбрасываем (меньше релевантности)
    rag_relevance_max_distance: float = 1.4
    
    # Authentication
    auth_username: str = "admin"
    auth_password: str = "admin123"
    
    # Server Configuration
    backend_port: int = 8000
    log_level: str = "INFO"  # DEBUG для отладки PoC
    
    # Document Storage
    data_dir: str = "./data"
    
    # Agentic RAG
    agentic_rag_enabled: bool = False  # Включить агентский RAG (рекомендуется с ollama)
    agent_max_steps: int = 5  # Максимум шагов цикла агента
    agent_model: str = ""  # Модель для агента; пусто = использовать llm_model

    # Comparison mode: side-by-side Ollama vs OpenAI
    comparison_mode: bool = False
    
    class Config:
        env_file = ".env"
        case_sensitive = False


settings = Settings()
