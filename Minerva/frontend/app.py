"""Streamlit веб-интерфейс для HSE RAG System"""
import streamlit as st
import requests
import os
import time
from typing import List, Dict
import base64


# Конфигурация
BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000")
AUTH_USERNAME = os.getenv("AUTH_USERNAME", "admin")
AUTH_PASSWORD = os.getenv("AUTH_PASSWORD", "admin123")


def init_session_state():
    """Инициализирует состояние сессии"""
    if "authenticated" not in st.session_state:
        st.session_state.authenticated = False
    if "conversation_id" not in st.session_state:
        st.session_state.conversation_id = None
    if "messages" not in st.session_state:
        st.session_state.messages = []
    if "documents" not in st.session_state:
        st.session_state.documents = []
    if "comparison_mode" not in st.session_state:
        st.session_state.comparison_mode = False


def authenticate(username: str, password: str) -> bool:
    """Проверяет авторизацию"""
    try:
        response = requests.get(
            f"{BACKEND_URL}/health",
            auth=(username, password),
            timeout=5
        )
        return response.status_code == 200
    except Exception:
        return False


def upload_document(file, document_type: str, username: str, password: str) -> Dict:
    """Загружает документ на сервер"""
    try:
        files = {"file": (file.name, file.getvalue(), file.type)}
        data = {"document_type": document_type}

        response = requests.post(
            f"{BACKEND_URL}/api/documents/upload",
            files=files,
            data=data,
            auth=(username, password),
            timeout=60
        )
        response.raise_for_status()
        return {"success": True, "data": response.json()}
    except Exception as e:
        return {"success": False, "error": str(e)}


def get_documents(username: str, password: str) -> List[Dict]:
    """Получает список документов"""
    try:
        response = requests.get(
            f"{BACKEND_URL}/api/documents",
            auth=(username, password),
            timeout=10
        )
        response.raise_for_status()
        return response.json()
    except Exception:
        return []


def get_rag_mode(username: str, password: str) -> Dict:
    """Получает текущий режим RAG (agentic / classic / comparison)."""
    try:
        response = requests.get(
            f"{BACKEND_URL}/api/rag-mode",
            auth=(username, password),
            timeout=5
        )
        response.raise_for_status()
        return response.json()
    except Exception:
        return {"rag_mode": "classic", "label": "Классический RAG"}


def send_message(message: str, conversation_id: str, username: str, password: str) -> Dict:
    """Отправляет сообщение и получает ответ"""
    try:
        payload = {
            "message": message,
            "conversation_id": conversation_id
        }

        # В comparison mode увеличиваем таймаут (два провайдера параллельно)
        timeout = 180 if st.session_state.get("comparison_mode") else 60

        response = requests.post(
            f"{BACKEND_URL}/api/chat",
            json=payload,
            auth=(username, password),
            timeout=timeout
        )
        response.raise_for_status()
        return {"success": True, "data": response.json()}
    except Exception as e:
        return {"success": False, "error": str(e)}


def render_comparison_response(idx: int, message: dict):
    """Рендерит side-by-side сравнение двух LLM-ответов."""
    responses = message.get("responses", [])

    col_left, col_right = st.columns(2)

    for i, resp in enumerate(responses):
        col = col_left if i == 0 else col_right
        provider = resp.get("provider", "unknown")
        model = resp.get("model", "unknown")
        error = resp.get("error")
        text = resp.get("message", "")
        latency = resp.get("latency_ms")

        with col:
            latency_str = f" ({latency / 1000:.1f}s)" if latency else ""
            if provider == "ollama":
                st.markdown(f"### Ollama: {model}{latency_str}")
            else:
                st.markdown(f"### OpenAI: {model}{latency_str}")

            if error:
                st.error(f"Ошибка: {error}")
            elif text:
                st.markdown(text)
            else:
                st.warning("Пустой ответ")

    # Общие источники и фрагменты под колонками
    is_last = idx == len(st.session_state.messages) - 1
    if message.get("used_fragments"):
        with st.expander("Использованные фрагменты", expanded=is_last):
            for i, frag in enumerate(message["used_fragments"], 1):
                fname = frag.get("file_name", "-")
                score = frag.get("score", 0)
                preview = frag.get("preview", "")
                st.markdown(f"**{i}. {fname}** *(score: {score:.3f})*")
                st.text_area("", value=preview, height=100,
                             key=f"cmp_frag_{idx}_{i}", disabled=True,
                             label_visibility="collapsed")
    if message.get("sources"):
        with st.expander("Источники"):
            for source in message["sources"]:
                st.text(source)


def render_single_response(idx: int, message: dict):
    """Рендерит ответ одного провайдера (существующая логика)."""
    with st.chat_message("assistant"):
        st.markdown(message["content"])
        if message.get("used_fragments"):
            is_last = idx == len(st.session_state.messages) - 1
            with st.expander("Использованные фрагменты", expanded=is_last):
                for i, frag in enumerate(message["used_fragments"], 1):
                    fname = frag.get("file_name", "-")
                    score = frag.get("score", 0)
                    preview = frag.get("preview", "")
                    st.markdown(f"**{i}. {fname}** *(релевантность: {score:.3f}, меньше - лучше)*")
                    st.text_area("", value=preview, height=100, key=f"frag_{idx}_{i}", disabled=True, label_visibility="collapsed")
                    st.caption("---")
        if message.get("sources"):
            with st.expander("Источники (файлы)"):
                for source in message["sources"]:
                    st.text(source)


def main():
    """Главная функция приложения"""
    st.set_page_config(
        page_title="HSE RAG System",
        page_icon="📚",
        layout="wide"
    )

    init_session_state()

    # Авторизация
    if not st.session_state.authenticated:
        st.title("Авторизация")
        st.markdown("---")

        col1, col2, col3 = st.columns([1, 2, 1])
        with col2:
            username = st.text_input("Имя пользователя", value=AUTH_USERNAME)
            password = st.text_input("Пароль", type="password", value=AUTH_PASSWORD)

            if st.button("Войти", type="primary", use_container_width=True):
                if authenticate(username, password):
                    st.session_state.authenticated = True
                    st.session_state.username = username
                    st.session_state.password = password
                    st.session_state.documents = get_documents(username, password)
                    st.rerun()
                else:
                    st.error("Неверное имя пользователя или пароль")

        return

    # Режим RAG (загружаем при входе)
    if "rag_mode_info" not in st.session_state:
        st.session_state.rag_mode_info = get_rag_mode(
            st.session_state.username,
            st.session_state.password
        )
        st.session_state.comparison_mode = (
            st.session_state.rag_mode_info.get("rag_mode") == "comparison"
        )

    # Основной интерфейс
    st.title("HSE RAG System - Proof of Concept")
    rag_label = st.session_state.rag_mode_info.get("label", "Классический RAG")
    st.caption(f"**Режим:** {rag_label}")
    st.markdown("Вопросно-ответная система для методологов Школы коммуникаций ВШЭ")

    # Автоматическая загрузка документов при первом открытии
    if "documents_loaded" not in st.session_state:
        st.session_state.documents = get_documents(
            st.session_state.username,
            st.session_state.password
        )
        st.session_state.documents_loaded = True

    # Боковая панель
    with st.sidebar:
        st.header("Управление документами")
        rag_mode = st.session_state.rag_mode_info.get("rag_mode", "classic")
        if rag_mode == "comparison":
            st.success("Режим: **Сравнение Ollama vs OpenAI**")
            st.caption("Каждый вопрос отправляется обоим провайдерам")
        elif rag_mode == "agentic":
            st.info("Режим: **Агентский RAG**")
        else:
            st.info("Режим: **Классический RAG**")

        # Загрузка документов
        st.subheader("Загрузить документ")
        document_type = st.selectbox(
            "Тип документа",
            ["pud", "op", "up"],
            help="pud - Программа учебной дисциплины, op - Образовательная программа, up - Учебный план"
        )

        uploaded_file = st.file_uploader(
            "Выберите файл",
            type=["docx", "pdf", "xlsx"],
            help="Поддерживаемые форматы: .docx, .pdf, .xlsx"
        )

        if uploaded_file is not None:
            if st.button("Загрузить", type="primary", use_container_width=True):
                with st.spinner("Загрузка и индексация документа..."):
                    result = upload_document(
                        uploaded_file,
                        document_type,
                        st.session_state.username,
                        st.session_state.password
                    )

                    if result["success"]:
                        st.success(f"Документ '{uploaded_file.name}' успешно загружен!")
                        st.session_state.documents = get_documents(
                            st.session_state.username,
                            st.session_state.password
                        )
                    else:
                        st.error(f"Ошибка: {result.get('error', 'Неизвестная ошибка')}")

        st.markdown("---")

        # Список документов
        st.subheader("Загруженные документы")
        col1, col2 = st.columns(2)
        with col1:
            if st.button("Обновить", use_container_width=True):
                st.session_state.documents = get_documents(
                    st.session_state.username,
                    st.session_state.password
                )
                st.rerun()

        if st.session_state.documents:
            st.success(f"Загружено документов: {len(st.session_state.documents)}")
            for doc in st.session_state.documents:
                with st.expander(f"{doc['file_name']}", expanded=False):
                    st.caption(f"**Тип:** {doc['document_type']}")
                    st.caption(f"**ID:** {doc['id'][:8]}...")
                    st.caption(f"**Дата:** {doc.get('upload_date', 'Неизвестно')[:10]}")
                    if doc.get('indexed'):
                        st.success("Проиндексирован")
        else:
            st.info("Документы не загружены")
            st.caption("Загрузите документы через форму выше или используйте скрипт load_test_data.sh")

        st.markdown("---")

        # Выход
        if st.button("Выйти", use_container_width=True):
            st.session_state.authenticated = False
            st.session_state.messages = []
            st.session_state.conversation_id = None
            st.rerun()

    # Основная область - чат
    st.header("Чат с системой")

    # Приветственное сообщение
    if not st.session_state.messages:
        with st.chat_message("assistant"):
            st.markdown("Привет! Я помощник для работы с учебно-методической документацией.")
            st.markdown("Задайте вопрос о загруженных документах, и я помогу найти нужную информацию.")
            if st.session_state.comparison_mode:
                st.info("Режим сравнения: ваш вопрос будет отправлен одновременно в Ollama (Llama) и OpenAI (GPT-5.2). Ответы будут показаны рядом.")
            st.info("Используйте примеры вопросов ниже или задайте свой вопрос в поле ввода.")

    # Отображение истории сообщений
    if st.session_state.messages:
        st.markdown("### История диалога")
        chat_container = st.container()
        with chat_container:
            for idx, message in enumerate(st.session_state.messages):
                if message["role"] == "user":
                    with st.chat_message("user"):
                        st.markdown(message["content"])
                elif message["role"] == "assistant":
                    if message.get("comparison"):
                        # Side-by-side comparison
                        render_comparison_response(idx, message)
                    else:
                        # Одиночный ответ
                        render_single_response(idx, message)
        st.markdown("---")

    # Вопросы из ТЗ (Приложение 1)
    tz_questions = [
        "Выгрузить дисциплины указанных ОП, скомпоновав их по предметным областям, указанным в ОС и УП.",
        "Выгрузить из учебных планов текущего учебного года (2025/2026) список дисциплин, имеющих в учебном плане статус «для всех кампусов НИУ ВШЭ». Каждая дисциплина должна сопровождаться наименованием образовательной программы, уровнем образования, курсом, модулем/модулями реализации.",
        "Выгрузить программы всех дисциплин конкретной ОП, в которых используются количественные методы (из ПУДов) или формируется определённый планируемый результат обучения (из ПУДов) или формируется определённая профессиональная/общепрофессиональная компетенция (ПУДы + учебные планы).",
        "Выгрузить список дисциплин 2-го модуля текущего учебного года, в которых есть блокирующие элементы контроля с указанием формата: устный/письменный, информацией в графе «описание», статуса: учебный период/10 дней до сессии/сессия и правилами пересдачи.",
        "Выгрузить список дисциплин всех специализаций по конкретной ОП, объединив их по специализациям с указание курсов/модулей/реализации, формируемых ПРО и компетенций.",
        "Выгрузить список дисциплин конкретной ОП, входящих в блок «Базовый профессиональный major»/ «вариативный профессиональный major»/ «Практика».",
        "Выгрузить список дисциплин с программами, в которых формируются определённые цифровые компетенции – по списку ключевых слов. Дисциплины должны сопровождаться курсом, годом набора, модулем реализации, аннотацией, темами, ПРО в которых найдены ключевые слова.",
        "Выгрузить список дисциплин с указанием ОП, курса и модуля реализации, в которых есть формы контроля с весом 0,3 и более, у которых проставлена отметка «возможность пересдачи - да».",
        "Выгрузить список дисциплин, которые изучили студенты к определённому модулю и курсу.",
        "Выгрузить список дисциплин, с указанием ОП, курса и модуля, в которых предусмотрен «Экзамен». Добавить в этот список модуль и период проведения Экзамена: «в сессию» или «за 10 дней до сессии».",
        "После изменений в учебном плане по СЗ слетала формула в программе дисциплины в системе ПУД 2.0. Необходимо найти архивную версию утверждённой/опубликованной программы текущего учебного года и восстановить по ней формулу оценивания в дисциплине в конструкторе ПУД 2.0.",
        "Студенты 3-го курса ОП «Стратегия и продюсирование в коммуникациях» написали в СОП, что в дисциплине 2-го модуля есть дублирование материалов уже пройденных дисциплин. Найти дублирование.",
        "Проанализировать и визуализировать динамику по оценкам конкретных дисциплин на конкретной ОП (инфляции, изменению средних баллов, проценту оценок «отлично», «хорошо» и т.д.).",
        "Проанализировать и визуализировать динамику результатов студенческой оценки преподавания по конкретным дисциплинам/преподавателям за несколько циклов реализации.",
        "Проанализировать и визуализировать информацию по кол-ву приглашенных преподавателей на разных ОП/в разные годы. Соотнести со средними баллами по дисциплинам и результатами СОП.",
        "Соотнести образовательный стандарт, паспорт ОП и учебный план, визуализировать по заданным условиям.",
        "Составить визуализацию учебных планов студентов определённого года набора по заданным условиям."
    ]

    if not st.session_state.messages:
        st.markdown("---")
        st.subheader("Вопросы из ТЗ для тестирования")
        st.caption("17 типов вопросов из Приложения 1 технического задания")

        for i, question in enumerate(tz_questions, 1):
            with st.expander(f"Вопрос {i}", expanded=False):
                st.markdown(f"**{question}**")
                if st.button(f"Задать вопрос {i}", key=f"tz_question_{i}", use_container_width=True):
                    st.session_state.messages.append({
                        "role": "user",
                        "content": question
                    })
                    st.rerun()

        st.markdown("---")

    # Поле ввода
    user_input = st.chat_input("Задайте вопрос о документах...")

    if user_input:
        st.session_state.messages.append({
            "role": "user",
            "content": user_input
        })
        st.rerun()

    # Обработка незавершенного запроса (после rerun)
    if st.session_state.messages and len(st.session_state.messages) > 0:
        last_message = st.session_state.messages[-1]
        if last_message["role"] == "user":
            with st.chat_message("assistant"):
                with st.status("Обработка запроса...", expanded=True) as status:
                        if st.session_state.comparison_mode:
                            st.write("**Этап 1/3:** Поиск релевантной информации в документах...")
                            progress_bar = st.progress(10, text="Поиск в документах...")
                            time.sleep(0.5)
                            st.write("**Этап 2/3:** Генерация ответов от Ollama и OpenAI параллельно...")
                            st.write("*Это может занять до 2-3 минут*")
                        else:
                            st.write("**Этап 1/3:** Поиск релевантной информации в документах...")
                            progress_bar = st.progress(10, text="Поиск в документах...")
                            time.sleep(0.5)
                            st.write("**Этап 2/3:** Генерация ответа с помощью LLM...")
                            st.write("*Это может занять 30-120 секунд*")

                        progress_bar.progress(30, text="Генерация ответа...")

                        try:
                            response = send_message(
                                last_message["content"],
                                st.session_state.conversation_id or "",
                                st.session_state.username,
                                st.session_state.password
                            )

                            st.write("**Этап 3/3:** Форматирование ответа...")
                            progress_bar.progress(90, text="Форматирование ответа...")
                            time.sleep(0.3)

                            if response["success"]:
                                data = response["data"]

                                progress_bar.progress(100, text="Готово!")
                                st.write("**Готово!**")
                                time.sleep(0.5)

                                st.session_state.conversation_id = data["conversation_id"]

                                if st.session_state.comparison_mode and "responses" in data:
                                    # Comparison mode: сохраняем оба ответа
                                    st.session_state.messages.append({
                                        "role": "assistant",
                                        "comparison": True,
                                        "responses": data["responses"],
                                        "sources": data.get("sources", []),
                                        "used_fragments": data.get("used_fragments") or [],
                                    })
                                else:
                                    # Single mode
                                    st.session_state.messages.append({
                                        "role": "assistant",
                                        "content": data.get("message", ""),
                                        "sources": data.get("sources", []),
                                        "used_fragments": data.get("used_fragments") or [],
                                    })

                                status.update(label="Ответ готов!", state="complete")
                            else:
                                error_msg = f"Ошибка: {response.get('error', 'Не удалось получить ответ')}"
                                progress_bar.progress(100, text="Ошибка")
                                st.error("Ошибка при обработке запроса")

                                st.session_state.messages.append({
                                    "role": "assistant",
                                    "content": error_msg
                                })

                                status.update(label="Ошибка", state="error")
                        except Exception as e:
                            error_msg = f"Ошибка: {str(e)}"
                            progress_bar.progress(100, text="Ошибка")
                            st.error("Ошибка при обработке запроса")

                            st.session_state.messages.append({
                                "role": "assistant",
                                "content": error_msg
                            })

                            status.update(label="Ошибка", state="error")

            time.sleep(1)
            st.rerun()

    # Вопросы из ТЗ (свернуто, если есть история)
    if st.session_state.messages:
        st.markdown("---")
        with st.expander("Вопросы из ТЗ для тестирования (17 типов)", expanded=False):
            for i, question in enumerate(tz_questions, 1):
                st.markdown(f"**{i}.** {question}")
                if st.button(f"Задать вопрос {i}", key=f"tz_question_history_{i}", use_container_width=True):
                    st.session_state.messages.append({
                        "role": "user",
                        "content": question
                    })
                    st.rerun()


if __name__ == "__main__":
    main()
