#!/usr/bin/env python3
"""
Скрипт для наполнения structured_store из существующих УП PDF.

Парсит таблицы учебных планов (data/up/*.pdf) и записывает:
- дисциплины (название, курс, кредиты, тип, блок, специализация)
- компетенции + связи дисциплина-компетенция

Запуск:
    cd /Users/itaraskin/hse_rag/poc
    source venv/bin/activate
    python populate_structured.py
"""
import sys
import os
import logging

# Добавляем корень проекта в PYTHONPATH
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from backend.app.document_loader import DocumentLoader
from backend.app.structured_store import (
    init_db,
    get_or_create_program,
    upsert_discipline,
    get_or_create_competency,
    link_discipline_competency,
    get_db_stats,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-5s | %(name)s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("populate_structured")

# ── Маппинг программ ─────────────────────────────────────────────────
PROGRAMS = {
    "РИСО": {
        "file": "data/up/УП РИСО.pdf",
        "education_level": "бакалавриат",
        "full_name": "Реклама и связи с общественностью",
    },
    "ГЦК": {
        "file": "data/up/УП ГЦК 2025.pdf",
        "education_level": "бакалавриат",
        "full_name": "Глобальные цифровые коммуникации",
    },
    "СПК": {
        "file": "data/up/УП СПК 2024-2025.pdf",
        "education_level": "бакалавриат",
        "full_name": "Стратегия и продюсирование в коммуникациях",
    },
    "ИК": {
        "file": "data/up/УП ИК 2024-2025.pdf",
        "education_level": "магистратура",
        "full_name": "Интегрированные коммуникации",
    },
    "КвГСиНКО": {
        "file": "data/up/УП КвГСиНКО.pdf",
        "education_level": "магистратура",
        "full_name": "Квантитативные и гуманитарные стратегии и новые коммуникационные объекты",
    },
    "УСК": {
        "file": "data/up/УП УСК.pdf",
        "education_level": "магистратура",
        "full_name": "Управление стратегическими коммуникациями",
    },
    "ЦКиПА": {
        "file": "data/up/УП ЦКиПА.pdf",
        "education_level": "магистратура",
        "full_name": "Цифровые коммуникации и продуктовая аналитика",
    },
}


def populate_from_up(loader: DocumentLoader, program_name: str, info: dict):
    """Парсит один УП PDF и записывает данные в structured_store."""
    pdf_path = info["file"]
    if not os.path.exists(pdf_path):
        logger.warning("Файл не найден: %s", pdf_path)
        return 0, 0

    logger.info("═══ %s: парсинг %s ═══", program_name, pdf_path)

    # Создаём программу
    prog_id = get_or_create_program(
        name=program_name,
        education_level=info["education_level"],
        full_name=info["full_name"],
    )

    # Парсим таблицу УП
    disciplines = loader.parse_up_table(pdf_path, info["education_level"])
    if not disciplines:
        logger.warning("%s: не удалось распарсить дисциплины", program_name)
        return 0, 0

    disc_count = 0
    comp_links = 0

    for d in disciplines:
        # Определяем campus_status из type
        campus_status = None
        if d["type"] == "О":
            campus_status = "обязательная"
        elif d["type"] == "В":
            campus_status = "по выбору"

        # Upsert дисциплины
        disc_id = upsert_discipline(
            prog_id,
            d["name"],
            course=d["course"],
            credits=d["credits"],
            block=d["block"] or None,
            specialization=d["specialization"] or None,
            campus_status=campus_status,
        )
        disc_count += 1

        # Создаём компетенции и связи
        for code in d["competency_codes"]:
            comp_id = get_or_create_competency(prog_id, code)
            link_discipline_competency(disc_id, comp_id)
            comp_links += 1

    logger.info("%s: записано %d дисциплин, %d связей с компетенциями",
                program_name, disc_count, comp_links)
    return disc_count, comp_links


def main():
    logger.info("═══════════════════════════════════════════════")
    logger.info("  Наполнение structured_store из учебных планов")
    logger.info("═══════════════════════════════════════════════")

    # Инициализируем БД
    init_db()

    # Показываем текущее состояние
    stats_before = get_db_stats()
    logger.info("До: %s", stats_before)

    loader = DocumentLoader("./data")
    total_disc = 0
    total_comp = 0

    for prog_name, info in PROGRAMS.items():
        dc, cl = populate_from_up(loader, prog_name, info)
        total_disc += dc
        total_comp += cl

    # Показываем результат
    stats_after = get_db_stats()
    logger.info("═══════════════════════════════════════════════")
    logger.info("  ИТОГО: %d дисциплин, %d связей компетенций", total_disc, total_comp)
    logger.info("  После: %s", stats_after)
    logger.info("═══════════════════════════════════════════════")


if __name__ == "__main__":
    main()
