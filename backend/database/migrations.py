"""
Tệp: backend/database/migrations.py
Phân hệ: Cơ sở dữ liệu
Mục đích:
    Thực thi tập lệnh schema_ddl.sql để khởi tạo 16 bảng quan hệ và gieo (seed)
    dữ liệu mặc định ban đầu: tài khoản Admin/Sinh viên, cấu hình Retrieval 7.5.2.1,
    phiên bản Prompt gốc, phiên bản dữ liệu v7.5.0 và danh sách câu hỏi chủ đề.
"""
import contextlib
import json
import logging
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.core.app_settings import get_settings
from backend.core.model_catalog import (
    DEFAULT_OLLAMA_MODEL,
    is_allowed_model,
    is_model_installed,
    resolve_default_model_from_env,
)
from backend.core.security_auth import hash_password, verify_password
from backend.core.account_policy import validate_password
from backend.database.sqlite_connection import db_session, utc_now
from rag_engine import ENGINE_VERSION
from rag_engine.dialogue_planner import PLANNER as DEFAULT_PLANNER_PROMPT
from rag_engine.rag_pipeline import LOCAL_SYSTEM_PROMPT as DEFAULT_SYSTEM_PROMPT

logger = logging.getLogger("bdu_migrations")

DDL_PATH = Path(__file__).resolve().parent / "schema_ddl.sql"
MIGRATION_DEFAULT_MODEL_KEY = "20261213_default_model_gemma4_qat"
MIGRATION_BRAND_CHATBDU_KEY = "20261213_brand_rename_chatbdu"
MIGRATION_ACCOUNT_KEY = "20261213_account_auth_hardening"
MIGRATION_V10_DEFAULT_MODEL_KEY = "20261215_v10_default_model_qwen38"
MIGRATION_V10_SYSTEM_PROMPT_KEY = "20261215_v10_system_prompt"

DEFAULT_QUICK_LINKS: List[Dict[str, str]] = [
    {"label": "Trang chủ BDU", "url": "https://bdu.edu.vn"},
    {"label": "Phòng Đào tạo", "url": "https://daotao.bdu.edu.vn"},
    {
        "label": "Danh mục biểu mẫu SV24",
        "url": "https://daotao.bdu.edu.vn/sinh-vien/van-ban-bieu-mau-cap-nhat-nam-2024-40.html",
    },
    {"label": "Phân hiệu Cà Mau", "url": "https://camau.bdu.edu.vn"},
]

DEFAULT_STARTER_PROMPTS: List[Dict[str, str]] = [
    {
        "category": "Học phí & Học bổng",
        "title": "Học phí và chính sách học bổng",
        "question": "Chính sách học phí và các loại học bổng dành cho sinh viên BDU hiện nay như thế nào?",
    },
    {
        "category": "Tuyển sinh",
        "title": "Phương thức tuyển sinh mới nhất",
        "question": "Trường Đại học Bình Dương hiện áp dụng những phương thức tuyển sinh đại học chính quy nào?",
    },
    {
        "category": "Thủ tục học vụ",
        "title": "Điều kiện bảo lưu kết quả học tập",
        "question": "Sinh viên BDU muốn xin bảo lưu kết quả học tập thì cần đáp ứng điều kiện và thủ tục gì?",
    },
    {
        "category": "Biểu mẫu",
        "title": "Tra cứu & tải biểu mẫu sinh viên",
        "question": "Sinh viên cần tải các mẫu đơn học vụ (bảo lưu, xác nhận sinh viên, xin bảng điểm) ở đâu?",
    },
    {
        "category": "Đào tạo & Tốt nghiệp",
        "title": "Điều kiện xét tốt nghiệp",
        "question": "Điều kiện xét công nhận tốt nghiệp đại học chính quy tại Trường Đại học Bình Dương gồm những gì?",
    },
    {
        "category": "Dịch vụ sinh viên",
        "title": "Cấp bảng điểm & giấy xác nhận",
        "question": "Em muốn xin cấp bảng điểm chính thức hoặc giấy xác nhận sinh viên thì làm theo quy trình nào?",
    },
]

# Danh sách toàn bộ tham số mặc định chia theo 4 nhóm rõ ràng
DEFAULT_SYSTEM_CONFIGS: List[Dict[str, Any]] = [
    # --- Nhóm LLM & Ollama ---
    {"key": "model", "value": DEFAULT_OLLAMA_MODEL, "type": "string", "group": "llm"},
    {"key": "ollama_url", "value": os.getenv("BDU_DIALOGUE_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"), "type": "string", "group": "llm"},
    {"key": "num_ctx", "value": int(os.getenv("BDU_NUM_CTX", "8192")), "type": "int", "group": "llm"},
    {"key": "num_predict", "value": int(os.getenv("BDU_NUM_PREDICT", "1500")), "type": "int", "group": "llm"},
    {"key": "num_predict_max", "value": int(os.getenv("BDU_NUM_PREDICT_MAX", "2400")), "type": "int", "group": "llm"},
    {"key": "max_context_chars", "value": int(os.getenv("BDU_MAX_CONTEXT_CHARS", "10000")), "type": "int", "group": "llm"},
    {"key": "temperature_rag", "value": float(os.getenv("BDU_RAG_TEMPERATURE", "0.0")), "type": "float", "group": "llm"},
    {"key": "temperature_social", "value": float(os.getenv("BDU_SOCIAL_TEMPERATURE", "0.2")), "type": "float", "group": "llm"},
    {"key": "presence_penalty", "value": float(os.getenv("BDU_PRESENCE_PENALTY", "0.0")), "type": "float", "group": "llm"},
    {"key": "keep_alive", "value": os.getenv("BDU_RAG_KEEP_ALIVE", "10m"), "type": "string", "group": "llm"},
    {"key": "output_repair", "value": str(os.getenv("BDU_OUTPUT_REPAIR", "1")).strip().lower() not in {"0", "false", "no", "off"}, "type": "bool", "group": "llm"},
    {"key": "history_turns", "value": max(1, min(10, int(os.getenv("BDU_PLANNER_HISTORY_TURNS", "5")))), "type": "int", "group": "llm"},
    {"key": "embed_device", "value": os.getenv("BDU_QUERY_EMBED_DEVICE", "cpu"), "type": "string", "group": "llm"},
    {"key": "rerank_device", "value": os.getenv("BDU_EMBED_DEVICE", "cuda"), "type": "string", "group": "llm"},

    # --- Nhóm 10 tham số Hybrid Retrieval v1.0 (giữ khóa BDU_R7521_* để tương thích) ---
    {"key": "retrieval_mode", "value": os.getenv("BDU_RETRIEVAL_MODE", "hybrid"), "type": "string", "group": "retrieval_7521"},
    {"key": "candidate_cap", "value": int(os.getenv("BDU_R7521_CANDIDATE_CAP", "60")), "type": "int", "group": "retrieval_7521"},
    {"key": "meta_candidate_cap", "value": int(os.getenv("BDU_R7521_META_CANDIDATE_CAP", "50")), "type": "int", "group": "retrieval_7521"},
    {"key": "expansion_weight", "value": float(os.getenv("BDU_R7521_EXPANSION_WEIGHT", "0.38")), "type": "float", "group": "retrieval_7521"},
    {"key": "decomposition_weight", "value": float(os.getenv("BDU_R7521_DECOMPOSITION_WEIGHT", "0.82")), "type": "float", "group": "retrieval_7521"},
    {"key": "metadata_list_weight", "value": float(os.getenv("BDU_R7521_METADATA_LIST_WEIGHT", "0.85")), "type": "float", "group": "retrieval_7521"},
    {"key": "rrf_k", "value": int(os.getenv("BDU_R7521_RRF_K", "60")), "type": "int", "group": "retrieval_7521"},
    {"key": "reranker_weight", "value": float(os.getenv("BDU_R7521_RERANKER_WEIGHT", "0.72")), "type": "float", "group": "retrieval_7521"},
    {"key": "rrf_weight", "value": float(os.getenv("BDU_R7521_RRF_WEIGHT", "0.18")), "type": "float", "group": "retrieval_7521"},
    {"key": "metadata_weight", "value": float(os.getenv("BDU_R7521_METADATA_WEIGHT", "0.10")), "type": "float", "group": "retrieval_7521"},
    {"key": "metadata_cache", "value": os.getenv("BDU_R7521_METADATA_CACHE", "auto"), "type": "string", "group": "retrieval_7521"},

    # --- Nhóm Tùy biến Giao diện & Trải nghiệm ---
    {"key": "chatbot_title", "value": "ChatBDU", "type": "string", "group": "ui"},
    {"key": "bot_avatar_url", "value": "/bdu-bot-avatar.png", "type": "string", "group": "ui"},
    {
        "key": "welcome_notice",
        "value": "Thông tin tham khảo từ tài liệu công bố của Trường Đại Học Bình Dương. Vui lòng đối chiếu nguồn chính thức và không cung cấp thông tin cá nhân.",
        "type": "string",
        "group": "ui",
    },
    {"key": "announcement_banner", "value": "", "type": "string", "group": "ui"},
    {"key": "announcement_enabled", "value": False, "type": "bool", "group": "ui"},
    {"key": "allow_guest_chat", "value": True, "type": "bool", "group": "ui"},
    {"key": "allow_registration", "value": True, "type": "bool", "group": "ui"},
    {"key": "allow_google_login", "value": False, "type": "bool", "group": "ui"},
    {"key": "show_starter_prompts", "value": True, "type": "bool", "group": "ui"},
    {"key": "quick_links", "value": DEFAULT_QUICK_LINKS, "type": "json", "group": "ui"},
    {"key": "max_message_chars", "value": 4000, "type": "int", "group": "ui"},
    {"key": "max_history_turns", "value": 20, "type": "int", "group": "ui"},

    # --- Nhóm Vận hành ---
    {"key": "mock_mode", "value": os.getenv("BDU_MOCK_MODE", "0") == "1", "type": "bool", "group": "runtime"},
    {"key": "max_concurrency", "value": max(1, int(os.getenv("BDU_MAX_CONCURRENCY", "1"))), "type": "int", "group": "runtime"},
]


def _ensure_column(conn, table: str, column: str, ddl_suffix: str) -> None:
    """Bổ sung cột mới vào bảng SQLite hiện có nếu chưa tồn tại (an toàn cho dữ liệu cũ)."""
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl_suffix}")


def _needs_one_time_migration_and_backup(db_path: Path) -> bool:
    """
    Kiểm tra nếu tệp SQLite đã tồn tại dữ liệu cũ và chưa chạy xong các migration 1 lần,
    thực hiện sao lưu nguyên vẹn qua API `sqlite3.Connection.backup()` trước khi chỉnh sửa.
    """
    if not db_path.is_file() or db_path.stat().st_size == 0:
        return False

    has_existing_configs = False
    applied_keys: set[str] = set()
    with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "system_configs" in tables:
            cnt = conn.execute("SELECT COUNT(*) FROM system_configs").fetchone()[0]
            has_existing_configs = cnt > 0
        if "schema_migrations" in tables:
            applied_keys = {
                r[0] for r in conn.execute("SELECT migration_key FROM schema_migrations").fetchall()
            }

    needed = has_existing_configs and (
        MIGRATION_BRAND_CHATBDU_KEY not in applied_keys
        or MIGRATION_ACCOUNT_KEY not in applied_keys
        or MIGRATION_V10_DEFAULT_MODEL_KEY not in applied_keys
        or MIGRATION_V10_SYSTEM_PROMPT_KEY not in applied_keys
    )
    if not needed:
        return False

    backup_dir = db_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    backup_path = backup_dir / f"auto_pre_migration_{stamp}.sqlite3"
    backup_path.touch(mode=0o600, exist_ok=False)
    with contextlib.closing(sqlite3.connect(str(db_path))) as src_conn:
        with contextlib.closing(sqlite3.connect(str(backup_path))) as dst_conn:
            src_conn.backup(dst_conn)
    logger.info("Đã sao lưu CSDL hiện hữu trước khi chạy migration một lần tới %s", backup_path)
    return True


def _record_migration(conn, migration_key: str, details: Dict[str, Any], now: str) -> None:
    """Ghi nhận migration đã hoàn thành vào bảng `schema_migrations`."""
    conn.execute(
        """
        INSERT INTO schema_migrations (migration_key, applied_at, details_json)
        VALUES (?, ?, ?)
        ON CONFLICT(migration_key) DO UPDATE SET
            applied_at = excluded.applied_at,
            details_json = excluded.details_json
        """,
        (migration_key, now, json.dumps(details, ensure_ascii=False)),
    )


def mark_default_model_migration_superseded(chosen_model: str) -> None:
    """
    Đánh dấu migration đặt model mặc định không ghi đè lại lựa chọn chủ động của Admin
    khi hệ thống khởi động lại sau này.
    """
    now = utc_now()
    with db_session(write=True) as conn:
        for mig_key in (MIGRATION_DEFAULT_MODEL_KEY, MIGRATION_V10_DEFAULT_MODEL_KEY):
            if conn.execute(
                "SELECT 1 FROM schema_migrations WHERE migration_key = ?",
                (mig_key,),
            ).fetchone():
                continue
            _record_migration(
                conn,
                mig_key,
                {"status": "superseded_by_admin", "chosen_model": chosen_model},
                now,
            )


def get_pending_model_migration_notice(
    cfg: Dict[str, Any], ollama_info: Optional[Dict[str, Any]] = None
) -> Optional[str]:
    """
    Trả về cảnh báo rõ ràng cho Admin nếu hệ thống đang chạy thật nhưng chưa thể kích hoạt
    model mặc định Qwen 3.8 27B do Ollama chưa cài tag `qwen3.8:27b`.
    """
    if bool(cfg.get("mock_mode", False)):
        return None
    with db_session() as conn:
        done = conn.execute(
            "SELECT details_json FROM schema_migrations WHERE migration_key = ?",
            (MIGRATION_V10_DEFAULT_MODEL_KEY,),
        ).fetchone()
    if done:
        try:
            details = json.loads(done["details_json"] or "{}")
        except Exception:
            details = {}
        if details.get("status") == "applied_unverified_needs_pull" and str(cfg.get("model") or "") == DEFAULT_OLLAMA_MODEL:
            installed = (ollama_info or {}).get("models") or []
            if not (ollama_info and ollama_info.get("available") and is_model_installed(DEFAULT_OLLAMA_MODEL, installed)):
                return (
                    f"Model mặc định {DEFAULT_OLLAMA_MODEL} chưa sẵn sàng trên Ollama. "
                    f"Vui lòng chạy lệnh trên máy chủ: ollama pull {DEFAULT_OLLAMA_MODEL}"
                )
        return None

    current_model = str(cfg.get("model") or "").strip()
    return (
        f"Đang tạm giữ model '{current_model}' để không gián đoạn dịch vụ do model mặc định mới "
        f"'{DEFAULT_OLLAMA_MODEL}' chưa được cài trên Ollama. Chạy: ollama pull {DEFAULT_OLLAMA_MODEL}"
    )


def _apply_one_time_brand_and_model_migrations(now: str) -> None:
    """
    Chạy các đợt migration một lần an toàn, có kiểm tra trùng lặp (`schema_migrations`):
    1) Đổi tên thương hiệu `BDUChat` -> `ChatBDU` nếu DB cũ chưa chạy.
    2) Chuyển `system_configs.model` sang `qwen3.8:27b` một lần (v1.0-stable); nếu chạy thật
       mà Qwen chưa cài nhưng Gemma 4 26B QAT đang sẵn sàng thì tạm giữ Gemma và cảnh báo Admin.
       Không ghi đè lại lựa chọn của Admin khi khởi động lại.
    3) Nâng cấp phiên bản System Prompt & Planner Prompt mặc định sang v1.0-stable (chỉ áp dụng
       khi bản active là prompt mặc định hệ thống `updated_by IS NULL`; luôn giữ nguyên prompt Admin tự sửa).
    """
    with db_session() as conn:
        applied = {
            r["migration_key"]
            for r in conn.execute("SELECT migration_key FROM schema_migrations").fetchall()
        }
        cfg_rows = conn.execute(
            "SELECT config_key, config_value FROM system_configs WHERE config_key IN ('model', 'mock_mode', 'ollama_url', 'chatbot_title')"
        ).fetchall()
        raw_cfg: Dict[str, Any] = {}
        for r in cfg_rows:
            try:
                raw_cfg[r["config_key"]] = json.loads(r["config_value"])
            except Exception:
                raw_cfg[r["config_key"]] = r["config_value"]

    need_brand_mig = MIGRATION_BRAND_CHATBDU_KEY not in applied
    need_v10_model_mig = MIGRATION_V10_DEFAULT_MODEL_KEY not in applied
    need_v10_prompt_mig = MIGRATION_V10_SYSTEM_PROMPT_KEY not in applied
    if not (need_brand_mig or need_v10_model_mig or need_v10_prompt_mig):
        return

    mock_mode = bool(raw_cfg.get("mock_mode", False))
    ollama_url = str(raw_cfg.get("ollama_url") or "http://127.0.0.1:11434").rstrip("/")
    ollama_info: Optional[Dict[str, Any]] = None
    if need_v10_model_mig and not mock_mode:
        from backend.services.rag_engine_adapter import RagEngineAdapter
        ollama_info = RagEngineAdapter.check_ollama(ollama_url)

    with db_session(write=True) as conn:
        # --- Migration 1 (cũ): Đổi tên thương hiệu BDUChat -> ChatBDU nếu DB chưa từng chạy ---
        if need_brand_mig:
            current_title = str(raw_cfg.get("chatbot_title") or "").strip()
            title_action = "unchanged"
            if current_title.lower() == "bduchat" or not current_title:
                conn.execute(
                    "UPDATE system_configs SET config_value = ?, updated_at = ? WHERE config_key = 'chatbot_title'",
                    (json.dumps("ChatBDU", ensure_ascii=False), now),
                )
                title_action = f"renamed:{current_title}->ChatBDU"
            elif current_title != "ChatBDU":
                title_action = f"preserved_custom:{current_title}"
                logger.warning(
                    "Phát hiện `chatbot_title` đã được tùy chỉnh là %r (khác 'BDUChat'); giữ nguyên không ghi đè.",
                    current_title,
                )

            prompt_updates: List[Dict[str, Any]] = []
            for p_key in ("rag_system_prompt", "dialogue_planner"):
                active_row = conn.execute(
                    "SELECT id, version_no, content FROM prompt_templates WHERE prompt_key = ? AND is_active = 1 LIMIT 1",
                    (p_key,),
                ).fetchone()
                if not active_row:
                    continue
                old_content = str(active_row["content"] or "")
                new_content = old_content
                if "BDUChat" in old_content:
                    new_content = old_content.replace("BDUChat", "ChatBDU")
                elif p_key == "rag_system_prompt" and old_content.startswith("Bạn là trợ lý sinh viên BDU."):
                    new_content = old_content.replace(
                        "Bạn là trợ lý sinh viên BDU.",
                        "Bạn là ChatBDU — Trợ lý sinh viên Trường Đại học Bình Dương.",
                        1,
                    )
                if new_content != old_content:
                    max_ver_row = conn.execute(
                        "SELECT COALESCE(MAX(version_no), 0) AS m FROM prompt_templates WHERE prompt_key = ?",
                        (p_key,),
                    ).fetchone()
                    next_ver = int(max_ver_row["m"]) + 1
                    conn.execute("UPDATE prompt_templates SET is_active = 0 WHERE prompt_key = ?", (p_key,))
                    conn.execute(
                        """
                        INSERT INTO prompt_templates (prompt_key, version_no, content, change_note, is_active, updated_by, created_at)
                        VALUES (?, ?, ?, ?, 1, NULL, ?)
                        """,
                        (p_key, next_ver, new_content, "Cập nhật thương hiệu từ BDUChat sang ChatBDU", now),
                    )
                    prompt_updates.append(
                        {"prompt_key": p_key, "from_version": int(active_row["version_no"]), "to_version": next_ver}
                    )

            brand_details = {"title_action": title_action, "prompt_updates": prompt_updates}
            _record_migration(conn, MIGRATION_BRAND_CHATBDU_KEY, brand_details, now)
            conn.execute(
                """
                INSERT INTO admin_audit_logs (admin_id, action_type, target_table, target_id, diff_json, ip_address, created_at)
                VALUES (NULL, 'migration_brand_chatbdu', 'system_configs,prompt_templates', 'ChatBDU', ?, 'system', ?)
                """,
                (json.dumps(brand_details, ensure_ascii=False), now),
            )

        # --- Migration 2 (v1.0-stable): Chốt model mặc định Qwen 3.8 27B (chỉ 1 lần) ---
        if need_v10_model_mig:
            # Đánh dấu migration Gemma cũ đã được thay thế để không kéo ngược về Gemma
            if MIGRATION_DEFAULT_MODEL_KEY not in applied:
                _record_migration(
                    conn,
                    MIGRATION_DEFAULT_MODEL_KEY,
                    {"status": "superseded_by_v10_qwen38"},
                    now,
                )

            current_model = str(raw_cfg.get("model") or "").strip()
            target_model = resolve_default_model_from_env()
            env_model = str(os.getenv("BDU_MODEL", "") or "").strip()

            if current_model == target_model:
                _record_migration(
                    conn,
                    MIGRATION_V10_DEFAULT_MODEL_KEY,
                    {"status": "already_target", "model": current_model},
                    now,
                )
            elif mock_mode:
                conn.execute(
                    "UPDATE system_configs SET config_value = ?, updated_at = ? WHERE config_key = 'model'",
                    (json.dumps(target_model, ensure_ascii=False), now),
                )
                details = {"status": "applied_mock", "old_model": current_model, "new_model": target_model}
                _record_migration(conn, MIGRATION_V10_DEFAULT_MODEL_KEY, details, now)
                conn.execute(
                    """
                    INSERT INTO admin_audit_logs (admin_id, action_type, target_table, target_id, diff_json, ip_address, created_at)
                    VALUES (NULL, 'migration_v10_default_model', 'system_configs', 'model', ?, 'system', ?)
                    """,
                    (json.dumps(details, ensure_ascii=False), now),
                )
            else:
                installed = (ollama_info or {}).get("models") or []
                ollama_ok = bool((ollama_info or {}).get("available"))
                target_installed = ollama_ok and is_model_installed(target_model, installed)
                current_valid_and_installed = (
                    ollama_ok
                    and is_allowed_model(current_model)
                    and is_model_installed(current_model, installed)
                )

                if target_installed:
                    conn.execute(
                        "UPDATE system_configs SET config_value = ?, updated_at = ? WHERE config_key = 'model'",
                        (json.dumps(target_model, ensure_ascii=False), now),
                    )
                    details = {"status": "applied_real", "old_model": current_model, "new_model": target_model}
                    _record_migration(conn, MIGRATION_V10_DEFAULT_MODEL_KEY, details, now)
                    conn.execute(
                        """
                        INSERT INTO admin_audit_logs (admin_id, action_type, target_table, target_id, diff_json, ip_address, created_at)
                        VALUES (NULL, 'migration_v10_default_model', 'system_configs', 'model', ?, 'system', ?)
                        """,
                        (json.dumps(details, ensure_ascii=False), now),
                    )
                elif current_valid_and_installed and not env_model:
                    # Giữ tạm Gemma 4 26B QAT nếu Qwen 3.8 27B chưa pull trên VM thật
                    logger.warning(
                        "Chưa thể tự động chuyển mặc định sang '%s' vì model chưa có trên Ollama. "
                        "Đang tạm giữ '%s'. Chạy lệnh: ollama pull %s",
                        target_model,
                        current_model,
                        target_model,
                    )
                else:
                    conn.execute(
                        "UPDATE system_configs SET config_value = ?, updated_at = ? WHERE config_key = 'model'",
                        (json.dumps(target_model, ensure_ascii=False), now),
                    )
                    details = {
                        "status": "applied_unverified_needs_pull",
                        "old_model": current_model,
                        "new_model": target_model,
                        "ollama_available": ollama_ok,
                    }
                    _record_migration(conn, MIGRATION_V10_DEFAULT_MODEL_KEY, details, now)
                    logger.warning(
                        "Đã đặt model mặc định thành '%s' nhưng chưa xác nhận được trên Ollama (ollama_ok=%s). "
                        "Nếu chạy thật, hãy kiểm tra: ollama pull %s",
                        target_model,
                        ollama_ok,
                        target_model,
                    )

        # --- Migration 3 (v1.0-stable): Cập nhật System Prompt & Planner mặc định (chỉ 1 lần, bảo toàn prompt Admin tự sửa) ---
        if need_v10_prompt_mig:
            prompt_mig_details: List[Dict[str, Any]] = []
            for p_key, target_content in (
                ("rag_system_prompt", DEFAULT_SYSTEM_PROMPT),
                ("dialogue_planner", DEFAULT_PLANNER_PROMPT),
            ):
                active_row = conn.execute(
                    "SELECT id, version_no, content, updated_by FROM prompt_templates WHERE prompt_key = ? AND is_active = 1 LIMIT 1",
                    (p_key,),
                ).fetchone()
                if not active_row:
                    conn.execute(
                        """
                        INSERT INTO prompt_templates (prompt_key, version_no, content, change_note, is_active, updated_by, created_at)
                        VALUES (?, 1, ?, 'Phiên bản mặc định v1.0-stable (ChatBDU)', 1, NULL, ?)
                        """,
                        (p_key, target_content, now),
                    )
                    prompt_mig_details.append({"prompt_key": p_key, "status": "seeded_v1"})
                    continue

                if active_row["updated_by"] is not None:
                    # Admin đã chủ động tạo/chỉnh sửa prompt -> bảo toàn nguyên vẹn, không ghi đè
                    prompt_mig_details.append(
                        {"prompt_key": p_key, "status": "preserved_custom_admin_prompt", "version": int(active_row["version_no"])}
                    )
                    continue

                old_content = str(active_row["content"] or "")
                if old_content.strip() == target_content.strip():
                    prompt_mig_details.append(
                        {"prompt_key": p_key, "status": "already_up_to_date", "version": int(active_row["version_no"])}
                    )
                    continue

                max_ver_row = conn.execute(
                    "SELECT COALESCE(MAX(version_no), 0) AS m FROM prompt_templates WHERE prompt_key = ?",
                    (p_key,),
                ).fetchone()
                next_ver = int(max_ver_row["m"]) + 1
                conn.execute("UPDATE prompt_templates SET is_active = 0 WHERE prompt_key = ?", (p_key,))
                conn.execute(
                    """
                    INSERT INTO prompt_templates (prompt_key, version_no, content, change_note, is_active, updated_by, created_at)
                    VALUES (?, ?, ?, 'Nâng cấp mặc định v1.0-stable (ChatBDU)', 1, NULL, ?)
                    """,
                    (p_key, next_ver, target_content, now),
                )
                prompt_mig_details.append(
                    {"prompt_key": p_key, "status": "upgraded", "from_version": int(active_row["version_no"]), "to_version": next_ver}
                )

            _record_migration(conn, MIGRATION_V10_SYSTEM_PROMPT_KEY, {"prompts": prompt_mig_details}, now)
            conn.execute(
                """
                INSERT INTO admin_audit_logs (admin_id, action_type, target_table, target_id, diff_json, ip_address, created_at)
                VALUES (NULL, 'migration_v10_system_prompt', 'prompt_templates', 'all', ?, 'system', ?)
                """,
                (json.dumps({"prompts": prompt_mig_details}, ensure_ascii=False), now),
            )


def run_migrations() -> None:
    """
    Khởi tạo toàn bộ bảng SQLite từ schema_ddl.sql, nâng cấp an toàn các cột mới cho DB cũ,
    seed dữ liệu mặc định và thực thi các đợt migration một lần có sao lưu.
    """
    ddl_sql = DDL_PATH.read_text(encoding="utf-8")
    now = utc_now()
    db_path = get_settings().database_path
    _needs_one_time_migration_and_backup(db_path)

    with db_session(write=True) as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(ddl_sql)

        # Nâng cấp không phá hủy các cột mới cho DB cũ trước khi tạo chỉ mục phụ thuộc
        _ensure_column(conn, "chat_sessions", "guest_id", "TEXT DEFAULT NULL")
        _ensure_column(conn, "chat_turns", "request_payload_hash", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "turn_retrieval_traces", "config_revision", "INTEGER DEFAULT NULL")
        _ensure_column(conn, "turn_retrieval_traces", "corpus_generation", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "turn_retrieval_traces", "prompt_versions_json", "TEXT NOT NULL DEFAULT '{}'")
        _ensure_column(conn, "documents", "doc_sha256", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "documents", "error_detail", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "corpus_versions", "active_generation_id", "TEXT NOT NULL DEFAULT ''")

        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_chat_sessions_guest ON chat_sessions(guest_id, deleted_at, is_pinned DESC, updated_at DESC)"
        )

        # Admin bootstrap: never recreate a public default password.
        admin = conn.execute("SELECT * FROM users WHERE username='admin' COLLATE NOCASE").fetchone()
        if admin is not None and admin["role"] != "admin":
            raise RuntimeError("Tên tài khoản quản trị admin đang bị chiếm bởi tài khoản không có quyền admin. Cần kiểm tra CSDL thủ công.")
        if admin is None or not admin["has_password"] or admin["auth_provider"] != "local" or not admin["is_active"] or verify_password("1234", admin["password_hash"]):
            password = os.getenv("BDU_INITIAL_ADMIN_PASSWORD", "")
            if not password:
                raise RuntimeError("Cần đặt BDU_INITIAL_ADMIN_PASSWORD (ít nhất 12 ký tự) để tạo/đổi mật khẩu Admin mặc định trước khi khởi động.")
            validate_password(password)
            if admin is None:
                conn.execute("""INSERT INTO users (username,email,password_hash,role,display_name,student_id,auth_provider,has_password,avatar_url,created_at)
                              VALUES ('admin','admin@bdu.edu.vn',?,'admin','Quản trị viên BDU','ADMIN','local',1,'preset:shield',?)""", (hash_password(password), now))
            else:
                if admin["role"] != "admin":
                    raise RuntimeError("Tài khoản admin hiện có không mang quyền admin; cần kiểm tra CSDL thủ công.")
                conn.execute("UPDATE users SET password_hash=?,auth_provider='local',has_password=1,is_active=1 WHERE id=?", (hash_password(password),admin["id"]))
                conn.execute("UPDATE user_sessions SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL", (now,admin["id"]))

        # No demo student seed in production. Invalidate credentials issued by the old
        # email-only Google path; preserve accounts and all conversations.
        if not conn.execute("SELECT 1 FROM schema_migrations WHERE migration_key=?",(MIGRATION_ACCOUNT_KEY,)).fetchone():
            revoked=conn.execute("UPDATE user_sessions SET revoked_at=? WHERE revoked_at IS NULL",(now,)).rowcount
            locked=conn.execute("UPDATE users SET is_active=0 WHERE auth_provider='google' AND is_active=1").rowcount
            demo=conn.execute("SELECT * FROM users WHERE username='sinhvien' COLLATE NOCASE AND role='student'").fetchone()
            if demo and verify_password("1234",demo["password_hash"]):
                conn.execute("UPDATE users SET is_active=0 WHERE id=?",(demo["id"],))
            _record_migration(conn,MIGRATION_ACCOUNT_KEY,{"revoked_sessions":revoked,"locked_legacy_google_accounts":locked,"demo_account_checked":bool(demo)},now)

        # 3. Seed phiên bản dữ liệu gốc v7.5.0 (tương thích với tên kho bdu-knowledge-v1)
        if not conn.execute("SELECT 1 FROM corpus_versions WHERE version_tag = 'v7.5.0'").fetchone():
            conn.execute(
                """
                INSERT INTO corpus_versions (
                    version_tag, engine_version, description, total_documents, total_chunks, is_active, created_at
                ) VALUES ('v7.5.0', ?, 'Dữ liệu nền chuẩn Trường Đại học Bình Dương (bdu-knowledge-v1 / nguồn v7.5.0, 19.994 chunks)', 0, 19994, 1, ?)
                """,
                (ENGINE_VERSION, now),
            )

        # 4. Seed cấu hình mặc định trong system_configs
        for item in DEFAULT_SYSTEM_CONFIGS:
            if not conn.execute("SELECT 1 FROM system_configs WHERE config_key = ?", (item["key"],)).fetchone():
                seed_value = resolve_default_model_from_env() if item["key"] == "model" else item["value"]
                conn.execute(
                    """
                    INSERT INTO system_configs (config_key, config_value, value_type, config_group, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        item["key"],
                        json.dumps(seed_value, ensure_ascii=False),
                        item["type"],
                        item["group"],
                        now,
                    ),
                )

        # Keep the persisted flag false until a real Google Identity integration is available.
        conn.execute("UPDATE system_configs SET config_value=? WHERE config_key='allow_google_login'", (json.dumps(False),))

        # Chuyển đường dẫn avatar mặc định cũ (.jpg) sang ảnh PNG nền trong suốt (giữ nguyên nếu Admin đã upload ảnh riêng)
        conn.execute(
            "UPDATE system_configs SET config_value = ?, updated_at = ? WHERE config_key = 'bot_avatar_url' AND config_value = ?",
            (json.dumps("/bdu-bot-avatar.png", ensure_ascii=False), now, json.dumps("/bdu-bot-avatar.jpg", ensure_ascii=False)),
        )

        # Đồng bộ biến môi trường BDU_MOCK_MODE nếu được truyền rõ lúc khởi chạy
        if "BDU_MOCK_MODE" in os.environ:
            conn.execute(
                "UPDATE system_configs SET config_value = ?, updated_at = ? WHERE config_key = 'mock_mode'",
                (json.dumps(os.getenv("BDU_MOCK_MODE") == "1"), now),
            )

        # 5. Seed phiên bản Prompt gốc (v1) cho rag_system_prompt & dialogue_planner
        for p_key, p_content in (
            ("rag_system_prompt", DEFAULT_SYSTEM_PROMPT),
            ("dialogue_planner", DEFAULT_PLANNER_PROMPT),
        ):
            if not conn.execute("SELECT 1 FROM prompt_templates WHERE prompt_key = ?", (p_key,)).fetchone():
                conn.execute(
                    """
                    INSERT INTO prompt_templates (prompt_key, version_no, content, change_note, is_active, created_at)
                    VALUES (?, 1, ?, 'Phiên bản mặc định v1.0-stable (ChatBDU)', 1, ?)
                    """,
                    (p_key, p_content, now),
                )

        # 6. Seed 6 câu hỏi gợi ý chủ đề mặc định nếu bảng trống
        if conn.execute("SELECT COUNT(*) AS c FROM starter_prompts").fetchone()["c"] == 0:
            for idx, sp in enumerate(DEFAULT_STARTER_PROMPTS):
                conn.execute(
                    """
                    INSERT INTO starter_prompts (category, title, question, sort_order, is_active, updated_at)
                    VALUES (?, ?, ?, ?, 1, ?)
                    """,
                    (sp["category"], sp["title"], sp["question"], idx, now),
                )

    # 7. Thực thi các đợt migration một lần cho CSDL hiện hữu (ngoài lock ghi khi cần kiểm tra Ollama)
    _apply_one_time_brand_and_model_migrations(now)
