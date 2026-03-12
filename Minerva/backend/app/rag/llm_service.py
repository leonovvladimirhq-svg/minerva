"""Сервис для работы с LLM"""
import logging
import re
from typing import Optional, Dict, List
import httpx
import json
from openai import OpenAI
from backend.config import settings

logger = logging.getLogger("backend.rag.llm_service")

# qwen3 thinking mode — модель выводит <think>...</think> перед ответом
_THINK_RE = re.compile(r'<think>.*?</think>\s*', re.DOTALL)


def _strip_think_tags(text: str) -> str:
    """Убирает <think>...</think> блоки из ответа (qwen3 thinking mode)."""
    return _THINK_RE.sub('', text).strip()


class LLMService:
    """Сервис для генерации ответов через LLM"""

    def __init__(self):
        self.provider = settings.llm_provider
        self.api_key = settings.llm_api_key
        self.model = settings.llm_model
        self.base_url = settings.llm_base_url
        self.ollama_base_url = getattr(settings, 'ollama_base_url', 'http://localhost:11434')
        self._agent_model = getattr(settings, 'agent_model', '') or self.model
        # OpenAI Chat Completions API state
        self._openai_client: Optional[OpenAI] = None
    
    def generate_from_messages(self, messages: List[Dict[str, str]]) -> str:
        """
        Генерирует ответ по списку сообщений (system/user/assistant).
        Подходит для агентского цикла с произвольной историей.
        Каждый элемент: {"role": "system"|"user"|"assistant", "content": "..."}.
        """
        if self.provider == "ollama":
            return self._ollama_chat(messages)
        # Fallback: собираем один промпт из сообщений
        return self._fallback_messages_to_prompt(messages)
    
    def _ollama_chat(self, messages: List[Dict[str, str]]) -> str:
        """Ollama /api/chat с произвольным списком сообщений."""
        model = self._agent_model
        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": 0.2,
                "num_predict": 3000,
                "num_ctx": settings.ollama_num_ctx,
            }
        }
        try:
            logger.debug("Ollama chat: model=%s messages_count=%s num_ctx=%s", model, len(messages), settings.ollama_num_ctx)
            with httpx.Client(timeout=300.0) as client:
                response = client.post(f"{self.ollama_base_url}/api/chat", json=payload)
                response.raise_for_status()
                result = response.json()
                if "message" in result and "content" in result["message"]:
                    return _strip_think_tags(result["message"]["content"] or "")
                if "response" in result:
                    return _strip_think_tags(result["response"] or "")
                raise RuntimeError(f"Неожиданный формат ответа от Ollama: {result}")
        except httpx.ConnectError:
            raise RuntimeError(
                "Не удалось подключиться к Ollama. Убедитесь, что Ollama запущен (ollama serve)."
            )
        except Exception as e:
            raise RuntimeError(f"Ошибка при обращении к Ollama: {e}")
    
    def _fallback_messages_to_prompt(self, messages: List[Dict[str, str]]) -> str:
        """Сводит сообщения к одному промпту и вызывает generate_response (для не-Ollama)."""
        parts = []
        for m in messages:
            role = m.get("role", "user")
            content = m.get("content", m.get("text", ""))
            if role == "system":
                parts.append(f"Инструкция: {content}")
            else:
                parts.append(f"{role}: {content}")
        prompt = "\n\n".join(parts)
        return self.generate_response(prompt, "", None)
    
    def generate_response(self, query: str, context: str,
                          conversation_history: Optional[list] = None,
                          conversation_id: Optional[str] = None) -> str:
        """
        Генерирует ответ на основе запроса и контекста

        Args:
            query: Вопрос пользователя
            context: Контекст из документов
            conversation_history: История диалога
            conversation_id: ID диалога (для OpenAI thread mapping)

        Returns:
            Сгенерированный ответ
        """
        logger.info("generate_response: provider=%s model=%s context_len=%s", self.provider, self.model, len(context or ""))
        if self.provider == "yandex_gpt":
            return self._generate_yandex_gpt(query, context, conversation_history)
        elif self.provider == "gigachat":
            return self._generate_gigachat(query, context, conversation_history)
        elif self.provider == "ollama":
            return self._generate_ollama(query, context, conversation_history)
        elif self.provider == "openai":
            return self._generate_openai(query, context, conversation_history, conversation_id)
        else:
            raise ValueError(f"Неподдерживаемый провайдер LLM: {self.provider}")
    
    def _generate_yandex_gpt(self, query: str, context: str, conversation_history: Optional[list] = None) -> str:
        """Генерация ответа через Yandex GPT"""
        prompt = self._build_prompt(query, context, conversation_history)
        
        headers = {
            "Authorization": f"Api-Key {self.api_key}",
            "Content-Type": "application/json"
        }
        
        payload = {
            "modelUri": f"gpt://{self.model}",
            "completionOptions": {
                "stream": False,
                "temperature": 0.3,
                "maxTokens": 2000
            },
            "messages": [
                {
                    "role": "system",
                    "text": "Ты помощник для методологов Школы коммуникаций ВШЭ. Ты помогаешь анализировать учебно-методическую документацию. Отвечай точно на основе предоставленного контекста. Если информации недостаточно, честно об этом скажи. Важно: всегда отвечай строго на русском языке, независимо от языка запроса или контекста."
                },
                {
                    "role": "user",
                    "text": prompt
                }
            ]
        }
        
        try:
            with httpx.Client(timeout=30.0) as client:
                response = client.post(self.base_url, headers=headers, json=payload)
                response.raise_for_status()
                result = response.json()
                return result["result"]["alternatives"][0]["message"]["text"]
        except Exception as e:
            raise RuntimeError(f"Ошибка при обращении к Yandex GPT: {e}")
    
    def _generate_gigachat(self, query: str, context: str, conversation_history: Optional[list] = None) -> str:
        """Генерация ответа через GigaChat"""
        # TODO: Реализовать интеграцию с GigaChat
        prompt = self._build_prompt(query, context, conversation_history)
        return f"[GigaChat] Ответ на вопрос: {query}\n\nКонтекст: {context[:200]}..."
    
    def _generate_ollama(self, query: str, context: str, conversation_history: Optional[list] = None) -> str:
        """Генерация ответа через локальную модель Ollama"""
        # Используем chat API для лучшей поддержки диалогов
        messages = []
        
        # Системный промпт: методолог ШК ВШЭ, только по контексту, на русском
        messages.append({
            "role": "system",
            "content": (
                "Ты — ассистент-методолог Школы коммуникаций НИУ ВШЭ. "
                "Отвечай ТОЛЬКО по тексту из документов, который тебе предоставлен ниже. "
                "Не придумывай и не добавляй общие знания.\n"
                "Если ответа нет в тексте — напиши ровно: В приведённых документах нет информации об этом.\n"
                "Пиши весь ответ только на русском языке. Никакого английского.\n\n"
                "Типы документов: ОП (образовательная программа, PDF) — цели, компетенции, паспорт ОП. "
                "УП (учебный план, PDF) — перечень дисциплин по курсам/модулям, блоки, специализации. "
                "ПУД (программа учебной дисциплины, DOCX) — аннотация, ПРО, темы, система оценивания "
                "(формула, элементы контроля, веса, пересдачи, блокирующие элементы).\n\n"
                "ВАЖНО: Если в контексте есть раздел 'СТРУКТУРИРОВАННЫЕ ДАННЫЕ ИЗ УЧЕБНОГО ПЛАНА', "
                "используй его как ОСНОВНОЙ и НАИБОЛЕЕ ТОЧНЫЙ источник для ответа. "
                "Это таблица дисциплин, извлечённая из учебного плана с указанием курса, модуля, "
                "кредитов, типа дисциплины, блока/специализации и компетенций.\n"
                "Если в контексте есть 'АНАЛИЗ ДУБЛИРОВАНИЯ' — интерпретируй его результаты.\n\n"
                "Указывай из каких документов взята информация. Структурируй ответ списками и таблицами."
            )
        })
        
        # История диалога (если есть)
        if conversation_history:
            for msg in conversation_history[-5:]:  # Берем последние 5 сообщений
                if msg["role"] in ["user", "assistant"]:
                    messages.append({
                        "role": msg["role"],
                        "content": msg["content"]
                    })
        
        context_length = len(context) if context else 0
        logger.debug("Ollama: контекст %s символов", context_length)
        if context_length > 0:
            logger.debug("Ollama: превью контекста: %s...", (context or "")[:300])
        if not context or context.strip() == "" or "Контекст не найден" in context or "нет релевантной информации" in context:
            logger.info("Ollama: контекст пустой или не найден, запрос без контекста")
            user_message = f"""Вопрос: {query}

В документах нет информации. Напиши: В приведённых документах нет информации об этом. Ответ только на русском."""
        else:
            # Вопрос в начале, контекст ниже, короткая инструкция в конце
            user_message = f"""Вопрос: {query}

Текст из документов (отвечай только по нему):

{context}

Ответь кратко по тексту выше. Если ответа нет в тексте — напиши: В приведённых документах нет информации об этом. Весь ответ на русском."""
        
        messages.append({
            "role": "user",
            "content": user_message
        })
        
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": 0.15,  # Строго следовать контексту и языку
                "num_predict": 3000,
                "num_ctx": settings.ollama_num_ctx,
            }
        }

        try:
            logger.info("Ollama: запрос к %s/api/chat model=%s num_ctx=%s", self.ollama_base_url, self.model, settings.ollama_num_ctx)
            with httpx.Client(timeout=300.0) as client:
                response = client.post(f"{self.ollama_base_url}/api/chat", json=payload)
                response.raise_for_status()
                result = response.json()
                if "message" in result and "content" in result["message"]:
                    text = _strip_think_tags(result["message"]["content"])
                    logger.info("Ollama: ответ получен, len=%s", len(text))
                    logger.debug("Ollama: превью ответа: %s...", text[:200] if text else "")
                    return text
                elif "response" in result:
                    text = _strip_think_tags(result["response"])
                    logger.info("Ollama: ответ получен (response), len=%s", len(text))
                    return text
                else:
                    raise RuntimeError(f"Неожиданный формат ответа от Ollama: {result}")
        except httpx.ConnectError:
            raise RuntimeError(
                "Не удалось подключиться к Ollama. Убедитесь, что Ollama запущен:\n"
                "1. Установите Ollama: https://ollama.ai\n"
                "2. Запустите: ollama serve\n"
                "3. Загрузите модель: ollama pull <model_name>"
            )
        except Exception as e:
            raise RuntimeError(f"Ошибка при обращении к Ollama: {e}")
    
    def _build_prompt(self, query: str, context: str, conversation_history: Optional[list] = None) -> str:
        """Строит промпт для LLM"""
        prompt_parts = [
            "Контекст из документов:",
            context,
            "\n---\n",
            "Вопрос пользователя:",
            query,
            "\n---\n",
            "Инструкция: Ответь на вопрос на основе предоставленного контекста. ",
            "Если в контексте нет нужной информации, честно скажи об этом. ",
            "Форматируй ответ структурированно (списки, таблицы в текстовом формате). ",
            "В конце ответа укажи источники информации. ",
            "Важно: отвечай строго на русском языке."
        ]
        
        if conversation_history:
            prompt_parts.insert(0, "История диалога:\n" + "\n".join([f"{msg['role']}: {msg['content']}" for msg in conversation_history[-3:]]) + "\n---\n")
        
        return "\n".join(prompt_parts)

    # ── OpenAI Chat Completions API ───────────────────────────────────

    @staticmethod
    def _build_openai_system_prompt() -> str:
        """Формирует системный промпт для OpenAI Chat Completions с логикой маршрутизации по типам вопросов."""
        return """Ты — ассистент-методолог Школы коммуникаций НИУ ВШЭ. Ты помогаешь методологам находить информацию в учебно-методической документации: ОП (образовательные программы), УП (учебные планы) и ПУД (программы учебных дисциплин).

Всегда отвечай строго на русском языке. Не придумывай информацию, которой нет в предоставленном контексте. Если информации недостаточно — честно скажи об этом.

## Программы Школы коммуникаций

Бакалавриат: РИСО (Реклама и связи с общественностью), ГЦК (Глобальные цифровые коммуникации), СПК (Стратегия и продюсирование в коммуникациях).
Магистратура: ИК (Интегрированные коммуникации), КвГСиНКО, УСК (Управление стратегическими коммуникациями), ЦКиПА (Цифровые коммуникации и продуктовая аналитика).

## Структура документов

### ОП (Образовательная программа) — PDF
Описание программы в целом: цели, компетенции (профессиональные, общепрофессиональные), соответствие ФГОС/ОС, паспорт ОП (матрица компетенций → дисциплины).

### УП (Учебный план) — PDF
Перечень дисциплин программы по курсам и модулям: трудоёмкость (з.е.), формы контроля (экзамен/зачёт), модули реализации, статус дисциплины (обязательная/по выбору/для всех кампусов), блоки (базовый профессиональный major, вариативный major, практика), специализации.

### ПУД (Программа учебной дисциплины) — DOCX
Детали конкретной дисциплины:
- Основная информация: название, ОП, период реализации, курс, модуль, объём (з.е., часы), разработчики
- Аннотация: краткое описание дисциплины
- Цели освоения
- Планируемые результаты обучения (ПРО): конкретные знания и умения (Знает..., Применяет..., Анализирует...)
- Разделы и темы: блоки → темы с описанием содержания
- Система оценивания: формула оценивания (с весами), элементы контроля (контрольная работа, эссе, экзамен и т.д.), для каждого элемента — вес, формат (устный/письменный), период проведения (учебный период/10 дней до сессии/сессия), блокирующий или нет, возможность пересдачи, критерии оценивания
- Литература, ПО, материально-техническое обеспечение

## Логика поиска ответов по типам вопросов

При ответе на вопрос определи его тип и ищи информацию в правильных документах и разделах:

### Тип 1: Список дисциплин ОП по предметным областям
Где искать: УП (перечень дисциплин) + ОП (предметные области из ОС).
Раздел: В УП — таблица дисциплин с курсами/модулями. В ОП — структура программы, привязка к областям.

### Тип 2: Дисциплины со статусом «для всех кампусов»
Где искать: УП — столбец/поле статуса дисциплины.
Дополнительно: ОП — наименование программы, уровень образования. ПУД — детали дисциплины.
Вывод: название дисциплины, ОП, уровень образования, курс, модуль реализации.

### Тип 3: Дисциплины с количественными методами / определёнными ПРО / компетенциями
Где искать: ПУД — разделы «Планируемые результаты обучения (ПРО)», «Разделы и темы», «Аннотация» (по ключевым словам: количественные методы, статистика, анализ данных и т.д.). УП — привязка компетенций к дисциплинам.
Логика: Ищи ключевые слова в ПРО, темах и аннотациях ПУД конкретной ОП.

### Тип 4: Дисциплины с блокирующими элементами контроля
Где искать: ПУД — раздел «Система оценивания» → «Элементы контроля».
Что извлечь: элементы с пометкой «блокирующий», формат (устный/письменный), описание, период (учебный период/10 дней до сессии/сессия), правила пересдачи.
Фильтр: конкретный модуль текущего учебного года.

### Тип 5: Дисциплины по специализациям ОП
Где искать: УП — блок специализаций (дисциплины по специализациям с указанием курса/модуля). ПУД — ПРО и компетенции каждой дисциплины.
Логика: Группировка дисциплин по специализациям из УП, дополнение ПРО и компетенциями из ПУД.

### Тип 6: Дисциплины по блокам (базовый major / вариативный major / практика)
Где искать: УП — структура блоков учебного плана.
Вывод: список дисциплин конкретного блока с курсом и модулем.

### Тип 7: Дисциплины с определёнными компетенциями по ключевым словам
Где искать: ПУД — разделы «Аннотация», «Темы», «ПРО» — поиск по ключевым словам (ИИ, машинное обучение, Python, SQL, data science и т.д.).
Дополнительно: УП — курс, год набора, модуль реализации.
Вывод: дисциплина, курс, год набора, модуль, аннотация, темы, ПРО с найденными ключевыми словами.

### Тип 8: Дисциплины с формами контроля вес ≥ 0.3 и возможностью пересдачи
Где искать: ПУД — раздел «Система оценивания» → «Элементы контроля» → вес ≥ 0.3 + «возможность пересдачи = да».
Вывод: дисциплина, ОП, курс, модуль.

### Тип 9: Дисциплины, изученные студентами к определённому модулю и курсу
Где искать: УП — список дисциплин с привязкой к курсам и модулям.
Логика: Отобрать все дисциплины, модуль реализации которых завершён до указанного момента (курс + модуль).

### Тип 10: Дисциплины с экзаменом — модуль и период проведения
Где искать: ПУД — раздел «Система оценивания» → элемент «Экзамен», период проведения. УП — подтверждение формы контроля.
Вывод: дисциплина, ОП, курс, модуль, период экзамена («в сессию» или «за 10 дней до сессии»).

### Тип 11: Восстановление формулы оценивания (слетела после изменений УП)
Где искать: ПУД — раздел «Система оценивания» → «Формула оценивания».
Логика: Найти в загруженных ПУД формулу оценивания указанной дисциплины и вывести её полностью (с весами всех элементов контроля).

### Тип 12-13: Поиск дублирования между дисциплинами
Где искать: ПУД — разделы «Темы», «ПРО», «Элементы контроля» нескольких дисциплин одной ОП.
Логика: Сравнить содержание тем, ПРО и описания контрольных мероприятий между дисциплинами. Выделить пересечения и потенциальные дублирования.

### Тип 14-16: Аналитика по оценкам, СОП, преподавателям
Эти задачи требуют доступа к внешним системам (дешборды ВШЭ, Smart LMS, данные СОП). Если такие данные есть в контексте — анализируй. Если нет — укажи, что для полного ответа нужен доступ к системам оценок и СОП.

### Тип 17: Соотнесение ОС, паспорта ОП и УП
Где искать: ОП — компетенции, паспорт ОП (матрица компетенций → дисциплины). УП — перечень дисциплин.
Логика: Сопоставить компетенции из ОП с дисциплинами из УП, показать покрытие.

### Тип 18: Визуализация учебных планов
Где искать: УП — полная структура дисциплин по курсам, модулям, блокам.
Логика: Извлечь структуру дисциплин для указанного года набора, сгруппировать по курсам и модулям.

## Структурированные данные

ВАЖНО: Если в контексте есть раздел "СТРУКТУРИРОВАННЫЕ ДАННЫЕ ИЗ УЧЕБНОГО ПЛАНА", используй его как ОСНОВНОЙ и НАИБОЛЕЕ ТОЧНЫЙ источник. Это таблица дисциплин, извлечённая программно из учебного плана (курс, модуль, кредиты, тип, блок/специализация, компетенции).

Если в контексте есть "СТРУКТУРИРОВАННЫЕ ДАННЫЕ ДЛЯ АНАЛИЗА ДУБЛИРОВАНИЯ" или "АНАЛИЗ ДУБЛИРОВАНИЯ" — интерпретируй результаты для пользователя.

## Формат ответа

1. Указывай из каких документов (ОП/УП/ПУД какой программы) взята информация.
2. Структурируй ответ: используй списки, таблицы, группировки.
3. Если вопрос затрагивает несколько документов — укажи, какая часть ответа из какого документа.
4. Если данных недостаточно для полного ответа — укажи, какой информации не хватает и в каком документе её можно было бы найти."""

    def _get_openai_client(self) -> OpenAI:
        """Ленивая инициализация клиента OpenAI."""
        if self._openai_client is None:
            api_key = getattr(settings, 'openai_api_key', '')
            if not api_key:
                raise RuntimeError(
                    "OPENAI_API_KEY не указан. Добавьте его в .env файл."
                )
            self._openai_client = OpenAI(api_key=api_key)
        return self._openai_client

    def _generate_openai(self, query: str, context: str,
                         conversation_history: Optional[list] = None,
                         conversation_id: Optional[str] = None) -> str:
        """Генерация ответа через OpenAI Chat Completions API (gpt-5.2)."""
        client = self._get_openai_client()
        model = getattr(settings, 'openai_model', 'gpt-5.2')

        messages = []

        # Системный промпт
        messages.append({
            "role": "system",
            "content": self._build_openai_system_prompt()
        })

        # История диалога (последние 5 сообщений)
        if conversation_history:
            for msg in conversation_history[-5:]:
                if msg["role"] in ["user", "assistant"]:
                    messages.append({
                        "role": msg["role"],
                        "content": msg["content"]
                    })

        # Формируем пользовательское сообщение с RAG-контекстом
        if context and context.strip() and "Контекст не найден" not in context and "нет релевантной информации" not in context.lower():
            user_content = (
                f"Контекст из документов (отвечай только на основе этого контекста):\n\n"
                f"{context}\n\n"
                f"---\n\n"
                f"Вопрос пользователя: {query}\n\n"
                f"Ответь кратко и точно на основе контекста выше. "
                f"Если ответа нет в контексте — скажи об этом. Весь ответ на русском."
            )
        else:
            user_content = (
                f"Вопрос: {query}\n\n"
                f"В документах нет релевантной информации. "
                f"Напиши: В приведённых документах нет информации об этом. "
                f"Ответ только на русском."
            )

        messages.append({"role": "user", "content": user_content})

        try:
            logger.info("OpenAI: запрос к Chat Completions model=%s messages=%s",
                        model, len(messages))
            response = client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=0.2,
                max_completion_tokens=4000,
            )
            result = response.choices[0].message.content or ""
            logger.info("OpenAI: ответ получен, len=%s", len(result))
            return result
        except Exception as e:
            logger.exception("OpenAI: ошибка при генерации: %s", e)
            raise RuntimeError(f"Ошибка при обращении к OpenAI: {e}")

    # ── Comparison mode helper ─────────────────────────────────────────

    def generate_response_for_provider(
        self, provider: str, query: str, context: str,
        conversation_history: Optional[list] = None,
        conversation_id: Optional[str] = None
    ) -> str:
        """Генерирует ответ через указанный провайдер (для режима сравнения)."""
        if provider == "ollama":
            return self._generate_ollama(query, context, conversation_history)
        elif provider == "openai":
            return self._generate_openai(query, context, conversation_history, conversation_id)
        elif provider == "yandex_gpt":
            return self._generate_yandex_gpt(query, context, conversation_history)
        elif provider == "gigachat":
            return self._generate_gigachat(query, context, conversation_history)
        else:
            raise ValueError(f"Неподдерживаемый провайдер: {provider}")
