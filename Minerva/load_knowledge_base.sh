#!/bin/bash
# Загрузка всей базы знаний (Knowledge base) в векторную БД через API

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

BACKEND_URL="${BACKEND_URL:-http://localhost:8000}"
AUTH_USERNAME="${AUTH_USERNAME:-admin}"
AUTH_PASSWORD="${AUTH_PASSWORD:-admin123}"
# Папка базы знаний относительно корня проекта hse_rag
KNOWLEDGE_BASE_DIR="${KNOWLEDGE_BASE_DIR:-../Knowledge base/2024-2025 учебный год}"

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m'

echo "Загрузка базы знаний в векторную БД..."
echo "Backend: $BACKEND_URL"
echo "Папка:   $KNOWLEDGE_BASE_DIR"
echo ""

if [ ! -d "$KNOWLEDGE_BASE_DIR" ]; then
    echo -e "${RED}Ошибка: Папка не найдена: $KNOWLEDGE_BASE_DIR${NC}"
    exit 1
fi

upload_document() {
    local file_path="$1"
    local document_type="$2"
    local file_name=$(basename "$file_path")
    response=$(curl -s -w "\n%{http_code}" \
        -u "$AUTH_USERNAME:$AUTH_PASSWORD" \
        -F "file=@$file_path" \
        -F "document_type=$document_type" \
        "$BACKEND_URL/api/documents/upload")
    http_code=$(echo "$response" | tail -n1)
    body=$(echo "$response" | sed '$d')
    if [ "$http_code" -eq 200 ]; then
        echo -e "${GREEN}✓ $file_name ($document_type)${NC}"
        return 0
    else
        echo -e "${RED}✗ $file_name (HTTP $http_code)${NC}"
        echo "$body" | head -3
        return 1
    fi
}

# Проверка backend
echo "Проверка backend..."
if ! curl -s -u "$AUTH_USERNAME:$AUTH_PASSWORD" "$BACKEND_URL/health" > /dev/null; then
    echo -e "${RED}Backend недоступен. Запустите: ./run_backend.sh${NC}"
    exit 1
fi
echo -e "${GREEN}✓ Backend доступен${NC}"
echo ""

count_ok=0
count_fail=0

# Обход всех подпапок (Бакалавриат/*, Магистратура/*)
for level_dir in "$KNOWLEDGE_BASE_DIR"/*/; do
    [ -d "$level_dir" ] || continue
    for program_dir in "$level_dir"*/; do
        [ -d "$program_dir" ] || continue
        for file_path in "$program_dir"*; do
            [ -f "$file_path" ] || continue
            fname=$(basename "$file_path")
            ext="${fname##*.}"
            doc_type=""
            case "$fname" in
                ОП*|оп*) doc_type="op" ;;
                ПУД*|пуд*) doc_type="pud" ;;
                УП*|уп*) doc_type="up" ;;
                *) continue ;;
            esac
            case "$ext" in
                pdf|docx) ;;
                *) continue ;;
            esac
            if upload_document "$file_path" "$doc_type"; then
                count_ok=$((count_ok + 1))
            else
                count_fail=$((count_fail + 1))
            fi
        done
    done
done

echo ""
echo -e "${GREEN}Загружено: $count_ok${NC}"
[ "$count_fail" -gt 0 ] && echo -e "${RED}Ошибок: $count_fail${NC}"
echo ""
echo "Готово. Интерфейс: http://localhost:8501"
