"""Классификатор типов вопросов методологов.

Определяет тип вопроса (q5, q9, q12, q13, general) по ключевым словам
и извлекает параметры: программу, курс, модуль, дисциплину.

Типы вопросов:
  q5  — полный список дисциплин ОП (все или по курсу)
  q9  — дисциплины, изученные к определённому курсу/модулю
  q12 — поиск дублирования тем дисциплин
  q13 — детальный анализ дублирования (темы + ПРО + аннотации)
  general — обычный вопрос (используется только RAG-контекст)
"""
import re
import logging
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger("backend.question_classifier")

# ── Известные программы ─────────────────────────────────────────────
PROGRAM_ALIASES = {
    # Бакалавриат
    "рисо": "РИСО",
    "реклама и связи с общественностью": "РИСО",
    "гцк": "ГЦК",
    "глобальные цифровые коммуникации": "ГЦК",
    "спк": "СПК",
    "стратегия и продюсирование": "СПК",
    # Магистратура
    "ик": "ИК",
    "интегрированные коммуникации": "ИК",
    "квгсинко": "КвГСиНКО",
    "кввгсинко": "КвГСиНКО",
    "уск": "УСК",
    "управление стратегическими коммуникациями": "УСК",
    "цкипа": "ЦКиПА",
    "цифровые коммуникации и продуктовая аналитика": "ЦКиПА",
}


@dataclass
class QuestionClassification:
    """Результат классификации вопроса."""
    question_type: str = "general"  # q5, q9, q12, q13, general
    program_name: Optional[str] = None
    course: Optional[int] = None
    module: Optional[int] = None
    discipline_name: Optional[str] = None
    confidence: float = 0.0
    reason: str = ""


# ── Паттерны для определения типов вопросов ─────────────────────────

# Q5: список дисциплин программы
Q5_PATTERNS = [
    re.compile(r'(?:выгруз|выпис|перечен|спис\w+)\s+(?:всех\s+)?(?:дисциплин|предмет)', re.I),
    re.compile(r'(?:все|полный\s+список|какие)\s+дисциплин', re.I),
    re.compile(r'дисциплин\w+\s+(?:всех\s+)?(?:специализаци|образовательн|программ)', re.I),
    re.compile(r'какие\s+(?:дисциплины|предметы)\s+(?:есть|входят|включены|преподаются)', re.I),
    re.compile(r'(?:состав|структура)\s+(?:образовательной\s+)?программы', re.I),
    re.compile(r'учебн\w+\s+план', re.I),
    re.compile(r'перечен\w+\s+(?:всех\s+)?(?:дисциплин|предмет)', re.I),
]

# Q9: дисциплины, изученные к определённому моменту
Q9_PATTERNS = [
    re.compile(r'(?:изучен|пройден|освоен)\w*\s+(?:к|до|перед)\s', re.I),
    re.compile(r'(?:к|до)\s+\d+\s*(?:курс|модул|семестр)', re.I),
    re.compile(r'(?:дисциплин\w+)\s+(?:до|к)\s+\d', re.I),
    re.compile(r'(?:что\s+изучен|какие\s+дисциплины)\s+(?:к|до|перед)\s+(?:\d|начал)', re.I),
    re.compile(r'предшеству\w+\s+дисциплин', re.I),
    re.compile(r'(?:ранее\s+)?изученн\w+\s+дисциплин', re.I),
]

# Q12: дублирование тем
Q12_PATTERNS = [
    re.compile(r'(?:дублирован|пересечен|совпаден|повтор)\w*\s+(?:тем|содержан)', re.I),
    re.compile(r'(?:проверить|найти|обнаружить)\s+дублирован', re.I),
    re.compile(r'(?:темы?\s+)?(?:дублируют|пересекаются|совпадают|повторяются)', re.I),
    re.compile(r'дублирован\w+\s+(?:дисциплин|тем)', re.I),
    re.compile(r'(?:совпадение|пересечение)\s+(?:тем|содержания)', re.I),
]

# Q13: детальный анализ дублирования
Q13_PATTERNS = [
    re.compile(r'(?:детальн|подробн)\w+\s+(?:анализ|сравнение)\s+(?:дублирован|пересечен)', re.I),
    re.compile(r'(?:анализ|сравнение)\s+(?:аннотаци|ПРО|результат\w+ обучен|планируем)', re.I),
    re.compile(r'(?:степень|процент)\s+(?:дублирован|совпаден|пересечен)', re.I),
    re.compile(r'(?:аннотаци|планируем\w+ результат)\s+(?:и|,)\s+(?:тем|содержан)', re.I),
]


def _extract_program(text: str) -> Optional[str]:
    """Извлекает название программы из текста."""
    text_lower = text.lower()
    # Сначала проверяем длинные алиасы (полные названия) — простое вхождение
    sorted_aliases = sorted(PROGRAM_ALIASES.items(), key=lambda x: -len(x[0]))
    for alias, prog in sorted_aliases:
        if len(alias) > 4:
            # Длинные алиасы — простое вхождение
            if alias in text_lower:
                return prog
        else:
            # Короткие алиасы (РИСО, ГЦК, ИК и т.д.) — только как отдельное слово
            if re.search(r'\b' + re.escape(alias) + r'\b', text_lower):
                return prog
    return None


def _extract_course(text: str) -> Optional[int]:
    """Извлекает номер курса из текста."""
    m = re.search(r'(\d)\s*(?:-\s*го\s+)?курс', text, re.I)
    if m:
        return int(m.group(1))
    # "к третьему курсу"
    ordinals = {"перв": 1, "втор": 2, "трет": 3, "четверт": 4}
    for word, num in ordinals.items():
        if word in text.lower():
            m2 = re.search(rf'{word}\w*\s+курс', text, re.I)
            if m2:
                return num
    return None


def _extract_module(text: str) -> Optional[int]:
    """Извлекает номер модуля из текста."""
    m = re.search(r'(\d)\s*(?:-\s*го\s+)?модул', text, re.I)
    if m:
        return int(m.group(1))
    return None


def _extract_discipline(text: str) -> Optional[str]:
    """Извлекает название дисциплины из текста."""
    # Ищем в кавычках
    m = re.search(r'[«""](.+?)[»""]', text)
    if m:
        name = m.group(1).strip()
        if len(name) > 3:
            return name

    # Ищем после "дисциплины" / "предмета"
    m = re.search(r'(?:дисциплин[ыа]\s+|предмета?\s+)([А-ЯЁ][а-яё\s\-]+)', text)
    if m:
        name = m.group(1).strip()
        # Отсекаем слова-стоп: "РИСО", "ГЦК", числа курсов и т.д.
        name = re.sub(r'\s+(?:РИСО|ГЦК|СПК|ИК|КвГСиНКО|УСК|ЦКиПА)\b.*', '', name)
        if len(name) > 3:
            return name

    return None


def classify_question(text: str) -> QuestionClassification:
    """
    Классифицирует вопрос методолога.

    Returns:
        QuestionClassification с типом, программой, параметрами.
    """
    result = QuestionClassification()

    # Извлекаем параметры
    result.program_name = _extract_program(text)
    result.course = _extract_course(text)
    result.module = _extract_module(text)
    result.discipline_name = _extract_discipline(text)

    # Q13 проверяем первым (более специфичный, чем Q12)
    for pattern in Q13_PATTERNS:
        if pattern.search(text):
            result.question_type = "q13"
            result.confidence = 0.85
            result.reason = f"Паттерн Q13: {pattern.pattern[:50]}"
            logger.info("Classified as Q13: %s", result)
            return result

    # Q12: дублирование
    for pattern in Q12_PATTERNS:
        if pattern.search(text):
            result.question_type = "q12"
            result.confidence = 0.85
            result.reason = f"Паттерн Q12: {pattern.pattern[:50]}"
            logger.info("Classified as Q12: %s", result)
            return result

    # Q9: дисциплины до определённого курса/модуля
    for pattern in Q9_PATTERNS:
        if pattern.search(text):
            result.question_type = "q9"
            result.confidence = 0.80
            result.reason = f"Паттерн Q9: {pattern.pattern[:50]}"
            # Для Q9 нужен курс — если не указан, пытаемся определить
            if result.course is None:
                # "к 3 курсу 2 модулю" — ещё раз проверяем
                m = re.search(r'(?:к|до)\s+(\d)', text, re.I)
                if m:
                    result.course = int(m.group(1))
            logger.info("Classified as Q9: %s", result)
            return result

    # Q5: список дисциплин
    for pattern in Q5_PATTERNS:
        if pattern.search(text):
            result.question_type = "q5"
            result.confidence = 0.80
            result.reason = f"Паттерн Q5: {pattern.pattern[:50]}"
            logger.info("Classified as Q5: %s", result)
            return result

    # General
    result.question_type = "general"
    result.confidence = 1.0
    result.reason = "Не совпал ни с одним специальным паттерном"
    logger.debug("Classified as general: %s", text[:80])
    return result
