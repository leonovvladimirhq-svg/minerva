"""Агентский RAG: ReAct-цикл с инструментом поиска по документам."""
import logging
import re
from typing import List, Dict, Any, Optional, Tuple

from backend.config import settings

logger = logging.getLogger("backend.rag.agent")

# Максимальная длина Observation в контексте (чтобы не переполнять окно модели)
OBSERVATION_MAX_CHARS = 6000


def _parse_action(text: str) -> Optional[str]:
    """
    Извлекает поисковый запрос из строки вида:
    Action: search_documents("запрос") или search_documents("запрос")
    Возвращает None, если не найдено.
    """
    # Ищем search_documents("...") — допускаем кавычки "" внутри через негативный lookbehind
    m = re.search(
        r'search_documents\s*\(\s*["\']([^"\']*)["\']\s*\)',
        text,
        re.IGNORECASE | re.DOTALL,
    )
    if m:
        return m.group(1).strip()
    # Вариант: Action: search_documents("...")
    m = re.search(
        r'Action:\s*search_documents\s*\(\s*["\']([^"\']*)["\']\s*\)',
        text,
        re.IGNORECASE | re.DOTALL,
    )
    if m:
        return m.group(1).strip()
    return None


def _parse_answer(text: str) -> Optional[str]:
    """
    Извлекает финальный ответ после Answer: или Ответ:.
    Приоритет: если есть Answer/Ответ — считаем ответ завершённым.
    """
    for marker in ("Answer:", "Ответ:", "answer:", "ответ:"):
        idx = text.find(marker)
        if idx != -1:
            return text[idx + len(marker) :].strip()
    return None


def run_agentic_rag(
    query: str,
    rag_pipeline,
    llm_service,
    conversation_history: Optional[List[Dict[str, str]]] = None,
    max_steps: Optional[int] = None,
    k: int = 8,
    preview_len: int = 350,
) -> Tuple[str, List[str], List[Dict[str, Any]]]:
    """
    Запускает агентский RAG: цикл ReAct с инструментом search_documents.
    
    Returns:
        (response_text, sources, used_fragments)
        sources — список строк (имена источников)
        used_fragments — список {"file_name", "preview", "score"} для UI
    """
    max_steps = max_steps or getattr(settings, "agent_max_steps", 5)
    all_sources: List[str] = []
    all_fragments: List[Dict[str, Any]] = []
    seen_source_keys: set = set()

    system_prompt = (
        "Ты помощник для методологов Школы коммуникаций ВШЭ. Ты отвечаешь на вопросы по учебно-методическим документам.\n\n"
        "У тебя есть инструмент поиска по документам. Формат работы:\n\n"
        "1. Для поиска выведи ТОЛЬКО одну строку:\n"
        '   Action: search_documents("твой поисковый запрос")\n\n'
        "2. После этого ты получишь Observation с результатами поиска.\n"
        "3. Можешь вызвать поиск несколько раз с разными запросами.\n"
        "4. Когда у тебя достаточно информации, выведи ТОЛЬКО одну строку:\n"
        "   Answer: твой развёрнутый ответ пользователю на русском языке\n\n"
        "ВАЖНО:\n"
        "- После получения Observation ты ОБЯЗАН вывести либо Action: (для нового поиска), либо Answer: (для финального ответа)\n"
        "- Не пиши ничего кроме Action: или Answer: в начале строки\n"
        "- Финальный ответ (после Answer:) пиши только на русском языке\n"
        "- Если в документах нет информации — так и скажи в Answer:\n\n"
        "Пример:\n"
        "Пользователь: Какие дисциплины есть в программе РИСО?\n"
        "Ты: Action: search_documents(\"РИСО дисциплины\")\n"
        "Observation: [результаты поиска]\n"
        "Ты: Answer: В программе РИСО есть следующие дисциплины: [список на основе Observation]"
    )

    messages: List[Dict[str, str]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"Вопрос пользователя: {query}\n\nСначала подумай: нужен ли поиск по документам? Если да — выведи Action: search_documents(\"...\"). Если можешь ответить без поиска (например, приветствие) — выведи Answer: ..."},
    ]

    last_response_text = ""
    for step in range(max_steps):
        logger.info("agent step %s/%s", step + 1, max_steps)
        logger.debug("agent: отправляем %s сообщений в LLM", len(messages))
        response_text = llm_service.generate_from_messages(messages)
        last_response_text = response_text
        logger.info("agent: получен ответ от LLM, len=%s", len(response_text or ""))
        logger.debug("agent: превью ответа: %s", (response_text or "")[:200])
        
        if not response_text or not response_text.strip():
            logger.warning("agent: пустой ответ от модели на шаге %s", step + 1)
            break

        # Приоритет у Answer: если есть — завершаем
        answer = _parse_answer(response_text)
        if answer is not None:
            logger.info("agent: получен Answer, завершаем. Answer len=%s", len(answer))
            return answer, _dedupe_sources(all_sources), _dedupe_fragments_list(all_fragments)

        search_query = _parse_action(response_text)
        if search_query is None:
            # Нет ни Answer, ни Action — возможно модель не поняла формат
            logger.warning("agent: не распознан ни Action, ни Answer на шаге %s. Ответ: %s", step + 1, response_text[:300])
            # Если это не первый шаг и есть результаты поиска — попробуем явно попросить ответить
            if step > 0 and all_fragments:
                logger.info("agent: есть результаты поиска, но модель не выдала Answer. Пробуем явно попросить ответить.")
                messages.append({"role": "assistant", "content": response_text})
                messages.append({
                    "role": "user",
                    "content": "Ты получил результаты поиска выше. Теперь ОБЯЗАТЕЛЬНО выведи Answer: с твоим ответом пользователю на русском языке. Не пиши Action:, только Answer:"
                })
                continue
            # Иначе считаем последний вывод ответом
            return response_text.strip(), _dedupe_sources(all_sources), _dedupe_fragments_list(all_fragments)
        
        logger.info("agent: распознан Action с запросом: %s", search_query[:100])

        # Выполняем поиск
        try:
            context, fragments, sources = rag_pipeline.get_context_and_fragments(
                search_query, k=k, preview_len=preview_len
            )
            logger.info("agent: поиск выполнен, найдено fragments=%s sources=%s context_len=%s", 
                       len(fragments), len(sources), len(context))
        except Exception as e:
            logger.exception("agent: ошибка при поиске: %s", e)
            observation = "Ошибка при поиске по документам. Попробуй другой запрос или выведи Answer: с тем, что знаешь."
        else:
            observation = context
            if len(observation) > OBSERVATION_MAX_CHARS:
                observation = observation[: OBSERVATION_MAX_CHARS] + "\n\n[... обрезка ...]"
            for s in sources:
                if s not in all_sources:
                    all_sources.append(s)
            for f in fragments:
                key = f.get("file_name", "")
                if key and key not in seen_source_keys:
                    seen_source_keys.add(key)
                    all_fragments.append(f)
            
            # Если контекст пустой или "не найден" — явно указываем это
            if not observation or "не найден" in observation.lower() or "нет релевантной информации" in observation.lower():
                logger.info("agent: поиск не дал результатов")
                observation = "В документах не найдено релевантной информации по запросу. Если нужен другой поиск — выведи Action: search_documents(\"...\"). Если достаточно — выведи Answer: с сообщением что информации не найдено."

        # Добавляем в историю: ответ ассистента (с Action) и Observation
        messages.append({"role": "assistant", "content": response_text})
        observation_prompt = (
            f"Observation:\n{observation}\n\n"
            "ВАЖНО: Теперь ты ОБЯЗАН вывести ОДНУ из двух строк:\n"
            "- Если нужен ещё поиск: Action: search_documents(\"новый запрос\")\n"
            "- Если достаточно информации: Answer: твой ответ пользователю на русском языке\n"
            "Не пиши ничего другого, только Action: или Answer:"
        )
        messages.append({"role": "user", "content": observation_prompt})
        logger.debug("agent: добавлен Observation, len=%s", len(observation))

    # Исчерпаны шаги — возвращаем последний ответ или заглушку
    if last_response_text and last_response_text.strip():
        answer = _parse_answer(last_response_text)
        if answer:
            return answer, _dedupe_sources(all_sources), _dedupe_fragments_list(all_fragments)
        return last_response_text.strip(), _dedupe_sources(all_sources), _dedupe_fragments_list(all_fragments)
    return (
        "Не удалось сформировать ответ за отведённые шаги. Попробуйте переформулировать вопрос.",
        _dedupe_sources(all_sources),
        _dedupe_fragments_list(all_fragments),
    )


def _dedupe_sources(sources: List[str]) -> List[str]:
    """Дедупликация списка источников с сохранением порядка."""
    return list(dict.fromkeys(sources))


def _dedupe_fragments_list(fragments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Дедупликация фрагментов по file_name (первое вхождение)."""
    seen = set()
    out = []
    for f in fragments:
        fn = f.get("file_name", "")
        if fn and fn not in seen:
            seen.add(fn)
            out.append(f)
    return out
