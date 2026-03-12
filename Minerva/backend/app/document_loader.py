"""Загрузка и парсинг документов (H4: доменный чанкинг ПУД, H5: табличный парсинг PDF)"""
import os
import re
import hashlib
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional
from datetime import datetime
import docx
import pdfplumber
import openpyxl

logger = logging.getLogger("backend.document_loader")

# ── H4: Разделители для доменного чанкинга ПУД ────────────────────────

# Паттерны для определения начала новой дисциплины в ПУД
DISCIPLINE_START_PATTERNS = [
    re.compile(r'^Программа учебной дисциплины\s*[«""](.+?)[»""]', re.IGNORECASE),
    re.compile(r'^Программа дисциплины\s*[«""](.+?)[»""]', re.IGNORECASE),
    re.compile(r'^Программа учебной дисциплины\s+(.+)', re.IGNORECASE),
    re.compile(r'^Программа дисциплины\s+(.+)', re.IGNORECASE),
    re.compile(r'^Рабочая программа дисциплины\s*[«""](.+?)[»""]', re.IGNORECASE),
    re.compile(r'^Рабочая программа дисциплины\s+(.+)', re.IGNORECASE),
    # Иногда просто жирный заголовок с номером
    re.compile(r'^\d+\.\s*Программа (?:учебной )?дисциплины\s*[«""]?(.+?)[»""]?\s*$', re.IGNORECASE),
]

# Паттерны для определения разделов внутри дисциплины
SECTION_PATTERNS = [
    (re.compile(r'(?:^|\n)\s*(?:\d+\.?\s*)?Аннотация', re.IGNORECASE), "аннотация"),
    (re.compile(r'(?:^|\n)\s*(?:\d+\.?\s*)?Цели?\s+освоения', re.IGNORECASE), "цели"),
    (re.compile(r'(?:^|\n)\s*(?:\d+\.?\s*)?Планируемые\s+результаты\s+обучения', re.IGNORECASE), "ПРО"),
    (re.compile(r'(?:^|\n)\s*(?:\d+\.?\s*)?Содержание\s+(?:учебной\s+)?дисциплины', re.IGNORECASE), "темы"),
    (re.compile(r'(?:^|\n)\s*(?:\d+\.?\s*)?(?:Разделы|Тематический\s+план)', re.IGNORECASE), "темы"),
    (re.compile(r'(?:^|\n)\s*(?:\d+\.?\s*)?Порядок\s+формирования\s+оцен', re.IGNORECASE), "оценивание"),
    (re.compile(r'(?:^|\n)\s*(?:\d+\.?\s*)?Система\s+оценивания', re.IGNORECASE), "оценивание"),
    (re.compile(r'(?:^|\n)\s*(?:\d+\.?\s*)?Оценивание', re.IGNORECASE), "оценивание"),
    (re.compile(r'(?:^|\n)\s*(?:\d+\.?\s*)?Формула\s+(?:итоговой\s+)?оценки', re.IGNORECASE), "формула"),
    (re.compile(r'(?:^|\n)\s*(?:\d+\.?\s*)?Элементы?\s+контроля', re.IGNORECASE), "элементы_контроля"),
    (re.compile(r'(?:^|\n)\s*(?:\d+\.?\s*)?Учебно-методическое', re.IGNORECASE), "литература"),
    (re.compile(r'(?:^|\n)\s*(?:\d+\.?\s*)?Литература', re.IGNORECASE), "литература"),
    (re.compile(r'(?:^|\n)\s*(?:\d+\.?\s*)?Программное\s+обеспечение', re.IGNORECASE), "ПО"),
    (re.compile(r'(?:^|\n)\s*(?:\d+\.?\s*)?Материально-техническое', re.IGNORECASE), "МТО"),
]


class DocumentLoader:
    """Класс для загрузки и парсинга документов"""

    def __init__(self, data_dir: str):
        self.data_dir = Path(data_dir)
        self.supported_extensions = {'.docx', '.pdf', '.xlsx'}

    def load_document(self, file_path: str, document_type: str,
                      metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Загружает документ и извлекает текст."""
        file_path = Path(file_path)

        if not file_path.exists():
            raise FileNotFoundError(f"Файл не найден: {file_path}")
        if file_path.suffix not in self.supported_extensions:
            raise ValueError(f"Неподдерживаемый формат файла: {file_path.suffix}")

        # Определяем тип файла и парсим
        if file_path.suffix == '.docx':
            text = self._parse_docx(file_path)
        elif file_path.suffix == '.pdf':
            text = self._parse_pdf(file_path, document_type)
        elif file_path.suffix == '.xlsx':
            text = self._parse_xlsx(file_path)
        else:
            raise ValueError(f"Не удалось распарсить файл: {file_path}")

        doc_id = self._generate_doc_id(file_path, document_type)

        # Сохраняем файл в соответствующую папку
        target_dir = self.data_dir / document_type
        target_dir.mkdir(parents=True, exist_ok=True)
        target_path = target_dir / file_path.name
        import shutil
        shutil.copy2(file_path, target_path)

        result = {
            "id": doc_id,
            "file_name": file_path.name,
            "file_path": str(target_path),
            "document_type": document_type,
            "text": text,
            "upload_date": datetime.now().isoformat(),
            "metadata": metadata or {},
        }

        # H4: Для ПУД — доменный чанкинг по дисциплинам
        if document_type == "pud" and file_path.suffix == '.docx':
            result["domain_chunks"] = self._split_pud_into_domain_chunks(file_path)

        return result

    # ── Парсинг ──────────────────────────────────────────────────────

    def _parse_docx(self, file_path: Path) -> str:
        """Парсинг DOCX файла."""
        try:
            doc = docx.Document(file_path)
            paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
            return "\n\n".join(paragraphs)
        except Exception as e:
            raise ValueError(f"Ошибка при парсинге DOCX: {e}")

    def _parse_pdf(self, file_path: Path, document_type: str = "pud") -> str:
        """H5: Парсинг PDF с извлечением таблиц для УП и ОП."""
        try:
            text_parts = []
            with pdfplumber.open(file_path) as pdf:
                for page in pdf.pages:
                    # H5: Для УП и ОП — извлекаем таблицы
                    if document_type in ("up", "op"):
                        tables = page.extract_tables()
                        if tables:
                            for table in tables:
                                table_text = self._format_table(table)
                                if table_text:
                                    text_parts.append(table_text)
                    # Всегда извлекаем текст (для ОП, УП — дополнительно к таблицам)
                    text = page.extract_text()
                    if text:
                        text_parts.append(text)
            return "\n\n".join(text_parts)
        except Exception as e:
            raise ValueError(f"Ошибка при парсинге PDF: {e}")

    @staticmethod
    def _format_table(table: list) -> str:
        """Форматирует таблицу из pdfplumber в читаемый текст с разделителями."""
        if not table:
            return ""
        rows = []
        header = table[0] if table else []
        # Заголовок
        if header:
            header_clean = [str(c).strip() if c else "" for c in header]
            rows.append(" | ".join(header_clean))
            rows.append("-" * 40)
        # Строки данных
        for row in table[1:]:
            cells = [str(c).strip() if c else "" for c in row]
            if any(cells):  # Пропускаем полностью пустые строки
                rows.append(" | ".join(cells))
        return "\n".join(rows) if rows else ""

    def _parse_xlsx(self, file_path: Path) -> str:
        """Парсинг XLSX файла."""
        try:
            workbook = openpyxl.load_workbook(file_path, data_only=True)
            text_parts = []
            for sheet_name in workbook.sheetnames:
                sheet = workbook[sheet_name]
                sheet_text = []
                for row in sheet.iter_rows(values_only=True):
                    row_text = " | ".join([str(cell) if cell else "" for cell in row])
                    if row_text.strip():
                        sheet_text.append(row_text)
                if sheet_text:
                    text_parts.append(f"Лист: {sheet_name}\n" + "\n".join(sheet_text))
            return "\n\n".join(text_parts)
        except Exception as e:
            raise ValueError(f"Ошибка при парсинге XLSX: {e}")

    # ── H4: Доменный чанкинг ПУД по дисциплинам ────────────────────

    def _split_pud_into_domain_chunks(self, file_path: Path) -> List[Dict[str, Any]]:
        """
        H4: Разбивает ПУД на чанки по дисциплинам и разделам.
        Использует таблицы метаданных (поле "Название") как границы дисциплин.
        Каждый чанк содержит метаданные: discipline_name, section_type.
        """
        try:
            doc = docx.Document(file_path)
        except Exception as e:
            logger.warning("H4: не удалось открыть DOCX для доменного чанкинга: %s", e)
            return []

        # Шаг 1: Извлекаем дисциплины на уровне XML-элементов body
        disciplines = self._split_pud_by_tables(doc)

        if not disciplines:
            # Fallback: пробуем regex по параграфам
            paragraphs = [p.text for p in doc.paragraphs]
            disciplines = self._split_into_disciplines_regex(paragraphs)

        if not disciplines:
            logger.info("H4: не удалось разбить на дисциплины, файл %s — будет обычный чанкинг", file_path.name)
            return []

        logger.info("H4: найдено %s дисциплин в %s", len(disciplines), file_path.name)

        # Шаг 2: Для каждой дисциплины — создаём чанк метаданных + разбиваем на разделы
        domain_chunks = []
        for disc_name, table_meta, disc_text in disciplines:
            # Чанк с метаданными дисциплины из таблицы
            if table_meta and len(table_meta) > 30:
                domain_chunks.append({
                    "text": f"Дисциплина: {disc_name}\nРаздел: метаданные\n\n{table_meta}",
                    "discipline_name": disc_name,
                    "section_type": "метаданные",
                })

            # Разбиваем текст по разделам
            if disc_text and disc_text.strip():
                sections = self._split_into_sections(disc_text)
                for section_type, section_text in sections:
                    if not section_text.strip() or len(section_text.strip()) < 30:
                        continue
                    # Для больших секций — подчанки по 1500 символов
                    if len(section_text) > 2000:
                        sub_chunks = self._split_long_section(section_text, max_size=1500, overlap=200)
                        for sub in sub_chunks:
                            domain_chunks.append({
                                "text": f"Дисциплина: {disc_name}\nРаздел: {section_type}\n\n{sub}",
                                "discipline_name": disc_name,
                                "section_type": section_type,
                            })
                    else:
                        domain_chunks.append({
                            "text": f"Дисциплина: {disc_name}\nРаздел: {section_type}\n\n{section_text.strip()}",
                            "discipline_name": disc_name,
                            "section_type": section_type,
                        })

        logger.info("H4: создано %s доменных чанков из %s дисциплин", len(domain_chunks), len(disciplines))
        return domain_chunks

    @staticmethod
    def _extract_discipline_name_from_table(table) -> Optional[str]:
        """Извлекает название дисциплины из таблицы метаданных ПУД."""
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if len(cells) >= 2 and cells[0] == "Название":
                name = cells[1].strip()
                if name and len(name) > 2:
                    return name
        return None

    @staticmethod
    def _table_to_text(table) -> str:
        """Конвертирует таблицу метаданных дисциплины в текст."""
        rows = []
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if len(cells) >= 2 and cells[0]:
                rows.append(f"{cells[0]}: {cells[1]}")
        return "\n".join(rows)

    def _split_pud_by_tables(self, doc) -> List[tuple]:
        """
        Разбивает ПУД по таблицам метаданных (поле 'Название').
        Возвращает [(disc_name, table_meta_text, paragraphs_text), ...]
        """
        from docx.oxml.ns import qn

        body = doc.element.body
        elements = list(body)

        # Шаг 1: Найти индексы таблиц и извлечь названия дисциплин
        table_data = []  # [(element_index, discipline_name, table_meta_text)]
        table_idx = 0
        for i, el in enumerate(elements):
            if el.tag == qn('w:tbl'):
                if table_idx < len(doc.tables):
                    table_obj = doc.tables[table_idx]
                    disc_name = self._extract_discipline_name_from_table(table_obj)
                    if disc_name:
                        meta_text = self._table_to_text(table_obj)
                        table_data.append((i, disc_name, meta_text))
                table_idx += 1

        if not table_data:
            return []

        logger.info("H4: найдено %s таблиц с 'Название' дисциплины", len(table_data))

        # Шаг 2: Для каждой дисциплины собрать параграфы между таблицами
        disciplines = []
        for j, (tbl_idx, disc_name, meta_text) in enumerate(table_data):
            # Конец = начало следующей таблицы с 'Название' или конец документа
            if j + 1 < len(table_data):
                end_idx = table_data[j + 1][0]
            else:
                end_idx = len(elements)

            # Собираем параграфы между текущей таблицей и следующей
            parts = []
            for k in range(tbl_idx + 1, end_idx):
                el = elements[k]
                if el.tag == qn('w:p'):
                    texts = [t.text for t in el.iter(qn('w:t')) if t.text]
                    text = ''.join(texts).strip()
                    if text:
                        parts.append(text)

            disc_text = "\n\n".join(parts)
            disciplines.append((disc_name, meta_text, disc_text))

        return disciplines

    @staticmethod
    def _split_into_disciplines_regex(paragraphs: List[str]) -> List[tuple]:
        """Fallback: разбивает параграфы по regex-паттернам заголовков."""
        disciplines = []
        current_name = None
        current_parts = []

        for para in paragraphs:
            stripped = para.strip()
            if not stripped:
                continue

            disc_name = None
            for pattern in DISCIPLINE_START_PATTERNS:
                m = pattern.match(stripped)
                if m:
                    disc_name = m.group(1).strip()
                    break

            if disc_name:
                if current_name and current_parts:
                    disciplines.append((current_name, "", "\n\n".join(current_parts)))
                current_name = disc_name
                current_parts = [stripped]
            else:
                current_parts.append(stripped)

        if current_name and current_parts:
            disciplines.append((current_name, "", "\n\n".join(current_parts)))

        return disciplines

    @staticmethod
    def _split_into_sections(text: str) -> List[tuple]:
        """Разбивает текст дисциплины на разделы по паттернам."""
        # Находим все позиции разделов
        section_positions = []
        for pattern, section_type in SECTION_PATTERNS:
            for m in pattern.finditer(text):
                section_positions.append((m.start(), section_type))

        if not section_positions:
            # Нет явных разделов — весь текст как один чанк
            return [("общее", text)]

        # Сортируем по позиции
        section_positions.sort(key=lambda x: x[0])

        sections = []
        # Текст до первого раздела
        if section_positions[0][0] > 50:
            sections.append(("метаданные", text[:section_positions[0][0]]))

        # Разбиваем по разделам
        for i, (pos, sec_type) in enumerate(section_positions):
            end = section_positions[i + 1][0] if i + 1 < len(section_positions) else len(text)
            section_text = text[pos:end]
            sections.append((sec_type, section_text))

        return sections

    @staticmethod
    def _split_long_section(text: str, max_size: int = 1500, overlap: int = 200) -> List[str]:
        """Разбивает длинный раздел на подчанки с overlap."""
        chunks = []
        start = 0
        while start < len(text):
            end = start + max_size
            chunk = text[start:end]
            chunks.append(chunk)
            start = end - overlap
        return chunks

    # ── Парсинг таблицы УП (PDF) ──────────────────────────────────────

    # ── Известные блоки УП (spaceless → нормализованное имя) ─────────
    _KNOWN_BLOCKS = {
        "major": "Major",
        "minor": "Minor",
        "базовыйпрофессиональный": "Базовый профессиональный",
        "вариативныйпрофессиональный": "Вариативный профессиональный",
        "вариативныепрофессиональныедисциплины": "Вариативный профессиональный",
        "вариативныедисциплины": "Вариативные дисциплины",
        "обязательныедисциплины": "Обязательные дисциплины",
        "дисциплиныповыбору": "Дисциплины по выбору",
        "модульгиа": "Модуль ГИА",
        "модуль\"гиа\"": "Модуль ГИА",
        "модуль\"маголего\"": "Модуль МагоЛего",
        "модуль\"ключевыесеминары\"": "Модуль Ключевые семинары",
        "маголего": "Модуль МагоЛего",
        "ниид": "НИИД",
        "гиа": "ГИА",
        "вкр": "ВКР",
        "экзамены": "Экзамены",
        "dataculture": "Data Culture",
        "обязательныепроекты": "Обязательные проекты",
        "проектыповыбору": "Проекты по выбору",
        "профессиональная": "Профессиональная практика",
        "научно-исследовательская": "Научно-исследовательская",
        "научно-исследовательскаяпрактика": "Научно-исследовательская практика",
        "проектнаяпрактика": "Проектная практика",
        "профессиональнаяпрактика": "Профессиональная практика",
        "блокисследовательскихсеминаров": "Блок исследовательских семинаров",
        "семинарнаставника": "Семинар наставника",
        "дополнительныедисциплиныдоц": "Дополнительные дисциплины ДОЦ",
        "дополнительныефакультативныеучебныедисциплины": "Дополнительные факультативные дисциплины",
        "научно-исследовательскиесеминары": "Научно-исследовательские семинары",
        # ИК trajectories
        "обязательныедисциплинытраекториикоммуникационныйконсалтинг": "Обязательные дисциплины траектории Коммуникационный консалтинг",
        "обязательныедисциплинытраекторииуправлениебрендомистратегическиекоммуникации": "Обязательные дисциплины траектории Управление брендом и стратегические коммуникации",
        "коммуникационныйконсалтинг": "Коммуникационный консалтинг",
        "управлениебрендомистратегическиекоммуникации": "Управление брендом и стратегические коммуникации",
    }

    # Известные специализации РИСО (spaceless → нормальное имя)
    _KNOWN_SPECIALIZATIONS = {
        "связисобщественностью": "Связи с общественностью",
        "коммуникациивцифровойсреде": "Коммуникации в цифровой среде",
        "реклама": "Реклама",
        "исследованиявкоммуникациях": "Исследования в коммуникациях",
        "управлениебрендомработодателя": "Управление брендом работодателя",
        "культураикоммуникации": "Культура и коммуникации",
        "управлениесоциальнымипроектами": "Управление социальными проектами",
        "маркетинговыекоммуникации": "Маркетинговые коммуникации",
        # СПК specializations
        "арт-дирекшнистратегиибрендинга": "Арт-дирекшн и стратегии брендинга",
        "коммуникациивгейминге,интерактивныхиинновационныхформатах": "Коммуникации в гейминге и инновационных форматах",
        "продюсированиеиивентменеджмент": "Продюсирование и ивент менеджмент",
    }

    def _normalize_fragmented(self, text: str) -> str:
        """Убирает все пробелы из фрагментированного текста pdfplumber."""
        return re.sub(r'\s+', '', text).lower()

    def _resolve_block_name(self, fragmented: str) -> str:
        """Определяет нормализованное имя блока из фрагментированного текста."""
        key = self._normalize_fragmented(fragmented)
        for pattern, label in self._KNOWN_BLOCKS.items():
            if pattern in key:
                return label
        return fragmented  # fallback: вернуть как есть

    def _resolve_specialization_name(self, fragmented: str) -> Optional[str]:
        """Извлекает имя специализации из фрагментированного текста."""
        no_spaces = self._normalize_fragmented(fragmented)

        # Убираем случайные вставки вроде "1)" перед "пециализация"
        no_spaces = re.sub(r'\d+\)', '', no_spaces)

        # Проверяем: содержит ли текст слово "специализ" (в любом виде)
        if "специализ" not in no_spaces:
            return None

        # Ищем паттерн: специализация"ИМЯ"
        m = re.search(r'специализация[«"""](.*?)[»"""]', no_spaces)
        if not m:
            # Fallback: ищем "дисциплиныспециализации" + имя
            m = re.search(r'специализации[«"""](.*?)[»"""]', no_spaces)
        if m:
            raw = m.group(1)
            # Проверяем в справочнике
            for key, label in self._KNOWN_SPECIALIZATIONS.items():
                if key == raw:
                    return label
            # Если не в справочнике — возвращаем raw (spaceless)
            logger.debug("UP: неизвестная специализация (spaceless): %s", raw)
            return raw

        # Крайний fallback: текст содержит "специализ" и кавычки,
        # но слова перемешаны pdfplumber → ищем по вхождению ключей справочника
        for key, label in self._KNOWN_SPECIALIZATIONS.items():
            if key in no_spaces:
                return label

        logger.debug("UP: не удалось извлечь специализацию из: %s", no_spaces[:80])
        return "специализация"  # generic fallback

    def parse_up_table(self, file_path, education_level: str = "бакалавриат") -> List[Dict[str, Any]]:
        """
        Парсит таблицу Учебного Плана из PDF через pdfplumber.

        Бакалавриат (19 столбцов): col[1-8] = имя, col[9] = тип(О/В), col[10] = кредиты,
            cols[11-14] = распределение по курсам 1-4, col[15] = компетенции
        Магистратура (17 столбцов): cols[11-12] = курсы 1-2, col[13] = компетенции

        Строки-заголовки (блоки/специализации) → контекст block и specialization.
        Дисциплины: col[0] начинается с цифры.

        Returns: список словарей с полями:
            name, type, credits, course, competency_codes, block, specialization
        """
        file_path = Path(file_path) if not isinstance(file_path, Path) else file_path
        is_bachelor = education_level == "бакалавриат"
        year_cols = [11, 12, 13, 14] if is_bachelor else [11, 12]
        comp_col = 15 if is_bachelor else 13

        disciplines = []
        current_block = ""
        current_specialization = ""

        try:
            with pdfplumber.open(file_path) as pdf:
                for page in pdf.pages:
                    tables = page.extract_tables()
                    for table in tables:
                        if not table or len(table[0]) < 10:
                            continue
                        for row in table:
                            if not row or len(row) < comp_col + 1:
                                continue

                            col0 = str(row[0]).strip() if row[0] else ""
                            # Объединяем столбцы 1-8 (merged cells в PDF)
                            name_parts = [str(c) if c else "" for c in row[1:9]]
                            name_joined = " ".join(name_parts).strip()
                            name_joined = re.sub(r'\s+', ' ', name_joined).strip()

                            if not name_joined or name_joined.startswith("Федеральн") or \
                               name_joined.startswith("Наименование") or name_joined.startswith("№"):
                                continue

                            # ─── Строка дисциплины (col0 = номер) ───
                            if col0 and col0[0].isdigit():
                                dtype = str(row[9]).strip() if row[9] else ""
                                credits_str = str(row[10]).strip() if row[10] else ""
                                credits = None
                                if credits_str:
                                    try:
                                        credits = float(credits_str.replace(",", "."))
                                    except ValueError:
                                        pass

                                # Определяем курс по распределению кредитов
                                course = None
                                for yi, yc in enumerate(year_cols):
                                    val = str(row[yc]).strip() if row[yc] else ""
                                    if val and val not in ("0", "0,00", ""):
                                        course = yi + 1
                                        break

                                # Компетенции
                                comp_text = str(row[comp_col]).strip() if row[comp_col] else ""
                                comp_text = comp_text.replace("\n", ", ")
                                comp_codes = re.findall(
                                    r'[А-ЯA-Z]{2,}-\d+(?:\.\w+)?', comp_text
                                )

                                disciplines.append({
                                    "name": name_joined,
                                    "type": dtype,       # О=обязательная, В=по выбору
                                    "credits": credits,
                                    "course": course,
                                    "competency_codes": comp_codes,
                                    "block": current_block,
                                    "specialization": current_specialization,
                                })

                            # ─── Строка заголовка блока/специализации ───
                            else:
                                if not name_joined:
                                    continue

                                # Пропускаем итого-строку
                                no_sp = self._normalize_fragmented(name_joined)
                                if "всяобразовательная" in no_sp:
                                    continue

                                # Проверяем специализацию
                                spec_name = self._resolve_specialization_name(name_joined)
                                if spec_name:
                                    current_specialization = spec_name
                                    logger.debug("UP: специализация = %s", current_specialization)
                                    continue

                                # Иначе это блок
                                current_block = self._resolve_block_name(name_joined)

        except Exception as e:
            logger.error("Ошибка парсинга УП PDF %s: %s", file_path.name, e)
            return []

        logger.info("UP: %s → %s дисциплин, %s компетенций-связей",
                     file_path.name, len(disciplines),
                     sum(len(d["competency_codes"]) for d in disciplines))
        return disciplines

    def _generate_doc_id(self, file_path: Path, document_type: str) -> str:
        """Генерирует уникальный ID документа."""
        content = f"{document_type}_{file_path.name}_{file_path.stat().st_mtime}"
        return hashlib.md5(content.encode()).hexdigest()

    def chunk_text(self, text: str, chunk_size: int = 1000,
                   chunk_overlap: int = 200) -> List[Dict[str, Any]]:
        """Разбивает текст на чанки для векторного поиска."""
        chunks = []
        start = 0
        while start < len(text):
            end = start + chunk_size
            chunk_text = text[start:end]
            chunks.append({"text": chunk_text, "start": start, "end": end})
            start = end - chunk_overlap
        return chunks
