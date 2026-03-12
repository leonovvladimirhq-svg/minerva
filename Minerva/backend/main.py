"""Главный файл FastAPI приложения"""
import logging
import asyncio
from concurrent.futures import ThreadPoolExecutor
import time as time_module
from fastapi import FastAPI, UploadFile, File, Form, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from typing import List, Optional, Union
import uuid
import os
from datetime import datetime

from backend.config import settings, setup_logging
from backend.app.rag.agent import run_agentic_rag

logger = setup_logging(settings.log_level)
from backend.app.models import (
    ChatRequest, ChatResponse, DocumentInfo, IndexStatus, UsedFragment,
    ComparisonChatResponse, ProviderResponse
)
from backend.app.document_loader import DocumentLoader
from backend.app.rag.pipeline import RAGPipeline
from backend.app.rag.llm_service import LLMService
from backend.app.auth import verify_credentials
from backend.app.structured_store import (
    init_db, get_db_stats, get_or_create_program, upsert_discipline,
    add_assessment_element, set_grading_formula, add_learning_outcome,
    get_disciplines_by_program, get_disciplines_before, format_disciplines_table,
    get_discipline_with_details, get_or_create_competency, link_discipline_competency,
)
from backend.app.rag.question_classifier import classify_question
from backend.app.rag.duplication_detector import DuplicationDetector

app = FastAPI(
    title="HSE RAG System API",
    description="API для вопросно-ответной системы методологов ШК ВШЭ",
    version="0.2.0"
)


# ── H1: Извлечение метаданных из имени файла ──────────────────────────

PROGRAM_META = {
    "РИСО": {"program_name": "РИСО", "education_level": "бакалавриат", "full_name": "Реклама и связи с общественностью"},
    "ГЦК": {"program_name": "ГЦК", "education_level": "бакалавриат", "full_name": "Глобальные цифровые коммуникации"},
    "СПК": {"program_name": "СПК", "education_level": "бакалавриат", "full_name": "Стратегия и продюсирование в коммуникациях"},
    "ИК": {"program_name": "ИК", "education_level": "магистратура", "full_name": "Интегрированные коммуникации"},
    "КвГСиНКО": {"program_name": "КвГСиНКО", "education_level": "магистратура", "full_name": "КвГСиНКО"},
    "КВГСиНКО": {"program_name": "КвГСиНКО", "education_level": "магистратура", "full_name": "КвГСиНКО"},
    "УСК": {"program_name": "УСК", "education_level": "магистратура", "full_name": "Управление стратегическими коммуникациями"},
    "ЦКиПА": {"program_name": "ЦКиПА", "education_level": "магистратура", "full_name": "Цифровые коммуникации и продуктовая аналитика"},
}


def extract_metadata_from_filename(filename: str, document_type: str) -> dict:
    """Извлекает program_name, education_level, academic_year из имени файла."""
    meta = {"document_type": document_type}
    # Определяем программу
    for key, info in PROGRAM_META.items():
        if key in filename:
            meta["program_name"] = info["program_name"]
            meta["education_level"] = info["education_level"]
            break
    # Определяем учебный год
    import re
    year_match = re.search(r'(20\d{2})[- ]*(20\d{2})', filename)
    if year_match:
        meta["academic_year"] = f"{year_match.group(1)}-{year_match.group(2)}"
    elif re.search(r'(20\d{2})', filename):
        meta["academic_year"] = re.search(r'(20\d{2})', filename).group(1)
    return meta


def _populate_structured_store(domain_chunks: list, program_name: str, education_level: str):
    """H6: Заполняет structured_store из доменных чанков ПУД."""
    import re as _re
    if not program_name:
        logger.warning("H6: program_name пуст, пропускаем structured_store")
        return
    try:
        prog_id = get_or_create_program(
            name=program_name,
            education_level=education_level,
        )
        disc_cache = {}  # discipline_name -> discipline_id

        for chunk in domain_chunks:
            disc_name = chunk.get("discipline_name", "")
            section = chunk.get("section_type", "")
            text = chunk.get("text", "")

            if not disc_name:
                continue

            # Создаём/получаем дисциплину
            if disc_name not in disc_cache:
                disc_id = upsert_discipline(prog_id, disc_name)
                disc_cache[disc_name] = disc_id
            disc_id = disc_cache[disc_name]

            # Парсим раздел «оценивание» и «элементы_контроля» для assessment_elements
            if section in ("оценивание", "элементы_контроля"):
                _parse_assessment_from_text(disc_id, text)

            # Парсим раздел «формула» для grading_formulas
            if section == "формула":
                # Берём всё после "Формула" как текст формулы
                formula_text = text.strip()
                if formula_text and len(formula_text) > 10:
                    set_grading_formula(disc_id, formula_text)

        logger.info("H6: Structured store заполнен для программы %s: %s дисциплин",
                     program_name, len(disc_cache))
    except Exception as e:
        logger.warning("H6: Ошибка при заполнении structured_store: %s", e)


def _parse_assessment_from_text(disc_id: int, text: str):
    """Извлекает элементы контроля из текста раздела оценивания."""
    import re as _re
    lines = text.split("\n")
    for line in lines:
        line = line.strip()
        if not line or len(line) < 5:
            continue
        # Ищем паттерны элементов контроля:
        # "Экзамен (0.4, блокирующий)" или "Домашнее задание | 0.2 | письменный"
        # Универсальный: ищем название и вес
        weight_match = _re.search(r'(\d[.,]\d+)', line)
        weight = None
        if weight_match:
            weight = float(weight_match.group(1).replace(",", "."))

        blocking = bool(_re.search(r'блокирующ', line, _re.IGNORECASE))
        retake = bool(_re.search(r'пересдач', line, _re.IGNORECASE))

        # Определяем имя элемента — берём текст до первой цифры или до |
        name_match = _re.match(r'^[\s\-•]*([А-Яа-яЁёA-Za-z\s]{4,})', line)
        if name_match and weight is not None:
            elem_name = name_match.group(1).strip()
            # Не добавляем строки-заголовки
            if any(skip in elem_name.lower() for skip in ["элемент", "название", "оценк", "форма контроля"]):
                continue
            try:
                add_assessment_element(
                    disc_id, elem_name, weight=weight,
                    blocking=blocking, retake=retake,
                )
            except Exception:
                pass  # Дубликаты или ошибки — пропускаем


def _populate_from_up(file_path: str, program_name: str, education_level: str, full_name: str = ""):
    """H6: Парсит УП PDF и записывает дисциплины/компетенции в structured_store."""
    if not program_name:
        logger.warning("H6: program_name пуст, пропускаем UP parsing")
        return
    try:
        prog_id = get_or_create_program(
            name=program_name,
            education_level=education_level,
            full_name=full_name,
        )
        disciplines = document_loader.parse_up_table(file_path, education_level)
        if not disciplines:
            logger.warning("H6: не удалось распарсить УП %s", file_path)
            return

        disc_count = 0
        comp_links = 0
        for d in disciplines:
            campus_status = None
            if d["type"] == "О":
                campus_status = "обязательная"
            elif d["type"] == "В":
                campus_status = "по выбору"

            disc_id = upsert_discipline(
                prog_id, d["name"],
                course=d["course"],
                credits=d["credits"],
                block=d["block"] or None,
                specialization=d["specialization"] or None,
                campus_status=campus_status,
            )
            disc_count += 1

            for code in d["competency_codes"]:
                comp_id = get_or_create_competency(prog_id, code)
                link_discipline_competency(disc_id, comp_id)
                comp_links += 1

        logger.info("H6: UP %s → %d дисциплин, %d связей компетенций",
                     program_name, disc_count, comp_links)
    except Exception as e:
        logger.warning("H6: Ошибка при парсинге UP: %s", e)


@app.on_event("startup")
async def startup_event():
    """Инициализация при старте: structured_store + очистка дубликатов"""
    logger.info("Backend HSE RAG запущен (логи в реальном времени)")
    # H6: Инициализируем SQLite структурированное хранилище
    try:
        init_db()
        stats = get_db_stats()
        logger.info("H6: Structured store stats: %s", stats)
    except Exception as e:
        logger.warning("H6: Не удалось инициализировать structured_store: %s", e)
    cleanup_duplicates_in_store()


# CORS middleware для работы с frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # В PoC разрешаем все источники
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Инициализация компонентов
document_loader = DocumentLoader(settings.data_dir)
rag_pipeline = RAGPipeline()
llm_service = LLMService()

# Хранилище документов в памяти (для PoC)
documents_store: dict = {}
conversations: dict = {}


def cleanup_duplicates_in_store():
    """Очищает documents_store от дубликатов, оставляя только самые свежие версии"""
    count = len(documents_store)
    logger.debug("cleanup_duplicates_in_store: documents_store содержит %s документов", count)
    if not documents_store:
        logger.debug("documents_store пуст, выходим")
        return
    original_count = len(documents_store)
    unique_docs = {}
    for doc_id, doc_data in documents_store.items():
        key = (doc_data["file_name"], doc_data["document_type"])
        if key not in unique_docs:
            unique_docs[key] = (doc_id, doc_data)
        else:
            existing_date = datetime.fromisoformat(unique_docs[key][1]["upload_date"])
            new_date = datetime.fromisoformat(doc_data["upload_date"])
            if new_date > existing_date:
                unique_docs[key] = (doc_id, doc_data)
    documents_store.clear()
    for doc_id, doc_data in unique_docs.values():
        documents_store[doc_id] = doc_data
    if original_count != len(documents_store):
        logger.info("Очистка documents_store: было %s, стало %s уникальных документов", original_count, len(documents_store))
    else:
        logger.debug("documents_store уже содержит только уникальные документы: %s", len(documents_store))


@app.get("/")
async def root():
    """Корневой endpoint"""
    return {"message": "HSE RAG System API", "version": "0.1.0"}


@app.get("/health")
async def health_check():
    """Проверка здоровья системы"""
    return {
        "status": "healthy",
        "vector_db_ready": rag_pipeline.vector_store is not None
    }


@app.get("/api/rag-mode")
async def get_rag_mode(username: str = Depends(verify_credentials)):
    """Возвращает текущий режим RAG для отображения в интерфейсе."""
    if getattr(settings, "comparison_mode", False):
        return {"rag_mode": "comparison", "label": "Сравнение: Ollama vs OpenAI"}
    if getattr(settings, "agentic_rag_enabled", False) and settings.llm_provider == "ollama":
        return {"rag_mode": "agentic", "label": "Агентский RAG"}
    return {"rag_mode": "classic", "label": "Классический RAG"}


@app.post("/api/documents/upload")
async def upload_document(
    file: UploadFile = File(...),
    document_type: str = Form("pud"),
    username: str = Depends(verify_credentials)
):
    """
    Загружает и индексирует документ
    
    Args:
        file: Загружаемый файл
        document_type: Тип документа (op, up, pud)
        username: Имя пользователя (из авторизации)
    """
    if document_type not in ["op", "up", "pud"]:
        raise HTTPException(
            status_code=400,
            detail="Недопустимый тип документа. Используйте: op, up, pud"
        )
    
    # Сохраняем файл во временную папку
    temp_dir = f"/tmp/hse_rag_uploads"
    os.makedirs(temp_dir, exist_ok=True)
    temp_path = os.path.join(temp_dir, file.filename)
    
    try:
        # Сохраняем загруженный файл
        with open(temp_path, "wb") as f:
            content = await file.read()
            f.write(content)
        
        # Загружаем и парсим документ
        doc_data = document_loader.load_document(
            temp_path,
            document_type,
            metadata={
                "uploaded_by": username,
                "original_filename": file.filename
            }
        )
        
        # Проверяем, не существует ли уже такой документ
        # Проверяем по имени файла и типу документа
        existing_doc_id = None
        for doc_id, stored_doc in list(documents_store.items()):
            if (stored_doc["file_name"] == doc_data["file_name"] and 
                stored_doc["document_type"] == doc_data["document_type"]):
                existing_doc_id = doc_id
                break
        
        if existing_doc_id:
            # Документ уже существует - удаляем старый и добавляем новый (обновление)
            # Удаляем старые чанки из векторной БД
            rag_pipeline.delete_document(existing_doc_id)
            # Удаляем из хранилища
            del documents_store[existing_doc_id]
        
        # H1: Обогащаем метаданные из имени файла
        enriched_meta = extract_metadata_from_filename(file.filename, document_type)

        # H4: Получаем доменные чанки для ПУД (если есть)
        domain_chunks = doc_data.get("domain_chunks", None)
        if domain_chunks:
            logger.info("H4: Получено %s доменных чанков для %s", len(domain_chunks), file.filename)

        # Индексируем документ с обогащёнными метаданными и доменными чанками
        chunk_metadata = {
            "file_name": doc_data["file_name"],
            "document_type": document_type,  # Используем переданный тип, не дефолт
            "upload_date": doc_data["upload_date"],
            **enriched_meta,
            **doc_data["metadata"]
        }
        rag_pipeline.index_document(
            doc_data["id"],
            doc_data["text"],
            chunk_metadata,
            domain_chunks=domain_chunks,
        )

        # H6: Заполняем structured_store для ПУД документов
        if document_type == "pud" and domain_chunks:
            _populate_structured_store(
                domain_chunks,
                enriched_meta.get("program_name", ""),
                enriched_meta.get("education_level", ""),
            )

        # H6: Для УП — парсим таблицу и записываем дисциплины/компетенции
        if document_type == "up" and doc_data["file_path"].endswith(".pdf"):
            _populate_from_up(
                doc_data["file_path"],
                enriched_meta.get("program_name", ""),
                enriched_meta.get("education_level", "бакалавриат"),
                enriched_meta.get("full_name", ""),
            )
        
        documents_store[doc_data["id"]] = doc_data
        cleanup_duplicates_in_store()
        logger.info("upload: загружен document_id=%s file_name=%s type=%s", doc_data["id"][:8], doc_data["file_name"], document_type)
        return {
            "message": "Документ успешно загружен и проиндексирован",
            "document_id": doc_data["id"],
            "file_name": doc_data["file_name"]
        }
    except Exception as e:
        logger.exception("upload: ошибка загрузки %s: %s", file.filename, e)
        raise HTTPException(
            status_code=500,
            detail=f"Ошибка при загрузке документа: {str(e)}"
        )
    finally:
        # Удаляем временный файл
        if os.path.exists(temp_path):
            os.remove(temp_path)


@app.get("/api/documents", response_model=List[DocumentInfo])
async def list_documents(username: str = Depends(verify_credentials)):
    """Возвращает список загруженных документов (только уникальные)"""
    logger.debug("list_documents: documents_store содержит %s документов", len(documents_store))
    unique_docs = {}
    for doc_id, doc_data in list(documents_store.items()):
        key = (doc_data["file_name"], doc_data["document_type"])
        if key not in unique_docs:
            unique_docs[key] = (doc_id, doc_data)
        else:
            try:
                existing_date = datetime.fromisoformat(unique_docs[key][1]["upload_date"])
                new_date = datetime.fromisoformat(doc_data["upload_date"])
                if new_date > existing_date:
                    unique_docs[key] = (doc_id, doc_data)
            except (ValueError, KeyError):
                pass
    logger.debug("list_documents: возвращаем %s уникальных документов", len(unique_docs))
    documents = []
    for doc_id, doc_data in unique_docs.values():
        documents.append(DocumentInfo(
            id=doc_id,
            file_name=doc_data["file_name"],
            document_type=doc_data["document_type"],
            upload_date=datetime.fromisoformat(doc_data["upload_date"]),
            metadata=doc_data["metadata"],
            indexed=True
        ))
    return documents


# Thread pool для параллельного вызова провайдеров в comparison mode
_executor = ThreadPoolExecutor(max_workers=2)


def _build_structured_context(question: str) -> str:
    """
    Классифицирует вопрос и формирует структурированный контекст из SQLite.
    Для Q5/Q9 — таблица дисциплин из учебного плана.
    Возвращает строку для prepend к RAG-контексту (или пустую строку).
    """
    classification = classify_question(question)
    logger.info("Question classification: type=%s program=%s course=%s module=%s disc=%s",
                classification.question_type, classification.program_name,
                classification.course, classification.module,
                classification.discipline_name)

    if classification.question_type == "general":
        return ""

    if not classification.program_name:
        logger.info("Structured context skipped: program not detected")
        return ""

    try:
        if classification.question_type == "q5":
            # Полный список дисциплин программы (опционально по курсу)
            discs = get_disciplines_by_program(
                classification.program_name,
                course=classification.course,
            )
            if discs:
                table = format_disciplines_table(discs)
                # Compact mode для больших таблиц (>8000 символов)
                if len(table) > 8000:
                    table = format_disciplines_table(discs, compact=True)
                    logger.info("Q5: переключен на compact режим (%d символов → %d)", len(format_disciplines_table(discs)), len(table))
                header = f"Список дисциплин программы {classification.program_name}"
                if classification.course:
                    header += f" ({classification.course} курс)"
                return (
                    f"СТРУКТУРИРОВАННЫЕ ДАННЫЕ ИЗ УЧЕБНОГО ПЛАНА:\n\n"
                    f"### {header}\n\n{table}\n\n"
                    f"---\n"
                )

        elif classification.question_type == "q9":
            # Дисциплины, изученные до определённого курса/модуля
            course = classification.course or 4
            module = classification.module or 4
            discs = get_disciplines_before(
                classification.program_name,
                course=course,
                module=module,
            )
            if discs:
                table = format_disciplines_table(discs)
                if len(table) > 8000:
                    table = format_disciplines_table(discs, compact=True)
                return (
                    f"СТРУКТУРИРОВАННЫЕ ДАННЫЕ ИЗ УЧЕБНОГО ПЛАНА:\n\n"
                    f"### Дисциплины программы {classification.program_name}, "
                    f"изученные к {course} курсу {module} модулю\n\n{table}\n\n"
                    f"---\n"
                )

        elif classification.question_type in ("q12", "q13"):
            # Для Q12/Q13 — запускаем детектор дублирования
            is_detailed = classification.question_type == "q13"
            if classification.discipline_name:
                details = get_discipline_with_details(
                    classification.discipline_name,
                    classification.program_name,
                )
                if details and details.get("course"):
                    # Получаем ранее изученные дисциплины
                    before = get_disciplines_before(
                        classification.program_name,
                        course=details["course"],
                        module=4,
                    )
                    if before:
                        detector = DuplicationDetector(
                            rag_pipeline,
                            similarity_threshold=0.70 if is_detailed else 0.75,
                        )

                        if is_detailed:
                            # Q13: детальный анализ с аннотациями и ПРО
                            report = detector.detect_detailed(
                                discipline_name=classification.discipline_name,
                                program_name=classification.program_name,
                                before_disciplines=before,
                            )
                            dup_context = report.to_detailed_context_string()
                        else:
                            # Q12: базовый анализ пересечений
                            report = detector.detect(
                                discipline_name=classification.discipline_name,
                                program_name=classification.program_name,
                                before_disciplines=before,
                            )
                            dup_context = report.to_context_string()

                        # Инфо о дисциплине
                        disc_info = (
                            f"### Дисциплина: {details['discipline']}\n"
                            f"- Курс: {details.get('course', '?')}, Кредиты: {details.get('credits', '?')}\n"
                            f"- Блок: {details.get('block', '-')}\n"
                            f"- Компетенции: {details.get('competencies', '-')}\n"
                        )

                        # Для Q13 — элементы контроля
                        assessment_info = ""
                        if is_detailed and details.get("assessment_elements"):
                            ae_lines = ["### Элементы контроля\n"]
                            for ae in details["assessment_elements"]:
                                blocking = " (блокирующий)" if ae.get("blocking") else ""
                                ae_lines.append(
                                    f"- {ae['name']}: вес {ae.get('weight', '?')}{blocking}"
                                )
                            assessment_info = "\n".join(ae_lines) + "\n"

                        return (
                            f"СТРУКТУРИРОВАННЫЕ ДАННЫЕ ДЛЯ АНАЛИЗА ДУБЛИРОВАНИЯ:\n\n"
                            f"{disc_info}\n{assessment_info}\n{dup_context}\n\n---\n"
                        )
            # Fallback — просто предоставляем info о дисциплине
            if classification.discipline_name:
                details = get_discipline_with_details(
                    classification.discipline_name,
                    classification.program_name,
                )
                if details:
                    return (
                        f"СТРУКТУРИРОВАННЫЕ ДАННЫЕ:\n\n"
                        f"Дисциплина: {details['discipline']}\n"
                        f"Курс: {details.get('course', '?')}, Кредиты: {details.get('credits', '?')}\n"
                        f"Компетенции: {details.get('competencies', '-')}\n\n---\n"
                    )

    except Exception as e:
        logger.warning("Ошибка формирования structured context: %s", e)

    return ""


@app.post("/api/chat")
async def chat(
    request: ChatRequest,
    username: str = Depends(verify_credentials)
) -> Union[ChatResponse, ComparisonChatResponse]:
    """
    Обрабатывает запрос пользователя и генерирует ответ.
    В comparison mode возвращает ответы от обоих провайдеров (Ollama и OpenAI).
    """
    conversation_id = request.conversation_id or str(uuid.uuid4())
    if conversation_id not in conversations:
        conversations[conversation_id] = []

    conversations[conversation_id].append({
        "role": "user",
        "content": request.message
    })

    logger.info("chat: запрос conversation_id=%s message_len=%s comparison=%s",
                conversation_id[:8], len(request.message), settings.comparison_mode)

    try:
        # ── Классификация вопроса + структурированный контекст ──
        structured_ctx = _build_structured_context(request.message)
        if structured_ctx:
            logger.info("Structured context injected: %d chars", len(structured_ctx))

        # RAG-контекст: один раз, общий для всех провайдеров
        try:
            context, used_fragments_raw, sources = rag_pipeline.get_context_and_fragments(
                request.message, k=8, preview_len=350
            )
            used_fragments = [UsedFragment(**f) for f in used_fragments_raw]
        except Exception as e:
            logger.exception("Ошибка при получении контекста: %s", e)
            context = "Контекст не найден. В документах нет релевантной информации для данного запроса."
            sources = []
            used_fragments = []

        # Prepend структурированный контекст к RAG-контексту
        if structured_ctx:
            context = structured_ctx + "\n\nДОПОЛНИТЕЛЬНЫЙ КОНТЕКСТ ИЗ ДОКУМЕНТОВ:\n\n" + context

        if settings.comparison_mode:
            return await _handle_comparison_mode(
                request, context, sources, used_fragments, conversation_id
            )
        else:
            return await _handle_single_mode(
                request, context, sources, used_fragments, conversation_id
            )
    except Exception as e:
        logger.exception("Ошибка при генерации ответа: %s", e)
        raise HTTPException(
            status_code=500,
            detail=f"Ошибка при генерации ответа: {str(e)}"
        )


async def _handle_single_mode(request, context, sources, used_fragments, conversation_id):
    """Классический режим: один провайдер."""
    history = conversations[conversation_id][:-1]

    if settings.agentic_rag_enabled and settings.llm_provider == "ollama":
        response_text, agent_sources, agent_fragments_raw = run_agentic_rag(
            query=request.message,
            rag_pipeline=rag_pipeline,
            llm_service=llm_service,
            conversation_history=history,
            max_steps=settings.agent_max_steps,
            k=8, preview_len=350,
        )
        used_frags = [UsedFragment(**f) for f in agent_fragments_raw] if agent_fragments_raw else None
        sources = agent_sources
    else:
        response_text = llm_service.generate_response(
            request.message, context, history, conversation_id
        )
        used_frags = used_fragments if used_fragments else None

    conversations[conversation_id].append({
        "role": "assistant", "content": response_text
    })

    return ChatResponse(
        message=response_text,
        sources=sources,
        used_fragments=used_frags,
        conversation_id=conversation_id
    )


async def _handle_comparison_mode(request, context, sources, used_fragments, conversation_id):
    """Side-by-side: вызывает Ollama и OpenAI параллельно, возвращает оба ответа."""
    history = conversations[conversation_id][:-1]
    loop = asyncio.get_event_loop()

    def _call_provider(provider: str) -> ProviderResponse:
        model_name = (settings.llm_model if provider == "ollama"
                      else getattr(settings, 'openai_model', 'gpt-5.2'))
        start = time_module.monotonic()
        try:
            text = llm_service.generate_response_for_provider(
                provider=provider,
                query=request.message,
                context=context,
                conversation_history=history,
                conversation_id=conversation_id,
            )
            elapsed = int((time_module.monotonic() - start) * 1000)
            return ProviderResponse(
                provider=provider, model=model_name,
                message=text, latency_ms=elapsed
            )
        except Exception as e:
            elapsed = int((time_module.monotonic() - start) * 1000)
            logger.exception("comparison: %s failed: %s", provider, e)
            return ProviderResponse(
                provider=provider, model=model_name,
                message="", error=str(e), latency_ms=elapsed
            )

    # Параллельный вызов обоих провайдеров
    ollama_future = loop.run_in_executor(_executor, _call_provider, "ollama")
    openai_future = loop.run_in_executor(_executor, _call_provider, "openai")

    results = await asyncio.gather(ollama_future, openai_future, return_exceptions=True)

    provider_responses = []
    for r in results:
        if isinstance(r, Exception):
            provider_responses.append(ProviderResponse(
                provider="unknown", model="unknown",
                message="", error=str(r)
            ))
        else:
            provider_responses.append(r)

    # Сохраняем первый успешный ответ в историю
    for pr in provider_responses:
        if pr.message and not pr.error:
            conversations[conversation_id].append({
                "role": "assistant", "content": pr.message
            })
            break

    return ComparisonChatResponse(
        responses=provider_responses,
        sources=sources,
        used_fragments=used_fragments if used_fragments else None,
        conversation_id=conversation_id,
    )


@app.get("/api/structured-store/stats")
async def structured_store_stats(username: str = Depends(verify_credentials)):
    """H6: Статистика по структурированному хранилищу."""
    try:
        stats = get_db_stats()
        return {"status": "ok", "stats": stats}
    except Exception as e:
        return {"status": "error", "error": str(e)}


@app.get("/api/index/status", response_model=IndexStatus)
async def get_index_status(username: str = Depends(verify_credentials)):
    """Возвращает статус индексации"""
    total = len(documents_store)
    indexed = sum(1 for doc in documents_store.values() if doc.get("indexed", False))
    
    return IndexStatus(
        total_documents=total,
        indexed_documents=indexed,
        status="ready" if indexed == total else "indexing"
    )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=settings.backend_port)
