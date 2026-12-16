"""
Tệp: backend/database/repositories/admin_repository.py
Phân hệ: Quản trị & Phân tích hệ thống
Mục đích:
    1) Tổng hợp số liệu Dashboard (KPIs, Chủ đề, Ngành học, Xu hướng ngày, Top tài liệu trích dẫn).
    2) Truy vấn Nhật ký truy xuất sâu (`turn_retrieval_traces`).
    3) Quản lý `system_configs`, phiên bản `prompt_templates` (hỗ trợ Rollback), `starter_prompts`.
    4) Ghi và truy vấn Nhật ký tác động quản trị (`admin_audit_logs`).
"""
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from backend.database.migrations import DEFAULT_STARTER_PROMPTS
from backend.database.sqlite_connection import db_session, utc_now


# ---------- 1. System Configs ----------

def get_all_configs() -> Dict[str, Any]:
    """Đọc toàn bộ cấu hình từ bảng `system_configs` và giải mã JSON về đúng kiểu dữ liệu."""
    with db_session() as conn:
        rows = conn.execute("SELECT config_key, config_value FROM system_configs").fetchall()
        out: Dict[str, Any] = {}
        for r in rows:
            try:
                out[r["config_key"]] = json.loads(r["config_value"])
            except Exception:
                out[r["config_key"]] = r["config_value"]
        return out


def update_configs(updates: Dict[str, Any], admin_id: Optional[int] = None) -> Dict[str, Any]:
    """Cập nhật hàng loạt tham số cấu hình hệ thống vào `system_configs`."""
    now = utc_now()
    with db_session(write=True) as conn:
        for key, value in updates.items():
            if isinstance(value, bool):
                vtype = "bool"
            elif isinstance(value, int):
                vtype = "int"
            elif isinstance(value, float):
                vtype = "float"
            elif isinstance(value, (list, dict)):
                vtype = "json"
            else:
                vtype = "string"

            group = "retrieval_7521" if key in {
                "retrieval_mode", "candidate_cap", "meta_candidate_cap", "expansion_weight",
                "decomposition_weight", "metadata_list_weight", "rrf_k",
                "reranker_weight", "rrf_weight", "metadata_weight", "metadata_cache",
            } else "ui" if key in {
                "chatbot_title", "bot_avatar_url", "welcome_notice", "announcement_banner", "announcement_enabled",
                "allow_guest_chat", "allow_registration", "allow_google_login", "show_starter_prompts", "quick_links",
                "max_message_chars", "max_history_turns",
            } else "runtime" if key in {"mock_mode", "max_concurrency"} else "llm"

            conn.execute(
                """
                INSERT INTO system_configs (config_key, config_value, value_type, config_group, updated_by, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(config_key) DO UPDATE SET
                    config_value = excluded.config_value,
                    value_type = excluded.value_type,
                    updated_by = excluded.updated_by,
                    updated_at = excluded.updated_at
                """,
                (key, json.dumps(value, ensure_ascii=False), vtype, group, admin_id, now),
            )
    return get_all_configs()


# ---------- 2. Prompt Templates (Versioning & Rollback) ----------

def get_active_prompts() -> Dict[str, str]:
    """Lấy nội dung Prompt đang kích hoạt của cả `rag_system_prompt` và `dialogue_planner`."""
    with db_session() as conn:
        rows = conn.execute(
            "SELECT prompt_key, content FROM prompt_templates WHERE is_active = 1"
        ).fetchall()
        return {r["prompt_key"]: r["content"] for r in rows}


def list_prompt_versions(prompt_key: Optional[str] = None) -> List[Dict[str, Any]]:
    """Liệt kê lịch sử các phiên bản Prompt để Admin đối chiếu và Rollback khi cần."""
    with db_session() as conn:
        if prompt_key:
            rows = conn.execute(
                """
                SELECT pt.*, COALESCE(u.display_name, 'Hệ thống') AS author_name
                FROM prompt_templates pt
                LEFT JOIN users u ON u.id = pt.updated_by
                WHERE pt.prompt_key = ?
                ORDER BY pt.version_no DESC
                """,
                (prompt_key,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT pt.*, COALESCE(u.display_name, 'Hệ thống') AS author_name
                FROM prompt_templates pt
                LEFT JOIN users u ON u.id = pt.updated_by
                ORDER BY pt.prompt_key ASC, pt.version_no DESC
                """
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["is_active"] = bool(r["is_active"])
            out.append(d)
        return out


def create_and_activate_prompt(
    prompt_key: str,
    content: str,
    change_note: str,
    admin_id: Optional[int],
) -> Dict[str, Any]:
    """Tạo một phiên bản Prompt mới (tăng version_no) và kích hoạt làm bản chính thức."""
    if prompt_key not in {"rag_system_prompt", "dialogue_planner"}:
        raise ValueError("Mã prompt không hợp lệ.")
    if not content.strip():
        raise ValueError("Nội dung Prompt không được để trống.")

    now = utc_now()
    with db_session(write=True) as conn:
        max_ver = conn.execute(
            "SELECT COALESCE(MAX(version_no), 0) AS m FROM prompt_templates WHERE prompt_key = ?",
            (prompt_key,),
        ).fetchone()["m"]
        next_ver = int(max_ver) + 1
        conn.execute("UPDATE prompt_templates SET is_active = 0 WHERE prompt_key = ?", (prompt_key,))
        cur = conn.execute(
            """
            INSERT INTO prompt_templates (prompt_key, version_no, content, change_note, is_active, updated_by, created_at)
            VALUES (?, ?, ?, ?, 1, ?, ?)
            """,
            (prompt_key, next_ver, content.strip(), change_note.strip()[:250] or f"Cập nhật phiên bản v{next_ver}", admin_id, now),
        )
        row = conn.execute("SELECT * FROM prompt_templates WHERE id = ?", (cur.lastrowid,)).fetchone()
        d = dict(row)
        d["is_active"] = True
        return d


def activate_prompt_version(prompt_id: int) -> Dict[str, Any]:
    """Khôi phục (Rollback) một phiên bản Prompt cũ thành bản đang hoạt động."""
    with db_session(write=True) as conn:
        row = conn.execute("SELECT * FROM prompt_templates WHERE id = ?", (prompt_id,)).fetchone()
        if not row:
            raise ValueError("Không tìm thấy phiên bản Prompt.")
        conn.execute("UPDATE prompt_templates SET is_active = 0 WHERE prompt_key = ?", (row["prompt_key"],))
        conn.execute("UPDATE prompt_templates SET is_active = 1 WHERE id = ?", (prompt_id,))
        updated = conn.execute("SELECT * FROM prompt_templates WHERE id = ?", (prompt_id,)).fetchone()
        d = dict(updated)
        d["is_active"] = True
        return d


# ---------- 3. Starter Prompts ----------

def list_starter_prompts(only_active: bool = False) -> List[Dict[str, Any]]:
    """Lấy danh sách câu hỏi chủ đề khởi đầu theo đúng thứ tự sắp xếp."""
    with db_session() as conn:
        sql = "SELECT * FROM starter_prompts"
        if only_active:
            sql += " WHERE is_active = 1"
        sql += " ORDER BY sort_order ASC, id ASC"
        rows = conn.execute(sql).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["is_active"] = bool(r["is_active"])
            out.append(d)
        return out


def replace_starter_prompts(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Lưu lại toàn bộ danh sách câu hỏi chủ đề khởi đầu do Admin tùy chỉnh."""
    now = utc_now()
    with db_session(write=True) as conn:
        conn.execute("DELETE FROM starter_prompts")
        for idx, item in enumerate(items):
            conn.execute(
                """
                INSERT INTO starter_prompts (category, title, question, sort_order, is_active, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    str(item.get("category") or "").strip()[:50],
                    str(item.get("title") or "").strip()[:100],
                    str(item.get("question") or "").strip()[:400],
                    idx,
                    1 if item.get("is_active", True) else 0,
                    now,
                ),
            )
    return list_starter_prompts()


def reset_starter_prompts_default() -> List[Dict[str, Any]]:
    """Khôi phục danh sách 6 câu hỏi gợi ý mặc định ban đầu."""
    return replace_starter_prompts(DEFAULT_STARTER_PROMPTS)


# ---------- 4. Dashboard Analytics & Retrieval Logs ----------

def get_dashboard_analytics(days: int = 30) -> Dict[str, Any]:
    """
    Tổng hợp số liệu phân tích cho Dashboard Quản trị:
    - KPI tổng quan, phân bổ Trạng thái, Cơ sở, 12 Chủ đề, 10 Ngành học
    - Xu hướng lượt hỏi theo ngày, Top câu hỏi nhiều nhất, Top văn bản trích dẫn nhiều nhất
    - Danh sách câu hỏi thiếu dữ liệu & Thống kê lý do Dislike.
    """
    cutoff_iso = ""
    if days > 0:
        cutoff_iso = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")

    with db_session() as conn:
        time_clause = "WHERE created_at >= ?" if cutoff_iso else ""
        time_params = (cutoff_iso,) if cutoff_iso else ()

        summary = conn.execute(
            f"""
            SELECT
                COUNT(*) AS total_turns,
                SUM(CASE WHEN status IN ('answer', 'form_link', 'link_only', 'identity', 'social', 'general', 'history') THEN 1 ELSE 0 END) AS answered_count,
                SUM(CASE WHEN status = 'partial' THEN 1 ELSE 0 END) AS partial_count,
                SUM(CASE WHEN status = 'refuse' THEN 1 ELSE 0 END) AS refuse_count,
                SUM(CASE WHEN status = 'clarify' THEN 1 ELSE 0 END) AS clarify_count,
                SUM(CASE WHEN status = 'error' THEN 1 ELSE 0 END) AS error_count,
                AVG(duration_sec) AS avg_duration
            FROM chat_turns
            {time_clause}
            """,
            time_params,
        ).fetchone()

        fb_summary = conn.execute(
            f"""
            SELECT
                SUM(CASE WHEN rating = 'up' THEN 1 ELSE 0 END) AS likes,
                SUM(CASE WHEN rating = 'down' THEN 1 ELSE 0 END) AS dislikes,
                SUM(CASE WHEN rating = 'down' AND review_status = 'open' THEN 1 ELSE 0 END) AS open_dislikes
            FROM turn_feedbacks
            {time_clause}
            """,
            time_params,
        ).fetchone()

        user_count = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        conv_count = conn.execute("SELECT COUNT(*) AS c FROM chat_sessions WHERE deleted_at IS NULL").fetchone()["c"]

        status_breakdown = [
            dict(r)
            for r in conn.execute(
                f"SELECT status, COUNT(*) AS count FROM chat_turns {time_clause} GROUP BY status ORDER BY count DESC",
                time_params,
            ).fetchall()
        ]

        campus_breakdown = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT CASE WHEN campus_scope IS NULL OR campus_scope = '' THEN 'unspecified' ELSE campus_scope END AS scope,
                       COUNT(*) AS count
                FROM chat_turns
                {time_clause}
                GROUP BY scope
                ORDER BY count DESC
                """,
                time_params,
            ).fetchall()
        ]

        topic_breakdown = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT COALESCE(NULLIF(detected_topic, ''), 'other') AS topic, COUNT(*) AS count
                FROM chat_turns
                {time_clause}
                GROUP BY topic
                ORDER BY count DESC
                LIMIT 12
                """,
                time_params,
            ).fetchall()
        ]

        major_breakdown = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT detected_major AS major, COUNT(*) AS count
                FROM chat_turns
                WHERE detected_major IS NOT NULL AND detected_major != ''
                {"AND created_at >= ?" if cutoff_iso else ""}
                GROUP BY detected_major
                ORDER BY count DESC
                LIMIT 10
                """,
                time_params,
            ).fetchall()
        ]

        daily_trend = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT substr(created_at, 1, 10) AS day,
                       COUNT(*) AS total,
                       SUM(CASE WHEN status IN ('answer', 'form_link', 'link_only') THEN 1 ELSE 0 END) AS answered,
                       SUM(CASE WHEN status IN ('refuse', 'partial', 'error') THEN 1 ELSE 0 END) AS gap
                FROM chat_turns
                {time_clause}
                GROUP BY day
                ORDER BY day ASC
                LIMIT 31
                """,
                time_params,
            ).fetchall()
        ]

        top_questions = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT question, COUNT(*) AS count,
                       MAX(status) AS last_status,
                       ROUND(AVG(duration_sec), 2) AS avg_duration
                FROM chat_turns
                {time_clause}
                GROUP BY LOWER(TRIM(question))
                ORDER BY count DESC, MAX(created_at) DESC
                LIMIT 12
                """,
                time_params,
            ).fetchall()
        ]

        top_sources = [
            dict(r)
            for r in conn.execute(
                """
                SELECT title, url, COUNT(*) AS cite_count
                FROM turn_sources
                GROUP BY url
                ORDER BY cite_count DESC
                LIMIT 10
                """
            ).fetchall()
        ]

        unanswered = [
            dict(r)
            for r in conn.execute(
                """
                SELECT ct.turn_id, ct.question, ct.status, ct.campus_scope, ct.detected_topic,
                       ct.duration_sec, ct.created_at, COALESCE(tr.rewritten_query, '') AS query
                FROM chat_turns ct
                LEFT JOIN turn_retrieval_traces tr ON tr.turn_id = ct.turn_id
                WHERE ct.status IN ('refuse', 'partial', 'error')
                ORDER BY ct.created_at DESC
                LIMIT 30
                """
            ).fetchall()
        ]

        dislike_reasons = [
            dict(r)
            for r in conn.execute(
                """
                SELECT CASE WHEN reason_code = '' THEN 'other' ELSE reason_code END AS reason_code,
                       COUNT(*) AS count
                FROM turn_feedbacks
                WHERE rating = 'down'
                GROUP BY reason_code
                ORDER BY count DESC
                """
            ).fetchall()
        ]

        return {
            "kpis": {
                "total_turns": summary["total_turns"] or 0,
                "answered_count": summary["answered_count"] or 0,
                "partial_count": summary["partial_count"] or 0,
                "refuse_count": summary["refuse_count"] or 0,
                "clarify_count": summary["clarify_count"] or 0,
                "error_count": summary["error_count"] or 0,
                "avg_duration": round(float(summary["avg_duration"] or 0.0), 2),
                "likes": fb_summary["likes"] or 0,
                "dislikes": fb_summary["dislikes"] or 0,
                "open_dislikes": fb_summary["open_dislikes"] or 0,
                "total_users": user_count,
                "total_conversations": conv_count,
            },
            "status_breakdown": status_breakdown,
            "campus_breakdown": campus_breakdown,
            "topic_breakdown": topic_breakdown,
            "major_breakdown": major_breakdown,
            "daily_trend": daily_trend,
            "top_questions": top_questions,
            "top_sources": top_sources,
            "unanswered": unanswered,
            "dislike_reasons": dislike_reasons,
        }


def list_retrieval_logs(
    status_filter: str = "all",
    campus_filter: str = "all",
    topic_filter: str = "all",
    search_q: str = "",
    limit: int = 60,
) -> List[Dict[str, Any]]:
    """Truy vấn nhật ký hội thoại kèm đầy đủ trace kỹ thuật Retrieval 7.5.2.1."""
    with db_session() as conn:
        clauses = []
        params: List[Any] = []
        if status_filter and status_filter != "all":
            clauses.append("ct.status = ?")
            params.append(status_filter)
        if campus_filter and campus_filter != "all":
            clauses.append("ct.campus_scope = ?")
            params.append(campus_filter)
        if topic_filter and topic_filter != "all":
            clauses.append("ct.detected_topic = ?")
            params.append(topic_filter)
        if search_q.strip():
            like = f"%{search_q.strip()}%"
            clauses.append("(ct.question LIKE ? OR ct.answer LIKE ?)")
            params.extend([like, like])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(200, limit)))
        rows = conn.execute(
            f"""
            SELECT ct.*,
                   COALESCE(u.username, 'guest') AS username,
                   COALESCE(u.display_name, 'Khách') AS user_name,
                   tr.rewritten_query, tr.extra_query, tr.prompt_chunk_ids_json,
                   tr.timing_json, tr.retrieval_trace_json, tr.context_trace_json,
                   tr.prompt_tokens, tr.output_tokens, tr.tokens_per_sec
            FROM chat_turns ct
            LEFT JOIN chat_sessions cs ON cs.session_id = ct.session_id
            LEFT JOIN users u ON u.id = cs.user_id
            LEFT JOIN turn_retrieval_traces tr ON tr.turn_id = ct.turn_id
            {where_sql}
            ORDER BY ct.created_at DESC
            LIMIT ?
            """,
            params,
        ).fetchall()

        turn_ids = [r["turn_id"] for r in rows]
        sources_by_turn: Dict[str, List[Dict[str, Any]]] = {tid: [] for tid in turn_ids}
        evidence_by_turn: Dict[str, List[Dict[str, Any]]] = {tid: [] for tid in turn_ids}
        if turn_ids:
            placeholders = ",".join("?" for _ in turn_ids)
            for sr in conn.execute(
                f"SELECT turn_id, rank_order, title, url FROM turn_sources WHERE turn_id IN ({placeholders}) ORDER BY rank_order ASC",
                turn_ids,
            ).fetchall():
                sources_by_turn.setdefault(sr["turn_id"], []).append({
                    "source_order": sr["rank_order"],
                    "title": sr["title"],
                    "url": sr["url"],
                })
            for er in conn.execute(
                f"SELECT turn_id, source_index, line_id, quote_text FROM turn_evidences WHERE turn_id IN ({placeholders}) ORDER BY id ASC",
                turn_ids,
            ).fetchall():
                evidence_by_turn.setdefault(er["turn_id"], []).append({
                    "source": er["source_index"],
                    "line_id": er["line_id"],
                    "quote": er["quote_text"],
                })

        result = []
        for r in rows:
            tid = r["turn_id"]
            result.append({
                "turn_id": tid,
                "session_id": r["session_id"],
                "username": r["username"],
                "user_name": r["user_name"],
                "question": r["question"],
                "answer": r["answer"],
                "status": r["status"],
                "action": r["action"],
                "method": r["method"],
                "campus_scope": r["campus_scope"],
                "detected_topic": r["detected_topic"],
                "detected_major": r["detected_major"],
                "mode": r["retrieval_mode"],
                "model": r["model_name"],
                "duration": r["duration_sec"],
                "query": r["rewritten_query"] or "",
                "extra_query": r["extra_query"] or "",
                "prompt_ids": json.loads(r["prompt_chunk_ids_json"] or "[]"),
                "timing": json.loads(r["timing_json"] or "{}"),
                "retrieval_trace": json.loads(r["retrieval_trace_json"] or "{}"),
                "context_trace": json.loads(r["context_trace_json"] or "{}"),
                "sources": sources_by_turn.get(tid, []),
                "evidence": evidence_by_turn.get(tid, []),
                "generation": {
                    "prompt_tokens": r["prompt_tokens"],
                    "output_tokens": r["output_tokens"],
                    "tokens_per_second": r["tokens_per_sec"],
                },
                "timestamp": r["created_at"],
            })
        return result


# ---------- 5. Admin Audit Logs ----------

def log_admin_action(
    admin_id: Optional[int],
    action_type: str,
    target_table: str = "",
    target_id: str = "",
    diff: Optional[Dict[str, Any]] = None,
    ip_address: str = "",
) -> None:
    """Ghi lại nhật ký mọi thao tác thay đổi của Admin vào bảng `admin_audit_logs`."""
    with db_session(write=True) as conn:
        conn.execute(
            """
            INSERT INTO admin_audit_logs (admin_id, action_type, target_table, target_id, diff_json, ip_address, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                admin_id,
                action_type,
                target_table,
                str(target_id),
                json.dumps(diff or {}, ensure_ascii=False, default=str),
                ip_address[:45],
                utc_now(),
            ),
        )


def list_admin_audit_logs(limit: int = 80) -> List[Dict[str, Any]]:
    """Liệt kê lịch sử thao tác quản trị mới nhất."""
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT al.*, COALESCE(u.username, 'system') AS admin_username, COALESCE(u.display_name, 'Hệ thống') AS admin_name
            FROM admin_audit_logs al
            LEFT JOIN users u ON u.id = al.admin_id
            ORDER BY al.id DESC
            LIMIT ?
            """,
            (max(1, min(200, limit)),),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["diff"] = json.loads(d.pop("diff_json", "{}") or "{}")
            out.append(d)
        return out
