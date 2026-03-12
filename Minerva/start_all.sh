#!/bin/bash
cd "$(dirname "$0")"

echo "🚀 Запуск системы HSE RAG PoC..."
echo ""

# Проверка Ollama
if ! command -v ollama &> /dev/null; then
    echo "❌ Ollama не установлен. Установите: brew install ollama"
    exit 1
fi

# Проверка виртуального окружения
if [ ! -d "venv" ]; then
    echo "⚠️  Виртуальное окружение не найдено. Создаю..."
    python3 -m venv venv
fi

# Активация виртуального окружения
source venv/bin/activate

# Проверка Python зависимостей
if ! python -c "import fastapi" 2>/dev/null; then
    echo "⚠️  Зависимости не установлены. Устанавливаю..."
    pip install --upgrade pip setuptools wheel
    pip install fastapi uvicorn python-multipart python-dotenv pydantic-settings
    pip install langchain langchain-community langchain-core chromadb sentence-transformers
    pip install python-docx pdfplumber openpyxl PyPDF2 httpx streamlit streamlit-chat
fi

# Запуск Ollama в фоне
echo "1️⃣  Запуск Ollama..."
ollama serve > /dev/null 2>&1 &
OLLAMA_PID=$!
sleep 3

# Проверка Ollama
if ! curl -s http://localhost:11434/api/tags > /dev/null; then
    echo "❌ Не удалось запустить Ollama"
    kill $OLLAMA_PID 2>/dev/null
    exit 1
fi
echo "✅ Ollama запущен"

# Проверка модели (llama3.1:8b)
echo "2️⃣  Проверка модели..."
if ! ollama list | grep -qE "llama3.1.*8b|llama3.1:8b"; then
    echo "⚠️  Модель llama3.1:8b не найдена. Загружаю..."
    ollama pull llama3.1:8b
fi
echo "✅ Модель готова"

# Запуск Backend
echo "3️⃣  Запуск Backend..."
export PYTHONPATH="${PYTHONPATH}:$(pwd)"
python -m uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000 > backend.log 2>&1 &
BACKEND_PID=$!
sleep 5

# Проверка Backend
if ! curl -s http://localhost:8000/health > /dev/null; then
    echo "❌ Не удалось запустить Backend. Проверьте backend.log"
    kill $OLLAMA_PID $BACKEND_PID 2>/dev/null
    exit 1
fi
echo "✅ Backend запущен на http://localhost:8000"

# Запуск Frontend
echo "4️⃣  Запуск Frontend..."
export BACKEND_URL="http://localhost:8000"
export AUTH_USERNAME="${AUTH_USERNAME:-admin}"
export AUTH_PASSWORD="${AUTH_PASSWORD:-admin123}"
echo ""
echo "✅ Frontend запускается на http://localhost:8501"
echo ""
echo "📝 Учетные данные:"
echo "   Username: $AUTH_USERNAME"
echo "   Password: $AUTH_PASSWORD"
echo ""
echo "🛑 Для остановки нажмите Ctrl+C"

# Обработка завершения
trap "echo ''; echo '🛑 Остановка системы...'; kill $OLLAMA_PID $BACKEND_PID 2>/dev/null; exit" INT TERM

# Запуск Streamlit (блокирующий)
export STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
streamlit run frontend/app.py --server.port 8501 --server.address 0.0.0.0 --server.headless=true
