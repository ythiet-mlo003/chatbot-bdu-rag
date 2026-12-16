#!/usr/bin/env bash
# Tệp: scripts/start.sh
# Mục đích: Khởi chạy máy chủ FastAPI ChatBDU (phục vụ luôn frontend/dist) trên Ubuntu/GCP VM.
# Nguyên tắc an toàn: Không tự ý chạy pip install, không tự pull model Ollama, không in secret ra log.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_ROOT"

# Nạp biến môi trường từ .env hoặc backend/.env nếu tồn tại (không in giá trị)
set -a
if [[ -f "$PROJECT_ROOT/.env" ]]; then
  # shellcheck disable=SC1091
  source "$PROJECT_ROOT/.env"
elif [[ -f "$PROJECT_ROOT/backend/.env" ]]; then
  # shellcheck disable=SC1091
  source "$PROJECT_ROOT/backend/.env"
fi
set +a

export BDU_PROJECT_ROOT="${BDU_PROJECT_ROOT:-$PROJECT_ROOT}"
export BDU_DATA_ROOT="${BDU_DATA_ROOT:-$PROJECT_ROOT}"
export BDU_API_HOST="${BDU_API_HOST:-0.0.0.0}"
export BDU_API_PORT="${BDU_API_PORT:-8000}"

# Tìm Python trong môi trường ảo sẵn có (ưu tiên VENV_DIR, ~/Chatbot-BDU/.venv-bdu, .venv, backend/.venv)
PYTHON_BIN=""
for candidate in \
  "${VENV_DIR:-}/bin/python" \
  "$HOME/Chatbot-BDU/.venv-bdu/bin/python" \
  "$PROJECT_ROOT/.venv-bdu/bin/python" \
  "$PROJECT_ROOT/.venv/bin/python" \
  "$PROJECT_ROOT/backend/.venv/bin/python"
do
  if [[ -n "$candidate" && -x "$candidate" ]]; then
    PYTHON_BIN="$candidate"
    break
  fi
done

if [[ -z "$PYTHON_BIN" ]]; then
  echo "[LỖI] Không tìm thấy Python trong môi trường ảo (.venv-bdu / .venv / backend/.venv)." >&2
  echo "Gợi ý: export VENV_DIR=\"$HOME/Chatbot-BDU/.venv-bdu\"" >&2
  exit 1
fi

RUN_DIR="$PROJECT_ROOT/.run"
LOG_DIR="${BDU_LOGS_DIR:-$PROJECT_ROOT/backend/logs}"
mkdir -p "$RUN_DIR" "$LOG_DIR"
PID_FILE="$RUN_DIR/chatbdu.pid"
LOG_FILE="$LOG_DIR/server.log"

if [[ -f "$PID_FILE" ]]; then
  OLD_PID="$(cat "$PID_FILE" 2>/dev/null || true)"
  if [[ -n "$OLD_PID" ]] && kill -0 "$OLD_PID" 2>/dev/null; then
    echo "[THÔNG BÁO] ChatBDU đang chạy sẵn với PID=$OLD_PID (port $BDU_API_PORT)."
    exit 0
  fi
  rm -f "$PID_FILE"
fi

if [[ ! -d "$PROJECT_ROOT/frontend/dist" ]]; then
  echo "[CẢNH BÁO] Chưa thấy frontend/dist/. Chạy 'cd frontend && npm run build' để phục vụ giao diện web." >&2
fi

FOREGROUND="${1:-}"
if [[ "$FOREGROUND" == "--foreground" ]]; then
  echo "[KHỞI CHẠY] ChatBDU chế độ foreground trên ${BDU_API_HOST}:${BDU_API_PORT} (DATA_ROOT=${BDU_DATA_ROOT})"
  exec "$PYTHON_BIN" -m uvicorn backend.main:app --host "$BDU_API_HOST" --port "$BDU_API_PORT"
fi

nohup "$PYTHON_BIN" -m uvicorn backend.main:app --host "$BDU_API_HOST" --port "$BDU_API_PORT" >> "$LOG_FILE" 2>&1 &
NEW_PID=$!
echo "$NEW_PID" > "$PID_FILE"
sleep 2

if kill -0 "$NEW_PID" 2>/dev/null; then
  echo "[OK] ChatBDU đã khởi chạy nền (PID=$NEW_PID, http://${BDU_API_HOST}:${BDU_API_PORT})."
  echo "     Log: $LOG_FILE"
else
  echo "[LỖI] Tiến trình ChatBDU thoát sớm. Kiểm tra 30 dòng cuối log tại $LOG_FILE:" >&2
  tail -n 30 "$LOG_FILE" >&2 || true
  rm -f "$PID_FILE"
  exit 1
fi
