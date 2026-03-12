"""H6: Структурированное хранилище (SQLite) для метаданных дисциплин.

Позволяет выполнять SQL-запросы для числовой фильтрации и агрегации,
которые невозможны через чисто векторный поиск.
"""
import sqlite3
import json
import logging
import os
from typing import List, Dict, Any, Optional

logger = logging.getLogger("backend.structured_store")

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "..", "data", "structured.db")


def get_db_path() -> str:
    path = os.path.abspath(DB_PATH)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return path


def init_db():
    """Создаёт таблицы, если их нет."""
    conn = sqlite3.connect(get_db_path())
    cur = conn.cursor()
    cur.executescript("""
        CREATE TABLE IF NOT EXISTS programs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            education_level TEXT,  -- бакалавриат / магистратура
            full_name TEXT,
            academic_year TEXT
        );

        CREATE TABLE IF NOT EXISTS disciplines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            program_id INTEGER REFERENCES programs(id),
            name TEXT NOT NULL,
            course INTEGER,
            module TEXT,
            block TEXT,
            specialization TEXT,
            credits REAL,
            control_form TEXT,  -- экзамен / зачёт
            campus_status TEXT,  -- обязательная / по выбору / для всех кампусов
            annotation TEXT,
            UNIQUE(program_id, name)
        );

        CREATE TABLE IF NOT EXISTS assessment_elements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            discipline_id INTEGER REFERENCES disciplines(id),
            name TEXT NOT NULL,
            weight REAL,
            format TEXT,  -- устный / письменный / ...
            blocking INTEGER DEFAULT 0,  -- 1 = блокирующий
            retake INTEGER DEFAULT 0,    -- 1 = возможность пересдачи
            period TEXT   -- учебный период / 10 дней до сессии / сессия
        );

        CREATE TABLE IF NOT EXISTS learning_outcomes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            discipline_id INTEGER REFERENCES disciplines(id),
            text TEXT NOT NULL,
            outcome_type TEXT  -- знает / умеет / владеет
        );

        CREATE TABLE IF NOT EXISTS competencies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            program_id INTEGER REFERENCES programs(id),
            code TEXT NOT NULL,
            description TEXT,
            UNIQUE(program_id, code)
        );

        CREATE TABLE IF NOT EXISTS discipline_competencies (
            discipline_id INTEGER REFERENCES disciplines(id),
            competency_id INTEGER REFERENCES competencies(id),
            PRIMARY KEY (discipline_id, competency_id)
        );

        CREATE TABLE IF NOT EXISTS grading_formulas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            discipline_id INTEGER REFERENCES disciplines(id) UNIQUE,
            formula_text TEXT NOT NULL
        );
    """)
    conn.commit()
    conn.close()
    logger.info("H6: SQLite structured_store инициализирован: %s", get_db_path())


def get_or_create_program(name: str, education_level: str = None,
                          full_name: str = None, academic_year: str = None) -> int:
    """Возвращает ID программы, создаёт если не существует."""
    conn = sqlite3.connect(get_db_path())
    cur = conn.cursor()
    cur.execute("SELECT id FROM programs WHERE name = ?", (name,))
    row = cur.fetchone()
    if row:
        prog_id = row[0]
    else:
        cur.execute(
            "INSERT INTO programs (name, education_level, full_name, academic_year) VALUES (?,?,?,?)",
            (name, education_level, full_name, academic_year)
        )
        prog_id = cur.lastrowid
        conn.commit()
    conn.close()
    return prog_id


def upsert_discipline(program_id: int, name: str, **kwargs) -> int:
    """Создаёт или обновляет дисциплину. Возвращает discipline_id."""
    conn = sqlite3.connect(get_db_path())
    cur = conn.cursor()
    cur.execute(
        "SELECT id FROM disciplines WHERE program_id = ? AND name = ?",
        (program_id, name)
    )
    row = cur.fetchone()
    if row:
        disc_id = row[0]
        # Обновляем
        sets = []
        vals = []
        for k, v in kwargs.items():
            if v is not None:
                sets.append(f"{k} = ?")
                vals.append(v)
        if sets:
            vals.append(disc_id)
            cur.execute(f"UPDATE disciplines SET {', '.join(sets)} WHERE id = ?", vals)
            conn.commit()
    else:
        cols = ["program_id", "name"] + [k for k, v in kwargs.items() if v is not None]
        placeholders = ["?"] * len(cols)
        vals = [program_id, name] + [v for k, v in kwargs.items() if v is not None]
        cur.execute(
            f"INSERT INTO disciplines ({', '.join(cols)}) VALUES ({', '.join(placeholders)})",
            vals
        )
        disc_id = cur.lastrowid
        conn.commit()
    conn.close()
    return disc_id


def add_assessment_element(discipline_id: int, name: str, weight: float = None,
                           format: str = None, blocking: bool = False,
                           retake: bool = False, period: str = None):
    """Добавляет элемент контроля для дисциплины."""
    conn = sqlite3.connect(get_db_path())
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO assessment_elements (discipline_id, name, weight, format, blocking, retake, period) "
        "VALUES (?,?,?,?,?,?,?)",
        (discipline_id, name, weight, format, 1 if blocking else 0, 1 if retake else 0, period)
    )
    conn.commit()
    conn.close()


def set_grading_formula(discipline_id: int, formula_text: str):
    """Устанавливает формулу оценивания для дисциплины."""
    conn = sqlite3.connect(get_db_path())
    cur = conn.cursor()
    cur.execute(
        "INSERT OR REPLACE INTO grading_formulas (discipline_id, formula_text) VALUES (?,?)",
        (discipline_id, formula_text)
    )
    conn.commit()
    conn.close()


def add_learning_outcome(discipline_id: int, text: str, outcome_type: str = None):
    """Добавляет планируемый результат обучения."""
    conn = sqlite3.connect(get_db_path())
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO learning_outcomes (discipline_id, text, outcome_type) VALUES (?,?,?)",
        (discipline_id, text, outcome_type)
    )
    conn.commit()
    conn.close()


# ── Запросы для RAG ──────────────────────────────────────────────────

def query_structured(sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
    """Выполняет произвольный SELECT-запрос и возвращает список словарей."""
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    try:
        cur.execute(sql, params)
        rows = [dict(r) for r in cur.fetchall()]
    except Exception as e:
        logger.error("H6: Ошибка SQL: %s | Query: %s", e, sql)
        rows = []
    conn.close()
    return rows


def find_disciplines_with_blocking_elements(program_name: str = None) -> List[Dict]:
    """Находит дисциплины с блокирующими элементами контроля."""
    sql = """
        SELECT d.name AS discipline, p.name AS program, p.education_level,
               ae.name AS element, ae.weight, ae.format, ae.period
        FROM assessment_elements ae
        JOIN disciplines d ON ae.discipline_id = d.id
        JOIN programs p ON d.program_id = p.id
        WHERE ae.blocking = 1
    """
    params = []
    if program_name:
        sql += " AND p.name = ?"
        params.append(program_name)
    sql += " ORDER BY p.name, d.name"
    return query_structured(sql, tuple(params))


def find_disciplines_with_high_weight_retake(min_weight: float = 0.3,
                                              program_name: str = None) -> List[Dict]:
    """Находит дисциплины с элементами контроля weight >= порога и возможностью пересдачи."""
    sql = """
        SELECT d.name AS discipline, p.name AS program, p.education_level,
               ae.name AS element, ae.weight, ae.format, ae.period
        FROM assessment_elements ae
        JOIN disciplines d ON ae.discipline_id = d.id
        JOIN programs p ON d.program_id = p.id
        WHERE ae.weight >= ? AND ae.retake = 1
    """
    params = [min_weight]
    if program_name:
        sql += " AND p.name = ?"
        params.append(program_name)
    sql += " ORDER BY p.name, d.name"
    return query_structured(sql, tuple(params))


def find_disciplines_with_exam(program_name: str = None) -> List[Dict]:
    """Находит дисциплины с экзаменом и период проведения."""
    sql = """
        SELECT d.name AS discipline, p.name AS program, p.education_level,
               d.course, d.module, ae.period
        FROM assessment_elements ae
        JOIN disciplines d ON ae.discipline_id = d.id
        JOIN programs p ON d.program_id = p.id
        WHERE LOWER(ae.name) LIKE '%экзамен%'
    """
    params = []
    if program_name:
        sql += " AND p.name = ?"
        params.append(program_name)
    sql += " ORDER BY p.name, d.name"
    return query_structured(sql, tuple(params))


def get_grading_formula(discipline_name: str, program_name: str = None) -> Optional[str]:
    """Возвращает формулу оценивания для дисциплины."""
    sql = """
        SELECT gf.formula_text, d.name, p.name AS program
        FROM grading_formulas gf
        JOIN disciplines d ON gf.discipline_id = d.id
        JOIN programs p ON d.program_id = p.id
        WHERE d.name LIKE ?
    """
    params = [f"%{discipline_name}%"]
    if program_name:
        sql += " AND p.name = ?"
        params.append(program_name)
    rows = query_structured(sql, tuple(params))
    if rows:
        return rows[0].get("formula_text")
    return None


def get_all_disciplines(program_name: str = None) -> List[Dict]:
    """Возвращает все дисциплины (опционально для конкретной программы)."""
    sql = """
        SELECT d.name AS discipline, p.name AS program, p.education_level,
               d.course, d.module, d.block, d.specialization, d.credits, d.control_form
        FROM disciplines d
        JOIN programs p ON d.program_id = p.id
    """
    params = []
    if program_name:
        sql += " WHERE p.name = ?"
        params.append(program_name)
    sql += " ORDER BY p.name, d.course, d.module, d.name"
    return query_structured(sql, tuple(params))


# ── Методологические запросы (Q5, Q9, Q12/Q13) ──────────────────────

def get_or_create_competency(program_id: int, code: str, description: str = None) -> int:
    """Создаёт или возвращает ID компетенции."""
    conn = sqlite3.connect(get_db_path())
    cur = conn.cursor()
    cur.execute("SELECT id FROM competencies WHERE program_id = ? AND code = ?",
                (program_id, code))
    row = cur.fetchone()
    if row:
        comp_id = row[0]
        if description:
            cur.execute("UPDATE competencies SET description = ? WHERE id = ?",
                        (description, comp_id))
            conn.commit()
    else:
        cur.execute(
            "INSERT INTO competencies (program_id, code, description) VALUES (?,?,?)",
            (program_id, code, description)
        )
        comp_id = cur.lastrowid
        conn.commit()
    conn.close()
    return comp_id


def link_discipline_competency(discipline_id: int, competency_id: int):
    """Связывает дисциплину с компетенцией (M2M)."""
    conn = sqlite3.connect(get_db_path())
    cur = conn.cursor()
    try:
        cur.execute(
            "INSERT OR IGNORE INTO discipline_competencies (discipline_id, competency_id) VALUES (?,?)",
            (discipline_id, competency_id)
        )
        conn.commit()
    except Exception:
        pass
    conn.close()


def get_disciplines_by_program(program_name: str, course: int = None) -> List[Dict]:
    """Q5: Полный список дисциплин программы с компетенциями.
    Опционально фильтрует по курсу."""
    sql = """
        SELECT d.id, d.name AS discipline, d.course, d.module, d.block,
               d.specialization, d.credits, d.campus_status, d.control_form,
               p.name AS program, p.education_level,
               GROUP_CONCAT(DISTINCT c.code) AS competencies
        FROM disciplines d
        JOIN programs p ON d.program_id = p.id
        LEFT JOIN discipline_competencies dc ON dc.discipline_id = d.id
        LEFT JOIN competencies c ON dc.competency_id = c.id
        WHERE p.name = ?
    """
    params = [program_name]
    if course is not None:
        sql += " AND d.course = ?"
        params.append(course)
    sql += " GROUP BY d.id ORDER BY d.course, CAST(d.module AS INTEGER), d.name"
    return query_structured(sql, tuple(params))


def get_disciplines_before(program_name: str, course: int, module: int = 4) -> List[Dict]:
    """Q9: Дисциплины, изученные ДО указанного курса/модуля.
    Логика: все дисциплины предыдущих курсов + текущий курс до указанного модуля."""
    sql = """
        SELECT d.id, d.name AS discipline, d.course, d.module, d.block,
               d.specialization, d.credits, d.campus_status,
               p.name AS program,
               GROUP_CONCAT(DISTINCT c.code) AS competencies
        FROM disciplines d
        JOIN programs p ON d.program_id = p.id
        LEFT JOIN discipline_competencies dc ON dc.discipline_id = d.id
        LEFT JOIN competencies c ON dc.competency_id = c.id
        WHERE p.name = ?
          AND (
            d.course < ?
            OR (d.course = ? AND CAST(COALESCE(d.module, '0') AS INTEGER) <= ?)
          )
        GROUP BY d.id
        ORDER BY d.course, CAST(d.module AS INTEGER), d.name
    """
    return query_structured(sql, (program_name, course, course, module))


def get_discipline_with_details(discipline_name: str, program_name: str) -> Optional[Dict]:
    """Полная информация о дисциплине с компетенциями и элементами контроля."""
    sql = """
        SELECT d.id, d.name AS discipline, d.course, d.module, d.block,
               d.specialization, d.credits, d.campus_status, d.control_form,
               d.annotation, p.name AS program, p.education_level,
               GROUP_CONCAT(DISTINCT c.code) AS competencies
        FROM disciplines d
        JOIN programs p ON d.program_id = p.id
        LEFT JOIN discipline_competencies dc ON dc.discipline_id = d.id
        LEFT JOIN competencies c ON dc.competency_id = c.id
        WHERE d.name = ? AND p.name = ?
        GROUP BY d.id
    """
    rows = query_structured(sql, (discipline_name, program_name))
    if not rows:
        # Fuzzy: попробуем LIKE
        sql2 = sql.replace("d.name = ?", "d.name LIKE ?")
        rows = query_structured(sql2, (f"%{discipline_name}%", program_name))
    if rows:
        result = rows[0]
        # Добавляем элементы контроля
        disc_id = result["id"]
        result["assessment_elements"] = query_structured(
            "SELECT name, weight, format, blocking, retake, period FROM assessment_elements WHERE discipline_id = ?",
            (disc_id,)
        )
        return result
    return None


def format_disciplines_table(disciplines: List[Dict], compact: bool = False) -> str:
    """Форматирует список дисциплин как Markdown-таблицу для LLM.

    Args:
        disciplines: список дисциплин из get_disciplines_by_program/get_disciplines_before
        compact: если True — сокращённый формат без компетенций, с обрезкой имён (экономия ~40%)
    """
    if not disciplines:
        return "Дисциплины не найдены."

    if compact:
        # Компактный формат: без компетенций, короткие имена
        lines = ["| № | К | М | Дисциплина | Кр | Тип |"]
        lines.append("|---|---|---|------------|-----|-----|")
        for i, d in enumerate(disciplines, 1):
            course = d.get("course") or "-"
            module = d.get("module") or "-"
            name = d.get("discipline", d.get("name", "?"))
            if len(name) > 40:
                name = name[:37] + "..."
            credits = d.get("credits") or "-"
            dtype = d.get("campus_status") or "-"
            if isinstance(dtype, str) and len(dtype) > 5:
                dtype = "О" if "обяз" in dtype.lower() else "В"
            lines.append(f"| {i} | {course} | {module} | {name} | {credits} | {dtype} |")
    else:
        # Полный формат
        lines = ["| № | Курс | Мод. | Дисциплина | Кредиты | Тип | Блок/Спец. | Компетенции |"]
        lines.append("|---|------|------|------------|---------|-----|------------|-------------|")
        for i, d in enumerate(disciplines, 1):
            course = d.get("course") or "-"
            module = d.get("module") or "-"
            name = d.get("discipline", d.get("name", "?"))
            credits = d.get("credits") or "-"
            dtype = d.get("campus_status") or "-"
            block = d.get("specialization") or d.get("block") or "-"
            comps = d.get("competencies") or "-"
            # Обрезаем длинные компетенции
            if isinstance(comps, str) and len(comps) > 60:
                comps = comps[:57] + "..."
            lines.append(f"| {i} | {course} | {module} | {name} | {credits} | {dtype} | {block} | {comps} |")

    lines.append(f"\nИтого: {len(disciplines)} дисциплин")
    return "\n".join(lines)


def get_db_stats() -> Dict[str, int]:
    """Статистика по заполненности структурированного хранилища."""
    conn = sqlite3.connect(get_db_path())
    cur = conn.cursor()
    stats = {}
    for table in ["programs", "disciplines", "assessment_elements",
                   "learning_outcomes", "grading_formulas",
                   "competencies", "discipline_competencies"]:
        try:
            cur.execute(f"SELECT COUNT(*) FROM {table}")
            stats[table] = cur.fetchone()[0]
        except Exception:
            stats[table] = 0
    conn.close()
    return stats
