#!/bin/bash
# Скрипт для загрузки тестовых документов через API

# Конфигурация
BACKEND_URL="${BACKEND_URL:-http://localhost:8000}"
AUTH_USERNAME="${AUTH_USERNAME:-admin}"
AUTH_PASSWORD="${AUTH_PASSWORD:-admin123}"
KNOWLEDGE_BASE_DIR="../Knowledge base/РИСО 2024-2025"

# Цвета для вывода
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo "Загрузка тестовых документов в систему..."
echo "Backend URL: $BACKEND_URL"
echo ""

# Проверка наличия папки с документами
if [ ! -d "$KNOWLEDGE_BASE_DIR" ]; then
    echo -e "${RED}Ошибка: Папка с документами не найдена: $KNOWLEDGE_BASE_DIR${NC}"
    exit 1
fi

# Функция для загрузки документа
upload_document() {
    local file_path="$1"
    local document_type="$2"
    local file_name=$(basename "$file_path")
    
    echo -e "${YELLOW}Загрузка: $file_name (тип: $document_type)${NC}"
    
    response=$(curl -s -w "\n%{http_code}" \
        -u "$AUTH_USERNAME:$AUTH_PASSWORD" \
        -F "file=@$file_path" \
        -F "document_type=$document_type" \
        "$BACKEND_URL/api/documents/upload")
    
    http_code=$(echo "$response" | tail -n1)
    body=$(echo "$response" | sed '$d')
    
    if [ "$http_code" -eq 200 ]; then
        echo -e "${GREEN}✓ Успешно загружено: $file_name${NC}"
        echo "$body" | python3 -m json.tool 2>/dev/null || echo "$body"
    else
        echo -e "${RED}✗ Ошибка при загрузке: $file_name (HTTP $http_code)${NC}"
        echo "$body"
        return 1
    fi
    echo ""
}

# Проверка доступности backend
echo "Проверка доступности backend..."
if ! curl -s -u "$AUTH_USERNAME:$AUTH_PASSWORD" "$BACKEND_URL/health" > /dev/null; then
    echo -e "${RED}Ошибка: Backend недоступен по адресу $BACKEND_URL${NC}"
    echo "Убедитесь, что backend запущен: ./run_backend.sh"
    exit 1
fi
echo -e "${GREEN}✓ Backend доступен${NC}"
echo ""

# Загрузка документов
echo "Начинаем загрузку документов..."
echo ""

# 1. Образовательная программа
if [ -f "$KNOWLEDGE_BASE_DIR/ОП РИСО 2024 2025 1.docx" ]; then
    upload_document "$KNOWLEDGE_BASE_DIR/ОП РИСО 2024 2025 1.docx" "op"
else
    echo -e "${YELLOW}⚠ Файл ОП не найден${NC}"
fi

# 2. Программы учебных дисциплин
if [ -f "$KNOWLEDGE_BASE_DIR/ПУД РИСО 2025-2024 (14 дисц).docx" ]; then
    upload_document "$KNOWLEDGE_BASE_DIR/ПУД РИСО 2025-2024 (14 дисц).docx" "pud"
else
    echo -e "${YELLOW}⚠ Файл ПУД не найден${NC}"
fi

# 3. Учебный план
if [ -f "$KNOWLEDGE_BASE_DIR/УП РИСО.pdf" ]; then
    upload_document "$KNOWLEDGE_BASE_DIR/УП РИСО.pdf" "up"
else
    echo -e "${YELLOW}⚠ Файл УП не найден${NC}"
fi

echo -e "${GREEN}Загрузка завершена!${NC}"
echo ""
echo "Теперь вы можете:"
echo "1. Открыть веб-интерфейс: http://localhost:8501"
echo "2. Задать вопросы о загруженных документах"
echo "3. Проверить список документов в боковой панели"
