#!/bin/bash
# Скрипт для перезапуска системы и автоматической загрузки базы знаний

cd "$(dirname "$0")"

echo "🔄 Перезапуск системы и загрузка базы знаний..."
echo ""

# Остановка процессов
echo "1️⃣  Остановка процессов..."
pkill -f "uvicorn|streamlit" 2>/dev/null
sleep 2
echo "✅ Процессы остановлены"
echo ""

# Запуск Backend
echo "2️⃣  Запуск Backend..."
source venv/bin/activate
export PYTHONPATH="${PYTHONPATH}:$(pwd)"
nohup python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 > backend.log 2>&1 &
BACKEND_PID=$!
sleep 5

# Проверка Backend
if curl -s http://localhost:8000/health > /dev/null; then
    echo "✅ Backend запущен на http://localhost:8000"
else
    echo "❌ Ошибка запуска Backend. Проверьте backend.log"
    exit 1
fi
echo ""

# Запуск Frontend
echo "3️⃣  Запуск Frontend..."
export BACKEND_URL="http://localhost:8000"
export AUTH_USERNAME="${AUTH_USERNAME:-admin}"
export AUTH_PASSWORD="${AUTH_PASSWORD:-admin123}"
export STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
nohup streamlit run frontend/app.py --server.port 8501 --server.address 0.0.0.0 --server.headless=true > streamlit.log 2>&1 &
FRONTEND_PID=$!
sleep 5

# Проверка Frontend
if curl -s http://localhost:8501 > /dev/null; then
    echo "✅ Frontend запущен на http://localhost:8501"
else
    echo "❌ Ошибка запуска Frontend. Проверьте streamlit.log"
    exit 1
fi
echo ""

# Загрузка базы знаний
echo "4️⃣  Загрузка базы знаний..."
sleep 2
./load_test_data.sh
echo ""

# Итоговая информация
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "✅ Система готова к работе!"
echo ""
echo "📝 Откройте в браузере: http://localhost:8501"
echo ""
echo "🔐 Учетные данные:"
echo "   Username: ${AUTH_USERNAME:-admin}"
echo "   Password: ${AUTH_PASSWORD:-admin123}"
echo ""
echo "📚 Загруженные документы:"
curl -s http://localhost:8000/api/documents -u "${AUTH_USERNAME:-admin}:${AUTH_PASSWORD:-admin123}" 2>/dev/null | \
    python3 -c "import sys, json; docs = json.load(sys.stdin); print(f'   • {len(docs)} документов загружено')" 2>/dev/null || echo "   Проверьте в интерфейсе"
echo ""
echo "🛑 Для остановки: pkill -f 'uvicorn|streamlit'"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
