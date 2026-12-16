#!/usr/bin/env bash
# Tệp: scripts/backup.sh
# Mục đích: Sao lưu nhất quán SQLite (qua sqlite3 backup API), snapshot manifest/overlay, doc_vectors và cấu hình mẫu.
# Không tự ý xóa bản sao lưu cũ; đặt quyền thư mục 700 để bảo vệ dữ liệu.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_ROOT"

PYTHON_BIN="python3"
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

DB_PATH="${BDU_CHAT_DB:-$PROJECT_ROOT/backend/data/chatbot_bdu_v2.sqlite3}"
STAMP="$(date -u +%Y%m%d_%H%M%S)"
BACKUP_ROOT="$PROJECT_ROOT/backend/data/backups"
TARGET_DIR="$BACKUP_ROOT/manual_${STAMP}"

mkdir -p "$TARGET_DIR"
chmod 700 "$TARGET_DIR"

"$PYTHON_BIN" - "$DB_PATH" "$TARGET_DIR" "$PROJECT_ROOT" <<'PY'
import contextlib
import shutil
import sqlite3
import sys
from pathlib import Path

db_path = Path(sys.argv[1]).expanduser().resolve()
target_dir = Path(sys.argv[2]).resolve()
root = Path(sys.argv[3]).resolve()

if db_path.is_file():
    dst_db = target_dir / db_path.name
    with contextlib.closing(sqlite3.connect(str(db_path))) as src:
        with contextlib.closing(sqlite3.connect(str(dst_db))) as dst:
            src.backup(dst)
    dst_db.chmod(0o600)
    print(f"[OK] Đã backup SQLite: {dst_db}")
else:
    print(f"[CẢNH BÁO] Chưa thấy SQLite tại {db_path}")

for rel in ["backend/data/snapshots/active_manifest.json", "backend/data/uploaded_chunks.jsonl", "backend/.env.example"]:
    sp = root / rel
    if sp.is_file():
        dst = target_dir / sp.name
        shutil.copy2(sp, dst)
        print(f"[OK] Đã copy {rel}")

for rel_dir in ["backend/data/doc_vectors", "backend/data/uploads"]:
    sd = root / rel_dir
    if sd.is_dir():
        td = target_dir / sd.name
        shutil.copytree(sd, td, dirs_exist_ok=True)
        print(f"[OK] Đã copy thư mục {rel_dir}")
PY

chmod -R go-rwx "$TARGET_DIR"
echo "[HOÀN TẤT] Bản sao lưu lưu tại: $TARGET_DIR"
