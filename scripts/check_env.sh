#!/usr/bin/env bash
# Tệp: scripts/check_env.sh
# Mục đích: Kiểm tra môi trường chạy ChatBDU v1.0-stable trên Ubuntu/GCP VM (venv, thư viện, dữ liệu, DB, Ollama, GPU).
# Không in thông tin bí mật/mật khẩu từ môi trường hoặc DB.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_ROOT"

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
  echo "[FAIL] Không tìm thấy Python virtualenv (.venv-bdu / .venv / backend/.venv)." >&2
  exit 2
fi

echo "=== KIỂM TRA MÔI TRƯỜNG CHATBDU ==="
echo "Project root : $PROJECT_ROOT"
echo "Data root    : $BDU_DATA_ROOT"
echo "Python bin   : $PYTHON_BIN ($("$PYTHON_BIN" --version 2>&1))"

"$PYTHON_BIN" - <<'PY'
import json
import os
import sqlite3
import sys
from pathlib import Path
from urllib.request import urlopen

root = Path(os.environ["BDU_PROJECT_ROOT"]).resolve()
sys.path.insert(0, str(root))

from rag_engine import ALGORITHM_NAME, ENGINE_VERSION
from rag_engine.data_paths import resolve_corpus_paths
from rag_engine.model_compat import ALLOWED_MODEL_TAGS, DEFAULT_OLLAMA_MODEL

print(f"Engine       : {ALGORITHM_NAME} ({ENGINE_VERSION})")
print(f"Default model: {DEFAULT_OLLAMA_MODEL} | Allowlist={list(ALLOWED_MODEL_TAGS)}")

# 1. Thư viện lõi
required_mods = ["fastapi", "uvicorn", "pydantic", "numpy", "pypdf"]
optional_real = ["faiss", "sentence_transformers", "FlagEmbedding"]
missing_req = []
for m in required_mods:
    try:
        __import__(m)
    except Exception:
        missing_req.append(m)
missing_opt = []
for m in optional_real:
    try:
        __import__(m)
    except Exception:
        missing_opt.append(m)

print(f"Core deps    : {'OK' if not missing_req else 'MISSING ' + str(missing_req)}")
print(f"Hybrid/CUDA  : {'OK' if not missing_opt else 'CHƯA CÓ ' + str(missing_opt)}")

# 2. Layout dữ liệu nền
rp = resolve_corpus_paths(os.environ["BDU_DATA_ROOT"])
print(f"Data layout  : {rp.layout} | bm25_ready={rp.bm25_ready} | hybrid_ready={rp.hybrid_ready}")
if rp.error:
    print(f"Data error   : {rp.error}")
for w in rp.warnings:
    print(f"Data note    : {w}")

# 3. CSDL SQLite & model đang cấu hình (không đọc user/password)
db_path = Path(os.getenv("BDU_CHAT_DB") or (root / "backend/data/chatbot_bdu_v2.sqlite3")).expanduser()
mock_mode = os.getenv("BDU_MOCK_MODE", "0") == "1"
active_model = DEFAULT_OLLAMA_MODEL
ollama_url = os.getenv("BDU_DIALOGUE_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
if db_path.is_file():
    conn = sqlite3.connect(str(db_path))
    try:
        rows = dict(conn.execute("SELECT config_key, config_value FROM system_configs WHERE config_key IN ('model','mock_mode','ollama_url','retrieval_mode')").fetchall())
        if "model" in rows:
            active_model = json.loads(rows["model"])
        if "mock_mode" in rows and "BDU_MOCK_MODE" not in os.environ:
            mock_mode = bool(json.loads(rows["mock_mode"]))
        if "ollama_url" in rows:
            ollama_url = str(json.loads(rows["ollama_url"])).rstrip("/")
        rw = os.access(db_path, os.R_OK | os.W_OK)
        print(f"SQLite DB    : {db_path} (rw={rw})")
    finally:
        conn.close()
else:
    print(f"SQLite DB    : Chưa khởi tạo ({db_path}) — sẽ tạo tự động khi khởi chạy.")

print(f"Run mode     : {'MOCK' if mock_mode else 'REAL'} | active_model={active_model}")

# 4. Ollama /api/tags
ollama_ok = False
installed_tags = []
try:
    with urlopen(ollama_url + "/api/tags", timeout=3) as resp:
        payload = json.load(resp)
        installed_tags = [str(m.get("name") or m.get("model") or "") for m in payload.get("models", [])]
        ollama_ok = True
except Exception as exc:
    print(f"Ollama       : OFFLINE ({type(exc).__name__}: {exc})")

if ollama_ok:
    tag_status = {t: (t in installed_tags) for t in ALLOWED_MODEL_TAGS}
    print(f"Ollama       : ONLINE ({ollama_url}) | official_tags={tag_status}")

if missing_req:
    sys.exit(2)
if not mock_mode:
    if not rp.bm25_ready or not ollama_ok or active_model not in installed_tags:
        print("[NOT READY] Chế độ REAL thiếu dữ liệu, Ollama hoặc tag model active.")
        sys.exit(3)
print("[OK] Kiểm tra môi trường hoàn tất.")
PY

if command -v nvidia-smi >/dev/null 2>&1; then
  echo "--- GPU ---"
  nvidia-smi --query-gpu=name,memory.total,memory.free --format=csv,noheader || true
fi

PORT="${BDU_API_PORT:-8000}"
if command -v curl >/dev/null 2>&1; then
  if curl -fsS "http://127.0.0.1:${PORT}/health/live" >/dev/null 2>&1; then
    echo "--- API /health/ready ---"
    curl -sS "http://127.0.0.1:${PORT}/health/ready" || true
    echo ""
  fi
fi
