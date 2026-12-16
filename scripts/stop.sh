#!/usr/bin/env bash
# Tệp: scripts/stop.sh
# Mục đích: Dừng an toàn chỉ tiến trình Uvicorn của ChatBDU dựa trên PID file.
# Nguyên tắc an toàn: Không kill mọi python/node và không tắt dịch vụ Ollama chung.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
PID_FILE="$PROJECT_ROOT/.run/chatbdu.pid"

if [[ ! -f "$PID_FILE" ]]; then
  echo "[THÔNG BÁO] Không tìm thấy PID file ($PID_FILE). ChatBDU có thể chưa chạy nền."
  exit 0
fi

PID="$(tr -d '[:space:]' < "$PID_FILE" || true)"
if [[ -z "$PID" ]] || ! [[ "$PID" =~ ^[0-9]+$ ]]; then
  echo "[DỌN DẸP] PID file không hợp lệ; đã xóa $PID_FILE."
  rm -f "$PID_FILE"
  exit 0
fi

if ! kill -0 "$PID" 2>/dev/null; then
  echo "[DỌN DẸP] Tiến trình PID=$PID không còn tồn tại (stale PID); đã xóa $PID_FILE."
  rm -f "$PID_FILE"
  exit 0
fi

CMDLINE="$(tr '\0' ' ' < "/proc/$PID/cmdline" 2>/dev/null || ps -p "$PID" -o args= 2>/dev/null || true)"
if [[ "$CMDLINE" != *"backend.main:app"* && "$CMDLINE" != *"uvicorn"* ]]; then
  echo "[LỖI] PID=$PID không phải tiến trình ChatBDU ($CMDLINE). Không tự dừng." >&2
  exit 1
fi

echo "[DỪNG] Đang gửi SIGTERM tới ChatBDU (PID=$PID)..."
kill -TERM "$PID"
for _ in $(seq 1 20); do
  if ! kill -0 "$PID" 2>/dev/null; then
    rm -f "$PID_FILE"
    echo "[OK] Đã dừng ChatBDU an toàn."
    exit 0
  fi
  sleep 0.5
done

echo "[CẢNH BÁO] Tiến trình PID=$PID chưa thoát sau 10s, gửi SIGKILL..."
kill -KILL "$PID" 2>/dev/null || true
rm -f "$PID_FILE"
echo "[OK] Đã dừng cưỡng bức ChatBDU (PID=$PID)."
