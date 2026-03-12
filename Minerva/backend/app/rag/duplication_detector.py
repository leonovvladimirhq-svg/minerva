"""Детектор дублирования тем между дисциплинами (Q12/Q13).

Использует embedding cosine similarity для сравнения тем дисциплин.
Находит пересечения между целевой дисциплиной и ранее изученными.
"""
import logging
import re
from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass, field

logger = logging.getLogger("backend.duplication_detector")


@dataclass
class TopicOverlap:
    """Одно совпадение тем между двумя дисциплинами."""
    source_topic: str       # Тема целевой дисциплины
    match_topic: str        # Тема ранее изученной
    match_discipline: str   # Название ранее изученной дисциплины
    match_course: Optional[int] = None
    similarity: float = 0.0  # cosine similarity [0, 1]


@dataclass
class DuplicationReport:
    """Отчёт о дублировании для одной дисциплины."""
    discipline_name: str
    program_name: str
    total_topics: int = 0
    overlaps: List[TopicOverlap] = field(default_factory=list)
    summary: str = ""
    # Q13 детальные поля
    target_annotation: str = ""
    target_pro: str = ""
    overlap_annotations: Dict[str, str] = field(default_factory=dict)

    @property
    def overlap_count(self) -> int:
        return len(self.overlaps)

    def to_context_string(self) -> str:
        """Форматирует отчёт для инъекции в LLM контекст."""
        if not self.overlaps:
            return (
                f"АНАЛИЗ ДУБЛИРОВАНИЯ: {self.discipline_name} ({self.program_name})\n\n"
                f"Тем в дисциплине: {self.total_topics}\n"
                f"Пересечений с ранее изученными дисциплинами: 0\n\n"
                f"Дублирование не обнаружено."
            )

        lines = [
            f"АНАЛИЗ ДУБЛИРОВАНИЯ: {self.discipline_name} ({self.program_name})",
            f"",
            f"Тем в дисциплине: {self.total_topics}",
            f"Найдено пересечений: {self.overlap_count}",
            f"",
            f"| № | Тема дисциплины | Похожая тема (ранее изученная) | Дисциплина | Курс | Сходство |",
            f"|---|-----------------|-------------------------------|------------|------|----------|",
        ]

        for i, o in enumerate(self.overlaps, 1):
            src = o.source_topic[:50]
            mtc = o.match_topic[:50]
            sim = f"{o.similarity:.0%}"
            lines.append(
                f"| {i} | {src} | {mtc} | {o.match_discipline} | {o.match_course or '?'} | {sim} |"
            )

        if self.summary:
            lines.append(f"\n{self.summary}")

        return "\n".join(lines)

    def to_detailed_context_string(self) -> str:
        """Q13: Детальный отчёт с аннотациями и ПРО."""
        parts = [self.to_context_string()]

        # Аннотация целевой дисциплины
        if self.target_annotation:
            parts.append(f"\n### Аннотация дисциплины «{self.discipline_name}»\n")
            parts.append(self.target_annotation[:1500])

        # ПРО (планируемые результаты обучения)
        if self.target_pro:
            parts.append(f"\n### Планируемые результаты обучения (ПРО) «{self.discipline_name}»\n")
            parts.append(self.target_pro[:2000])

        # Аннотации дисциплин, с которыми найдены пересечения
        if self.overlap_annotations:
            parts.append("\n### Аннотации дисциплин с пересечениями\n")
            for disc_name, ann in list(self.overlap_annotations.items())[:10]:
                parts.append(f"**{disc_name}:** {ann[:800]}\n")

        return "\n".join(parts)


class DuplicationDetector:
    """Детектор дублирования тем дисциплин через embedding similarity."""

    def __init__(self, rag_pipeline, similarity_threshold: float = 0.75):
        """
        Args:
            rag_pipeline: RAGPipeline для доступа к ChromaDB и embeddings
            similarity_threshold: порог cosine similarity для считания совпадением
        """
        self.pipeline = rag_pipeline
        self.threshold = similarity_threshold
        # Получаем native chromadb.Collection (LangChain Chroma wrapper -> _collection)
        self._collection = getattr(rag_pipeline.vector_store, '_collection', None)

    def detect(
        self,
        discipline_name: str,
        program_name: str,
        before_disciplines: List[Dict],
    ) -> DuplicationReport:
        """
        Ищет дублирование тем между discipline_name и ранее изученными.

        1. Находит чанки тем целевой дисциплины из ChromaDB
        2. Для каждой темы → ищет похожие чанки тем из ранее изученных дисциплин
        3. Формирует отчёт

        Args:
            discipline_name: Название целевой дисциплины
            program_name: Программа
            before_disciplines: Список ранее изученных дисциплин [{discipline, course, ...}]

        Returns:
            DuplicationReport
        """
        report = DuplicationReport(
            discipline_name=discipline_name,
            program_name=program_name,
        )

        # Шаг 1: Получаем темы целевой дисциплины из ChromaDB
        target_topics = self._get_discipline_topics(discipline_name, program_name)
        report.total_topics = len(target_topics)

        if not target_topics:
            logger.info("Duplication: нет тем для дисциплины '%s'", discipline_name)
            report.summary = f"Темы дисциплины '{discipline_name}' не найдены в базе документов."
            return report

        # Шаг 2: Получаем имена ранее изученных дисциплин
        before_names = set()
        before_course_map = {}
        for d in before_disciplines:
            name = d.get("discipline", d.get("name", ""))
            if name and name != discipline_name:
                before_names.add(name)
                before_course_map[name] = d.get("course")

        if not before_names:
            report.summary = "Нет ранее изученных дисциплин для сравнения."
            return report

        logger.info("Duplication: %d тем в '%s', сравниваем с %d ранее изученными",
                     len(target_topics), discipline_name, len(before_names))

        # Шаг 3: Для каждой темы ищем похожие в ChromaDB
        for topic_text in target_topics:
            similar = self._find_similar_topics(
                topic_text, program_name, before_names
            )
            for match_text, match_disc, sim_score in similar:
                if sim_score >= self.threshold:
                    report.overlaps.append(TopicOverlap(
                        source_topic=topic_text[:200],
                        match_topic=match_text[:200],
                        match_discipline=match_disc,
                        match_course=before_course_map.get(match_disc),
                        similarity=sim_score,
                    ))

        # Дедупликация: одна и та же пара тем не должна повторяться
        seen = set()
        unique_overlaps = []
        for o in report.overlaps:
            key = (o.source_topic[:50], o.match_discipline)
            if key not in seen:
                seen.add(key)
                unique_overlaps.append(o)
        report.overlaps = sorted(unique_overlaps, key=lambda x: -x.similarity)

        # Summary
        if report.overlaps:
            disc_names = set(o.match_discipline for o in report.overlaps)
            report.summary = (
                f"Найдено {len(report.overlaps)} потенциальных пересечений "
                f"с {len(disc_names)} ранее изученными дисциплинами: "
                f"{', '.join(sorted(disc_names))}."
            )
        else:
            report.summary = "Значимого дублирования тем не обнаружено."

        logger.info("Duplication report: %d overlaps for '%s'",
                     len(report.overlaps), discipline_name)
        return report

    def _get_discipline_topics(self, discipline_name: str, program_name: str) -> List[str]:
        """Получает тексты тем дисциплины из ChromaDB (native API)."""
        try:
            collection = self._collection
            if collection is None:
                logger.warning("Native ChromaDB collection не доступна")
                return []

            # Ищем чанки с section_type="темы" и discipline_name
            results = collection.get(
                where={
                    "$and": [
                        {"discipline_name": discipline_name},
                        {"section_type": "темы"},
                    ]
                },
                include=["documents"],
            )

            if results and results.get("documents"):
                topics = []
                for doc in results["documents"]:
                    # Каждый чанк может содержать несколько тем — разбиваем по параграфам
                    for para in doc.split("\n\n"):
                        clean = para.strip()
                        if clean and len(clean) > 20 and not clean.startswith("Дисциплина:"):
                            topics.append(clean)
                return topics

        except Exception as e:
            logger.warning("Ошибка получения тем из ChromaDB: %s", e)

        return []

    def _embed_text(self, text: str) -> List[float]:
        """Получаем эмбеддинг через embedding function pipeline."""
        try:
            emb_func = self.pipeline.vector_store._embedding_function
            return emb_func.embed_query(text)
        except Exception as e:
            logger.warning("Ошибка получения эмбеддинга: %s", e)
            return []

    def _find_similar_topics(
        self,
        topic_text: str,
        program_name: str,
        allowed_disciplines: set,
        k: int = 5,
    ) -> List[Tuple[str, str, float]]:
        """
        Ищет похожие темы в ChromaDB через embedding similarity (native API).

        Returns: [(match_text, discipline_name, cosine_similarity)]
        """
        try:
            collection = self._collection
            if collection is None:
                return []

            # Получаем эмбеддинг через pipeline's embedding function (e5-large 1024d)
            query_embedding = self._embed_text(topic_text)
            if not query_embedding:
                return []

            # Query ChromaDB с вектором (не текстом!)
            results = collection.query(
                query_embeddings=[query_embedding],
                n_results=k * 3,  # берём больше, потом фильтруем
                where={"section_type": "темы"},
                include=["documents", "metadatas", "distances"],
            )

            if not results or not results.get("documents"):
                return []

            matches = []
            for doc, meta, dist in zip(
                results["documents"][0],
                results["metadatas"][0],
                results["distances"][0],
            ):
                disc_name = meta.get("discipline_name", "")
                # Фильтруем: только ранее изученные + только нужная программа
                if disc_name not in allowed_disciplines:
                    continue
                if meta.get("program_name", "") != program_name:
                    continue

                # ChromaDB возвращает squared L2 distance по умолчанию
                # Для нормализованных эмбеддингов: cos_sim = 1 - squared_l2 / 2
                cos_sim = max(0.0, 1.0 - dist / 2.0)

                # Очищаем текст от метаданных чанка
                clean = doc.strip()
                # Убираем заголовок вида "Дисциплина: ...\nРаздел: темы\n\n"
                clean = re.sub(
                    r'^Дисциплина:.*?\nРаздел:\s*темы\s*\n+', '', clean, flags=re.DOTALL
                )
                clean = clean.strip()
                if clean and len(clean) > 20:
                    matches.append((clean[:300], disc_name, cos_sim))

            # Берём top-k уникальных по дисциплине
            seen = set()
            unique = []
            for text, disc, sim in sorted(matches, key=lambda x: -x[2]):
                if disc not in seen:
                    seen.add(disc)
                    unique.append((text, disc, sim))
                if len(unique) >= k:
                    break

            return unique

        except Exception as e:
            logger.warning("Ошибка поиска похожих тем: %s", e)
            return []

    def _get_discipline_section(self, discipline_name: str, section_type: str) -> str:
        """Получает текст раздела дисциплины из ChromaDB (аннотация, ПРО и т.д.)."""
        try:
            collection = self._collection
            if collection is None:
                return ""
            results = collection.get(
                where={
                    "$and": [
                        {"discipline_name": discipline_name},
                        {"section_type": section_type},
                    ]
                },
                include=["documents"],
            )
            if results and results.get("documents"):
                parts = []
                for doc in results["documents"]:
                    # Убираем заголовок чанка
                    clean = re.sub(
                        rf'^Дисциплина:.*?\nРаздел:\s*{re.escape(section_type)}\s*\n+',
                        '', doc, flags=re.DOTALL
                    ).strip()
                    if clean:
                        parts.append(clean)
                return "\n".join(parts)
        except Exception as e:
            logger.warning("Ошибка получения раздела '%s' из ChromaDB: %s", section_type, e)
        return ""

    def detect_detailed(
        self,
        discipline_name: str,
        program_name: str,
        before_disciplines: List[Dict],
    ) -> DuplicationReport:
        """Q13: Детальный анализ дублирования с аннотациями и ПРО.

        Вызывает detect(), затем обогащает отчёт аннотацией, ПРО целевой
        дисциплины и аннотациями пересекающихся дисциплин.
        """
        # Базовый анализ
        report = self.detect(discipline_name, program_name, before_disciplines)

        # Аннотация и ПРО целевой дисциплины
        report.target_annotation = self._get_discipline_section(discipline_name, "аннотация")
        report.target_pro = self._get_discipline_section(discipline_name, "ПРО")

        # Аннотации дисциплин, с которыми найдены пересечения
        overlap_disc_names = set(o.match_discipline for o in report.overlaps)
        for disc_name in overlap_disc_names:
            ann = self._get_discipline_section(disc_name, "аннотация")
            if ann:
                report.overlap_annotations[disc_name] = ann

        logger.info("Detailed report for '%s': annotation=%d chars, pro=%d chars, overlap_anns=%d",
                     discipline_name, len(report.target_annotation), len(report.target_pro),
                     len(report.overlap_annotations))

        return report
