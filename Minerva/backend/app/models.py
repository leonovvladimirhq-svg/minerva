"""Модели данных для API"""
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
from datetime import datetime


class DocumentUpload(BaseModel):
    """Модель для загрузки документа"""
    file_name: str
    document_type: str  # "op", "up", "pud"
    metadata: Optional[Dict[str, Any]] = None


class ChatMessage(BaseModel):
    """Модель сообщения в чате"""
    role: str  # "user" или "assistant"
    content: str
    sources: Optional[List[str]] = None
    timestamp: Optional[datetime] = None


class ChatRequest(BaseModel):
    """Запрос на генерацию ответа"""
    message: str
    conversation_id: Optional[str] = None


class UsedFragment(BaseModel):
    """Фрагмент документа, использованный для ответа (источник + превью)"""
    file_name: str
    preview: str
    score: float  # расстояние (L2), меньше = релевантнее
    discipline_name: Optional[str] = None  # H4: название дисциплины (для ПУД)
    section_type: Optional[str] = None  # H4: тип раздела (аннотация, ПРО, темы...)


class ChatResponse(BaseModel):
    """Ответ системы"""
    message: str
    sources: List[str]
    used_fragments: Optional[List[UsedFragment]] = None  # фрагменты с превью для UI
    confidence: Optional[float] = None
    conversation_id: str


class ProviderResponse(BaseModel):
    """Ответ одного LLM-провайдера в режиме сравнения"""
    provider: str  # "ollama", "openai", etc.
    model: str  # "codellama:13b", "gpt-5.2", etc.
    message: str
    error: Optional[str] = None
    latency_ms: Optional[int] = None


class ComparisonChatResponse(BaseModel):
    """Ответ для side-by-side режима сравнения"""
    responses: List[ProviderResponse]
    sources: List[str]
    used_fragments: Optional[List[UsedFragment]] = None
    confidence: Optional[float] = None
    conversation_id: str


class DocumentInfo(BaseModel):
    """Информация о документе"""
    id: str
    file_name: str
    document_type: str
    upload_date: datetime
    metadata: Dict[str, Any]
    indexed: bool


class IndexStatus(BaseModel):
    """Статус индексации"""
    total_documents: int
    indexed_documents: int
    status: str  # "ready", "indexing", "error"
