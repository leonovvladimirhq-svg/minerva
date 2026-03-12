"""Генерация эмбеддингов — OpenAI API (лёгкий) или локальная модель (тяжёлый).

Провайдер выбирается через settings.embeddings_provider:
  - "openai"  → OpenAI Embeddings API (text-embedding-3-small/large)
  - "local"   → sentence-transformers (rubert-tiny2, требует torch)
"""
import logging
from typing import List

from backend.config import settings

logger = logging.getLogger("backend.embeddings")


class EmbeddingsGenerator:
    """Универсальный генератор эмбеддингов: OpenAI API или локальная модель."""

    def __init__(self):
        self.provider = settings.embeddings_provider
        self.model_name = settings.embeddings_model
        self._local_model = None
        self._openai_client = None

        if self.provider == "openai":
            self._init_openai()
        else:
            self._init_local()

    # ── OpenAI ────────────────────────────────────────────────────────

    def _init_openai(self):
        """Инициализирует клиент OpenAI для эмбеддингов."""
        from openai import OpenAI
        api_key = settings.openai_api_key
        if not api_key:
            raise RuntimeError(
                "embeddings_provider='openai', но openai_api_key не задан. "
                "Укажите OPENAI_API_KEY в .env"
            )
        self._openai_client = OpenAI(api_key=api_key)
        logger.info("Embeddings: OpenAI provider, model=%s", self.model_name)

    def _embed_openai(self, texts: List[str]) -> List[List[float]]:
        """Получает эмбеддинги через OpenAI API (батчами)."""
        # OpenAI поддерживает до 2048 текстов за раз
        all_embeddings = []
        batch_size = 512
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            # Очищаем пустые строки — API не принимает пустые
            batch = [t if t.strip() else " " for t in batch]
            response = self._openai_client.embeddings.create(
                input=batch,
                model=self.model_name,
            )
            batch_embeddings = [item.embedding for item in response.data]
            all_embeddings.extend(batch_embeddings)
        return all_embeddings

    # ── Local (sentence-transformers) ─────────────────────────────────

    def _init_local(self):
        """Загружает локальную модель sentence-transformers."""
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError:
            raise RuntimeError(
                "embeddings_provider='local', но sentence-transformers не установлен. "
                "Выполните: pip install sentence-transformers torch"
            )
        self._local_model = SentenceTransformer(
            self.model_name,
            device=settings.embeddings_device,
        )
        logger.info("Embeddings: local provider, model=%s, device=%s",
                     self.model_name, settings.embeddings_device)

    def _embed_local(self, texts: List[str]) -> List[List[float]]:
        """Получает эмбеддинги через локальную модель."""
        embeddings = self._local_model.encode(
            texts,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return embeddings.tolist()

    # ── Публичный интерфейс ───────────────────────────────────────────

    def generate_embeddings(self, texts: List[str]) -> List[List[float]]:
        """Генерирует эмбеддинги для списка текстов."""
        if self.provider == "openai":
            return self._embed_openai(texts)
        return self._embed_local(texts)

    def generate_embedding(self, text: str) -> List[float]:
        """Генерирует эмбеддинг для одного текста."""
        return self.generate_embeddings([text])[0]


# ── LangChain-совместимая обёртка для ChromaDB ─────────────────────────

class OpenAIEmbeddingsWrapper:
    """LangChain-совместимая обёртка для OpenAI Embeddings API.

    Реализует интерфейс, который ожидает LangChain Chroma:
      - embed_documents(texts) -> List[List[float]]
      - embed_query(text) -> List[float]
    """

    def __init__(self):
        from openai import OpenAI
        api_key = settings.openai_api_key
        if not api_key:
            raise RuntimeError(
                "OpenAI API key не задан. Укажите OPENAI_API_KEY в .env"
            )
        self._client = OpenAI(api_key=api_key)
        self.model = settings.embeddings_model
        logger.info("OpenAIEmbeddingsWrapper: model=%s", self.model)

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        """Эмбеддинги для списка документов (батчами)."""
        all_embeddings = []
        batch_size = 512
        for i in range(0, len(texts), batch_size):
            batch = [t if t.strip() else " " for t in texts[i : i + batch_size]]
            response = self._client.embeddings.create(
                input=batch,
                model=self.model,
            )
            all_embeddings.extend([item.embedding for item in response.data])
        return all_embeddings

    def embed_query(self, text: str) -> List[float]:
        """Эмбеддинг для одного поискового запроса."""
        text = text if text.strip() else " "
        response = self._client.embeddings.create(
            input=[text],
            model=self.model,
        )
        return response.data[0].embedding
