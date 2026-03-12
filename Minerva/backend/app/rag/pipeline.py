"""RAG Pipeline с гибридным поиском (H1: метаданные, H4: доменный чанкинг, H7: BM25+dense RRF)"""
import logging
import re
import math
from typing import List, Dict, Any, Optional
from collections import defaultdict

try:
    from langchain_community.vectorstores import Chroma
    from langchain_text_splitters import RecursiveCharacterTextSplitter
    from langchain_core.documents import Document
except ImportError:
    try:
        from langchain_community.vectorstores import Chroma
        from langchain.text_splitter import RecursiveCharacterTextSplitter
        from langchain_core.documents import Document
    except ImportError:
        from langchain.vectorstores import Chroma
        from langchain.text_splitter import RecursiveCharacterTextSplitter
        from langchain.schema import Document

from backend.config import settings
import uuid

logger = logging.getLogger("backend.rag.pipeline")


def _create_embeddings():
    """Создаёт embedding function в зависимости от провайдера в настройках.

    - openai → OpenAIEmbeddingsWrapper (лёгкий, без torch)
    - local  → HuggingFaceEmbeddings (тяжёлый, требует torch + sentence-transformers)
    """
    if settings.embeddings_provider == "openai":
        from backend.app.rag.embeddings import OpenAIEmbeddingsWrapper
        return OpenAIEmbeddingsWrapper()
    else:
        try:
            from langchain_community.embeddings import HuggingFaceEmbeddings
        except ImportError:
            from langchain.embeddings import HuggingFaceEmbeddings
        return HuggingFaceEmbeddings(
            model_name=settings.embeddings_model,
            model_kwargs={'device': settings.embeddings_device},
        )


# Названия программ — для расширения запроса и фильтрации
PROGRAM_NAMES = ("РИСО", "ГЦК", "СПК", "ИК", "КвГСиНКО", "УСК", "ЦКиПА")


def _detect_program_in_query(query: str) -> Optional[str]:
    """Определяет название программы, упомянутой в запросе."""
    q = query.lower()
    for name in PROGRAM_NAMES:
        if name.lower() in q:
            return name
    return None


def _expand_query_for_program(query: str) -> str:
    """Если в вопросе упомянута программа — добавляем её к запросу."""
    q = query.strip()
    for name in PROGRAM_NAMES:
        if name.lower() in q.lower():
            return f"{q} {name}"
    return q


# ── H7: BM25 индекс для гибридного поиска ─────────────────────────

class SimpleBM25:
    """Простая реализация BM25 без внешних зависимостей."""

    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.corpus = []          # [(doc_id, text, metadata), ...]
        self.doc_lens = []
        self.avgdl = 0.0
        self.idf = {}             # term -> idf
        self.tf = []              # doc_index -> {term: freq}
        self.N = 0

    def _tokenize(self, text: str) -> List[str]:
        """Простая токенизация: lowercase, split по не-алфавитным символам."""
        return [t for t in re.split(r'[^а-яёa-z0-9]+', text.lower()) if len(t) > 2]

    def add_documents(self, docs: List[Dict[str, Any]]):
        """Добавляет документы в BM25-индекс."""
        for doc in docs:
            text = doc.get("text", doc.get("page_content", ""))
            tokens = self._tokenize(text)
            self.corpus.append(doc)
            self.doc_lens.append(len(tokens))
            tf = defaultdict(int)
            for t in tokens:
                tf[t] += 1
            self.tf.append(dict(tf))

        self.N = len(self.corpus)
        self.avgdl = sum(self.doc_lens) / self.N if self.N > 0 else 1.0

        # Пересчитываем IDF
        df = defaultdict(int)
        for tf_doc in self.tf:
            for term in tf_doc:
                df[term] += 1
        self.idf = {
            term: math.log((self.N - freq + 0.5) / (freq + 0.5) + 1)
            for term, freq in df.items()
        }

    def search(self, query: str, k: int = 10) -> List[Dict[str, Any]]:
        """Возвращает top-k документов по BM25 score."""
        if not self.corpus:
            return []
        tokens = self._tokenize(query)
        scores = []
        for i in range(self.N):
            score = 0.0
            dl = self.doc_lens[i]
            for t in tokens:
                if t not in self.tf[i]:
                    continue
                tf_val = self.tf[i][t]
                idf_val = self.idf.get(t, 0.0)
                numerator = tf_val * (self.k1 + 1)
                denominator = tf_val + self.k1 * (1 - self.b + self.b * dl / self.avgdl)
                score += idf_val * numerator / denominator
            if score > 0:
                scores.append((i, score))

        scores.sort(key=lambda x: x[1], reverse=True)
        results = []
        for idx, score in scores[:k]:
            doc = self.corpus[idx].copy()
            doc["bm25_score"] = score
            results.append(doc)
        return results

    def clear(self):
        """Очищает индекс."""
        self.corpus.clear()
        self.doc_lens.clear()
        self.tf.clear()
        self.idf.clear()
        self.N = 0
        self.avgdl = 0.0


class RAGPipeline:
    """RAG Pipeline с гибридным поиском и фильтрацией по метаданным."""

    def __init__(self):
        self.vector_store = None
        self.text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=1200,
            chunk_overlap=200,
            length_function=len,
        )
        # H7: BM25 индекс
        self.bm25_index = SimpleBM25()
        self._init_vector_store()

    def _init_vector_store(self):
        """Инициализирует векторное хранилище."""
        import os
        import shutil
        try:
            embeddings = _create_embeddings()

            if os.path.exists(settings.vector_db_path):
                try:
                    self.vector_store = Chroma(
                        collection_name=settings.vector_db_collection,
                        embedding_function=embeddings,
                        persist_directory=settings.vector_db_path,
                    )
                    _ = self.vector_store.get()
                except Exception:
                    logger.warning("Коллекция повреждена, удаляем и создаем заново")
                    shutil.rmtree(settings.vector_db_path)
                    self.vector_store = Chroma(
                        collection_name=settings.vector_db_collection,
                        embedding_function=embeddings,
                        persist_directory=settings.vector_db_path,
                    )
            else:
                self.vector_store = Chroma(
                    collection_name=settings.vector_db_collection,
                    embedding_function=embeddings,
                    persist_directory=settings.vector_db_path,
                )
        except Exception as e:
            raise RuntimeError(f"Не удалось инициализировать векторное хранилище: {e}")

    def index_document(self, doc_id: str, text: str, metadata: Dict[str, Any],
                       domain_chunks: List[Dict[str, Any]] = None) -> None:
        """
        Индексирует документ в векторной БД и BM25-индексе.

        Args:
            doc_id: ID документа
            text: Текст документа (fallback)
            metadata: Метаданные документа
            domain_chunks: H4 — доменные чанки (для ПУД)
        """
        # Удаляем старые чанки
        self.delete_document(doc_id)

        documents = []

        if domain_chunks:
            # H4: Используем доменные чанки с discipline_name и section_type
            for i, dc in enumerate(domain_chunks):
                chunk_meta = {
                    **metadata,
                    "doc_id": doc_id,
                    "chunk_index": i,
                    "total_chunks": len(domain_chunks),
                }
                # Добавляем доменные метаданные
                if dc.get("discipline_name"):
                    chunk_meta["discipline_name"] = dc["discipline_name"]
                if dc.get("section_type"):
                    chunk_meta["section_type"] = dc["section_type"]

                documents.append(Document(
                    page_content=dc["text"],
                    metadata=chunk_meta,
                ))
        else:
            # Стандартный чанкинг
            chunks = self.text_splitter.split_text(text)
            for i, chunk in enumerate(chunks):
                documents.append(Document(
                    page_content=chunk,
                    metadata={
                        **metadata,
                        "doc_id": doc_id,
                        "chunk_index": i,
                        "total_chunks": len(chunks),
                    }
                ))

        # Добавляем в ChromaDB
        if documents:
            self.vector_store.add_documents(documents)
            self.vector_store.persist()

            # H7: Добавляем в BM25-индекс
            for doc in documents:
                self.bm25_index.add_documents([{
                    "text": doc.page_content,
                    "metadata": doc.metadata,
                }])

        logger.info("Проиндексировано %s чанков для doc_id=%s (доменные=%s)",
                     len(documents), doc_id[:8], bool(domain_chunks))

    def delete_document(self, doc_id: str) -> None:
        """Удаляет все чанки документа из векторной БД."""
        try:
            import chromadb
            client = chromadb.PersistentClient(path=settings.vector_db_path)
            collection = client.get_collection(settings.vector_db_collection)
            results = collection.get(where={"doc_id": doc_id})
            if results['ids']:
                collection.delete(ids=results['ids'])
        except Exception as e:
            logger.warning("Не удалось удалить документ %s: %s", doc_id, e)

    # ── H1: Фильтрация по метаданным + H7: Гибридный поиск ────────

    def search(self, query: str, k: int = 8,
               filter_metadata: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """
        H7: Гибридный поиск — объединяет dense (ChromaDB) и sparse (BM25) через RRF.
        H1: Автоматически фильтрует по program_name если программа упомянута в запросе.
        """
        # H1: Автоопределение фильтров из запроса
        if filter_metadata is None:
            program = _detect_program_in_query(query)
            if program:
                filter_metadata = {"program_name": program}
                logger.info("H1: Авто-фильтр по program_name=%s", program)

        # === Dense поиск (ChromaDB) ===
        dense_results = self._dense_search(query, k=k * 2, filter_metadata=filter_metadata)

        # === Sparse поиск (BM25) ===
        bm25_results = self._bm25_search(query, k=k * 2, filter_metadata=filter_metadata)

        # === H7: RRF Fusion ===
        fused = self._reciprocal_rank_fusion(dense_results, bm25_results, k=k)

        logger.info("Гибридный поиск: dense=%s bm25=%s fused=%s",
                     len(dense_results), len(bm25_results), len(fused))
        return fused

    def _dense_search(self, query: str, k: int = 16,
                      filter_metadata: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """Поиск через ChromaDB (dense embeddings)."""
        try:
            search_k = min(k * 2, 40)
            kwargs = {"query": query, "k": k, "fetch_k": search_k, "lambda_mult": 0.7}
            if filter_metadata:
                kwargs["filter"] = filter_metadata

            try:
                results = self.vector_store.max_marginal_relevance_search(**kwargs)
            except Exception:
                # Fallback если фильтр не работает
                kwargs.pop("filter", None)
                results = self.vector_store.max_marginal_relevance_search(**kwargs)

            # Получаем scores отдельно
            score_kwargs = {"query": query, "k": search_k}
            if filter_metadata:
                score_kwargs["filter"] = filter_metadata
            try:
                results_with_scores = self.vector_store.similarity_search_with_score(**score_kwargs)
            except Exception:
                score_kwargs.pop("filter", None)
                results_with_scores = self.vector_store.similarity_search_with_score(**score_kwargs)

            score_dict = {
                doc.page_content: score
                for doc, score in results_with_scores
                if doc.page_content and isinstance(doc.page_content, str)
            }

            max_distance = getattr(settings, "rag_relevance_max_distance", 1.2)
            formatted = []
            seen = set()
            for doc in results:
                if not doc.page_content or not isinstance(doc.page_content, str):
                    continue
                text = doc.page_content.strip()
                if not text or text in seen or len(text) <= 50:
                    continue
                score = score_dict.get(text, max_distance + 1)
                if score > max_distance:
                    continue
                formatted.append({
                    "text": text,
                    "metadata": doc.metadata,
                    "score": float(score),
                })
                seen.add(text)
            return formatted

        except Exception as e:
            logger.warning("Dense search error: %s", e)
            return []

    def _bm25_search(self, query: str, k: int = 16,
                     filter_metadata: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """H7: Поиск через BM25 (sparse)."""
        if not self.bm25_index.corpus:
            return []

        results = self.bm25_index.search(query, k=k * 2)

        # Применяем фильтр по метаданным
        if filter_metadata:
            filtered = []
            for r in results:
                meta = r.get("metadata", {})
                match = all(meta.get(fk) == fv for fk, fv in filter_metadata.items())
                if match:
                    filtered.append(r)
            results = filtered

        # Форматируем
        formatted = []
        seen = set()
        for r in results[:k]:
            text = r.get("text", "").strip()
            if not text or text in seen or len(text) <= 50:
                continue
            formatted.append({
                "text": text,
                "metadata": r.get("metadata", {}),
                "score": r.get("bm25_score", 0.0),
            })
            seen.add(text)
        return formatted

    @staticmethod
    def _reciprocal_rank_fusion(dense_results: List[Dict], bm25_results: List[Dict],
                                 k: int = 8, rrf_k: int = 60) -> List[Dict[str, Any]]:
        """H7: Reciprocal Rank Fusion — объединяет два ранжированных списка."""
        scores = {}     # text -> rrf_score
        doc_map = {}    # text -> full doc dict

        # Добавляем dense результаты
        for rank, doc in enumerate(dense_results):
            text = doc["text"]
            scores[text] = scores.get(text, 0) + 1.0 / (rrf_k + rank + 1)
            doc_map[text] = doc

        # Добавляем BM25 результаты
        for rank, doc in enumerate(bm25_results):
            text = doc["text"]
            scores[text] = scores.get(text, 0) + 1.0 / (rrf_k + rank + 1)
            if text not in doc_map:
                doc_map[text] = doc

        # Сортируем по RRF score
        sorted_texts = sorted(scores.keys(), key=lambda t: scores[t], reverse=True)

        results = []
        for text in sorted_texts[:k]:
            doc = doc_map[text].copy()
            doc["rrf_score"] = scores[text]
            results.append(doc)
        return results

    # ── Публичные методы для получения контекста ────────────────────

    def get_context_for_query(self, query: str, k: int = 8) -> str:
        """Получает контекст для запроса."""
        logger.info("get_context_for_query: запрос «%s» k=%s",
                     query[:80] + ("..." if len(query) > 80 else ""), k)
        results = self.search(query, k=k)
        logger.info("get_context_for_query: найдено чанков: %s", len(results))

        if not results:
            return "Контекст не найден. В документах нет релевантной информации для данного запроса."

        context_parts = []
        seen_sources = set()
        for i, result in enumerate(results, 1):
            file_name = result["metadata"].get("file_name", "unknown")
            doc_id = result["metadata"].get("doc_id", "unknown")
            source_key = f"{doc_id}_{file_name}"
            if source_key not in seen_sources:
                context_parts.append(f"Из документа '{file_name}':\n{result['text']}")
                seen_sources.add(source_key)
        return "\n\n".join(context_parts)

    def get_context_and_fragments(self, query: str, k: int = 8,
                                   preview_len: int = 350) -> tuple:
        """
        Один поиск: возвращает контекст для LLM и фрагменты для UI.
        Returns: (context_str, fragments_list, sources_list)
        """
        search_query = _expand_query_for_program(query)
        if search_query != query:
            logger.info("get_context_and_fragments: расширен запрос: «%s»", search_query[:100])

        results = self.search(search_query, k=k)
        logger.info("get_context_and_fragments: найдено чанков: %s", len(results))

        if not results:
            return (
                "Контекст не найден. В документах нет релевантной информации для данного запроса.",
                [], [],
            )

        context_parts = []
        fragments = []
        sources_set = set()
        seen_sources = set()
        for i, result in enumerate(results, 1):
            file_name = result["metadata"].get("file_name", "unknown")
            doc_id = result["metadata"].get("doc_id", "unknown")
            doc_type = result["metadata"].get("document_type", "unknown")
            discipline = result["metadata"].get("discipline_name", "")
            section = result["metadata"].get("section_type", "")
            score = result.get("score", result.get("rrf_score", 0.0))

            source_key = f"{doc_id}_{file_name}_{i}"
            if source_key not in seen_sources:
                preview = (result["text"][:preview_len] + "...") if len(result["text"]) > preview_len else result["text"]
                logger.info("  [%s] %s (score=%.4f) disc=%s sec=%s",
                            i, file_name, score, discipline[:30] if discipline else "-", section or "-")
                context_parts.append(f"Из документа '{file_name}':\n{result['text']}")
                frag = {
                    "file_name": file_name,
                    "preview": preview.strip(),
                    "score": round(float(score), 4),
                }
                if discipline:
                    frag["discipline_name"] = discipline
                if section:
                    frag["section_type"] = section
                fragments.append(frag)
                sources_set.add(f"{doc_type}/{file_name}")
                seen_sources.add(source_key)

        context = "\n\n".join(context_parts)
        sources = list(sources_set)
        logger.info("get_context_and_fragments: контекст %s символов, фрагментов: %s",
                     len(context), len(fragments))
        return context, fragments, sources

    def get_sources(self, query: str, k: int = 5) -> List[str]:
        """Получает список источников для запроса."""
        results = self.search(query, k=k)
        sources = set()
        for result in results:
            file_name = result["metadata"].get("file_name", "unknown")
            doc_type = result["metadata"].get("document_type", "unknown")
            sources.add(f"{doc_type}/{file_name}")
        return list(sources)
