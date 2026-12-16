"""
Tệp: backend/database/repositories/chat_repository.py
Phân hệ: Quản lý hội thoại & lịch sử RAG
Mục đích:
    Thao tác với 5 bảng: `chat_sessions`, `chat_turns`, `turn_sources`,
    `turn_evidences` và `turn_retrieval_traces`.
    Thực thi điều kiện chủ sở hữu (`user_id` hoặc `guest_id`) ngay tại tầng SQLite
    trong transaction ghi để ngăn chiếm phiên khách/xóa/ghi chéo và lưu khóa idempotency.
"""
import json
import uuid
from typing import Any, Dict, List, Optional, Tuple

from backend.core.exceptions import PayloadConflictError, SessionAccessError
from backend.database.sqlite_connection import db_session, utc_now


def normalise_sources(raw_sources: Any) -> List[Dict[str, str]]:
    """
    Chuẩn hóa danh sách nguồn từ định dạng tuple `(url, title)` của lõi RAG
    sang danh sách object `[{"title": ..., "url": ...}]` chuẩn API Contract 7.5.2.1.
    """
    result: List[Dict[str, str]] = []
    for src in raw_sources or []:
        if isinstance(src, dict):
            url = str(src.get("url") or src.get("source_url") or "").strip()
            title = str(src.get("title") or src.get("name") or url).strip()
        elif isinstance(src, (tuple, list)) and len(src) >= 2:
            url, title = str(src[0]).strip(), str(src[1]).strip()
        else:
            continue
        if url:
            result.append({"title": title or url, "url": url})
    return result


def _owner_predicate(
    expected_user_id: Optional[int],
    expected_guest_id: Optional[str],
) -> Tuple[str, List[Any]]:
    """Tạo mệnh đề WHERE kiểm tra chủ sở hữu phiên (`user_id` hoặc `guest_id`)."""
    if expected_user_id is not None and expected_guest_id is None:
        return "user_id = ?", [int(expected_user_id)]
    if expected_user_id is None and expected_guest_id:
        return "user_id IS NULL AND guest_id = ?", [str(expected_guest_id)]
    raise SessionAccessError("Thiếu thông tin chủ sở hữu phiên hội thoại.", status_code=401)


def _assert_session_owner_in_tx(
    conn,
    session_id: str,
    *,
    expected_user_id: Optional[int] = None,
    expected_guest_id: Optional[str] = None,
):
    """
    Xác minh phiên tồn tại, chưa bị xóa (`deleted_at IS NULL`) và thuộc đúng chủ sở hữu
    bên trong transaction đang giữ khóa ghi.
    """
    row = conn.execute("SELECT * FROM chat_sessions WHERE session_id = ?", (session_id,)).fetchone()
    if not row or row["deleted_at"] is not None:
        raise SessionAccessError("Phiên hội thoại không tồn tại hoặc đã bị xóa.", status_code=404)

    sess_uid = row["user_id"]
    sess_gid = row["guest_id"]
    if sess_uid is None and not sess_gid:
        raise SessionAccessError("Phiên hội thoại cũ chưa gắn chủ sở hữu hợp lệ.", status_code=403)

    if expected_user_id is not None and expected_guest_id is None:
        if sess_uid is not None and int(sess_uid) == int(expected_user_id):
            return row
        raise SessionAccessError("Bạn không có quyền thao tác trên phiên hội thoại này.", status_code=403)

    if expected_user_id is None and expected_guest_id:
        if sess_uid is None and sess_gid == expected_guest_id:
            return row
        raise SessionAccessError("Bạn không có quyền thao tác trên phiên hội thoại này.", status_code=403)

    raise SessionAccessError("Chủ thể không hợp lệ.", status_code=401)


def create_session(
    user_id: Optional[int] = None,
    guest_id: Optional[str] = None,
    title: str = "Cuộc trò chuyện mới",
    default_campus_scope: str = "",
) -> Dict[str, Any]:
    """
    Tạo mới một phiên hội thoại chat với `session_id` UUID do server sinh
    và gắn chặt đúng 1 chủ sở hữu (`user_id` HOẶC `guest_id`).
    """
    if (user_id is None and not guest_id) or (user_id is not None and guest_id is not None):
        raise ValueError("Mỗi phiên hội thoại phải gắn đúng một chủ sở hữu (`user_id` hoặc `guest_id`).")

    sid = str(uuid.uuid4())
    now = utc_now()
    clean_title = (title or "Cuộc trò chuyện mới").strip()[:100] or "Cuộc trò chuyện mới"
    with db_session(write=True) as conn:
        conn.execute(
            """
            INSERT INTO chat_sessions (
                session_id, user_id, guest_id, title, is_pinned, default_campus_scope, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 0, ?, ?, ?)
            """,
            (sid, user_id, guest_id, clean_title, default_campus_scope or "", now, now),
        )
        row = conn.execute("SELECT * FROM chat_sessions WHERE session_id = ?", (sid,)).fetchone()
        item = dict(row)
        item["is_pinned"] = bool(item["is_pinned"])
        return item


def get_session(session_id: str, include_deleted: bool = False) -> Optional[Dict[str, Any]]:
    """Lấy thông tin chi tiết một phiên hội thoại."""
    with db_session() as conn:
        sql = "SELECT * FROM chat_sessions WHERE session_id = ?"
        if not include_deleted:
            sql += " AND deleted_at IS NULL"
        row = conn.execute(sql, (session_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["is_pinned"] = bool(d["is_pinned"])
        return d


def is_session_owned_by(
    session_id: str,
    *,
    expected_user_id: Optional[int] = None,
    expected_guest_id: Optional[str] = None,
) -> bool:
    """Kiểm tra nhanh phiên còn hoạt động và thuộc đúng chủ sở hữu."""
    with db_session() as conn:
        try:
            _assert_session_owner_in_tx(
                conn,
                session_id,
                expected_user_id=expected_user_id,
                expected_guest_id=expected_guest_id,
            )
            return True
        except SessionAccessError:
            return False


def list_sessions(
    user_id: Optional[int] = None,
    guest_id: Optional[str] = None,
    search_q: str = "",
    limit: int = 50,
) -> List[Dict[str, Any]]:
    """
    Liệt kê danh sách phiên hội thoại thuộc về `user_id` hoặc `guest_id`,
    sắp xếp theo ghim lên đầu + mới cập nhật.
    """
    with db_session() as conn:
        clauses = ["cs.deleted_at IS NULL"]
        params: List[Any] = []
        if user_id is not None:
            clauses.append("cs.user_id = ?")
            params.append(int(user_id))
        elif guest_id:
            clauses.append("cs.user_id IS NULL AND cs.guest_id = ?")
            params.append(guest_id)
        else:
            return []

        if search_q.strip():
            like = f"%{search_q.strip()}%"
            clauses.append(
                "(cs.title LIKE ? OR EXISTS (SELECT 1 FROM chat_turns ct2 WHERE ct2.session_id = cs.session_id AND ct2.question LIKE ?))"
            )
            params.extend([like, like])

        where_sql = " AND ".join(clauses)
        params.append(max(1, min(100, limit)))
        rows = conn.execute(
            f"""
            SELECT cs.session_id, cs.user_id, cs.guest_id, cs.title, cs.is_pinned, cs.default_campus_scope,
                   cs.created_at, cs.updated_at, COUNT(ct.turn_id) AS turn_count
            FROM chat_sessions cs
            LEFT JOIN chat_turns ct ON ct.session_id = cs.session_id
            WHERE {where_sql}
            GROUP BY cs.session_id
            ORDER BY cs.is_pinned DESC, cs.updated_at DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
        out: List[Dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["is_pinned"] = bool(item["is_pinned"])
            out.append(item)
        return out


def update_session(
    session_id: str,
    *,
    expected_user_id: Optional[int] = None,
    expected_guest_id: Optional[str] = None,
    title: Optional[str] = None,
    is_pinned: Optional[bool] = None,
) -> Dict[str, Any]:
    """Đổi tên hoặc ghim/bỏ ghim cuộc trò chuyện (bắt buộc đúng chủ sở hữu trong SQL)."""
    owner_sql, owner_params = _owner_predicate(expected_user_id, expected_guest_id)
    with db_session(write=True) as conn:
        _assert_session_owner_in_tx(
            conn,
            session_id,
            expected_user_id=expected_user_id,
            expected_guest_id=expected_guest_id,
        )

        updates: List[str] = []
        params: List[Any] = []
        if title is not None and title.strip():
            updates.append("title = ?")
            params.append(title.strip()[:120])
        if is_pinned is not None:
            updates.append("is_pinned = ?")
            params.append(1 if is_pinned else 0)
        if updates:
            updates.append("updated_at = ?")
            params.append(utc_now())
            params.append(session_id)
            params.extend(owner_params)
            conn.execute(
                f"UPDATE chat_sessions SET {', '.join(updates)} WHERE session_id = ? AND deleted_at IS NULL AND {owner_sql}",
                params,
            )

        updated = conn.execute("SELECT * FROM chat_sessions WHERE session_id = ?", (session_id,)).fetchone()
        item = dict(updated)
        item["is_pinned"] = bool(item["is_pinned"])
        return item


def delete_session(
    session_id: str,
    *,
    expected_user_id: Optional[int] = None,
    expected_guest_id: Optional[str] = None,
) -> bool:
    """
    Xóa mềm phiên hội thoại (tombstone `deleted_at` để chặn request đang chờ tái tạo lại phiên)
    và xóa toàn bộ các lượt hỏi đáp bên trong trong cùng transaction.
    """
    owner_sql, owner_params = _owner_predicate(expected_user_id, expected_guest_id)
    now = utc_now()
    with db_session(write=True) as conn:
        _assert_session_owner_in_tx(
            conn,
            session_id,
            expected_user_id=expected_user_id,
            expected_guest_id=expected_guest_id,
        )
        conn.execute("DELETE FROM chat_turns WHERE session_id = ?", (session_id,))
        cur = conn.execute(
            f"UPDATE chat_sessions SET deleted_at = ?, updated_at = ? WHERE session_id = ? AND deleted_at IS NULL AND {owner_sql}",
            [now, now, session_id, *owner_params],
        )
        return cur.rowcount > 0


def clear_session_history(
    session_id: str,
    *,
    expected_user_id: Optional[int] = None,
    expected_guest_id: Optional[str] = None,
) -> int:
    """Xóa toàn bộ tin nhắn trong phiên (giữ vỏ phiên) sau khi xác thực đúng chủ sở hữu."""
    owner_sql, owner_params = _owner_predicate(expected_user_id, expected_guest_id)
    now = utc_now()
    with db_session(write=True) as conn:
        _assert_session_owner_in_tx(
            conn,
            session_id,
            expected_user_id=expected_user_id,
            expected_guest_id=expected_guest_id,
        )
        cur = conn.execute("DELETE FROM chat_turns WHERE session_id = ?", (session_id,))
        conn.execute(
            f"UPDATE chat_sessions SET updated_at = ? WHERE session_id = ? AND deleted_at IS NULL AND {owner_sql}",
            [now, session_id, *owner_params],
        )
        return cur.rowcount


def claim_guest_sessions(guest_id: str, user_id: int) -> int:
    """
    Chuyển quyền sở hữu toàn bộ phiên khách hợp lệ sang tài khoản `user_id` trong một transaction nguyên tử,
    đồng thời thu hồi định danh khách cũ để không dùng lại được nữa.
    """
    if not guest_id or not user_id:
        return 0
    now = utc_now()
    with db_session(write=True) as conn:
        cur = conn.execute(
            """
            UPDATE chat_sessions
            SET user_id = ?, guest_id = NULL, updated_at = ?
            WHERE user_id IS NULL AND guest_id = ? AND deleted_at IS NULL
            """,
            (int(user_id), now, guest_id),
        )
        conn.execute(
            "UPDATE guest_identities SET revoked_at = ? WHERE guest_id = ? AND revoked_at IS NULL",
            (now, guest_id),
        )
        return cur.rowcount


def get_turn_by_request_id(session_id: str, request_id: str) -> Optional[Dict[str, Any]]:
    """Tìm lượt hỏi đáp đã lưu theo `(session_id, request_id)` để chống gọi LLM trùng khi retry."""
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT ct.* FROM chat_turns ct
            JOIN chat_sessions cs ON cs.session_id = ct.session_id
            WHERE ct.session_id = ? AND ct.request_id = ? AND cs.deleted_at IS NULL
            """,
            (session_id, request_id),
        ).fetchone()
        if not row:
            return None
        return _hydrate_turn_row(conn, row)


def load_recent_turns_for_engine(session_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    """Nạp tối đa `limit` lượt gần nhất theo đúng định dạng dict của `rag_engine.turn_orchestrator`."""
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT raw_turn_json FROM chat_turns
            WHERE session_id = ?
            ORDER BY turn_index DESC, created_at DESC
            LIMIT ?
            """,
            (session_id, max(1, limit)),
        ).fetchall()
        return [json.loads(r["raw_turn_json"]) for r in reversed(rows)]


def save_turn(
    session_id: str,
    request_id: str,
    turn: Dict[str, Any],
    *,
    expected_user_id: Optional[int] = None,
    expected_guest_id: Optional[str] = None,
    request_payload_hash: str = "",
    config_revision: Optional[int] = None,
    corpus_generation: str = "",
    prompt_versions: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Lưu đồng bộ 1 lượt hỏi đáp vào 4 bảng quan hệ trong cùng một transaction ghi.
    Xác minh lại phiên còn tồn tại & thuộc đúng chủ sở hữu bên trong transaction
    để chặn ghi vào phiên đã xóa hoặc phiên đã chuyển chủ trong lúc chờ worker.
    """
    now = turn.get("timestamp") or utc_now()
    turn_id = str(uuid.uuid4())
    question = str(turn.get("question") or "")
    answer = str(turn.get("answer") or "")
    status = str(turn.get("status") or "error")
    action = str(turn.get("action") or "")
    method = str(turn.get("method") or "")
    new_topic = 1 if turn.get("new_topic") else 0
    campus_scope = turn.get("campus_scope")
    detected_topic = turn.get("detected_topic")
    detected_major = turn.get("detected_major")
    mode = str(turn.get("mode") or "hybrid")
    model = str(turn.get("model") or "")
    duration = float(turn.get("duration") or 0.0)
    raw_json = json.dumps(turn, ensure_ascii=False, separators=(",", ":"), default=str)
    prompt_versions_json = json.dumps(prompt_versions or {}, ensure_ascii=False)

    sources_list = normalise_sources(turn.get("sources"))
    evidences_list = turn.get("evidence") or []
    gen = turn.get("generation") or {}

    with db_session(write=True) as conn:
        _assert_session_owner_in_tx(
            conn,
            session_id,
            expected_user_id=expected_user_id,
            expected_guest_id=expected_guest_id,
        )

        existing = conn.execute(
            "SELECT * FROM chat_turns WHERE session_id = ? AND request_id = ?",
            (session_id, request_id),
        ).fetchone()
        if existing:
            stored_hash = existing["request_payload_hash"] or ""
            if request_payload_hash and stored_hash and stored_hash != request_payload_hash:
                raise PayloadConflictError("request_id đã tồn tại cho một câu hỏi hoặc tham số khác.")
            return _hydrate_turn_row(conn, existing)

        max_idx_row = conn.execute(
            "SELECT COALESCE(MAX(turn_index), 0) AS m FROM chat_turns WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        next_idx = int(max_idx_row["m"]) + 1

        conn.execute(
            """
            INSERT INTO chat_turns (
                turn_id, session_id, request_id, turn_index, question, answer, status,
                action, method, new_topic, campus_scope, detected_topic, detected_major,
                retrieval_mode, model_name, duration_sec, request_payload_hash, raw_turn_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                turn_id, session_id, request_id, next_idx, question, answer, status,
                action, method, new_topic, campus_scope, detected_topic, detected_major,
                mode, model, duration, request_payload_hash or "", raw_json, now,
            ),
        )

        for rank_order, src in enumerate(sources_list, 1):
            doc_row = conn.execute(
                "SELECT id FROM documents WHERE source_url = ? LIMIT 1",
                (src["url"],),
            ).fetchone()
            doc_id = doc_row["id"] if doc_row else None
            conn.execute(
                """
                INSERT INTO turn_sources (turn_id, document_id, rank_order, title, url, campus_scope)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (turn_id, doc_id, rank_order, src["title"], src["url"], campus_scope or ""),
            )

        for ev in evidences_list:
            if not isinstance(ev, dict):
                continue
            quote = str(ev.get("quote") or "").strip()
            if not quote:
                continue
            conn.execute(
                """
                INSERT INTO turn_evidences (turn_id, source_index, chunk_id, line_id, quote_text)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    turn_id,
                    int(ev.get("source") or 1),
                    str(ev.get("chunk_id") or ""),
                    str(ev.get("line_id") or ""),
                    quote,
                ),
            )

        conn.execute(
            """
            INSERT INTO turn_retrieval_traces (
                turn_id, rewritten_query, extra_query, prompt_chunk_ids_json,
                timing_json, retrieval_trace_json, context_trace_json,
                prompt_tokens, output_tokens, tokens_per_sec,
                config_revision, corpus_generation, prompt_versions_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                turn_id,
                str(turn.get("query") or ""),
                str(turn.get("extra_query") or ""),
                json.dumps(turn.get("prompt_ids") or [], ensure_ascii=False),
                json.dumps(turn.get("timing") or {}, ensure_ascii=False),
                json.dumps(turn.get("retrieval_trace") or {}, ensure_ascii=False, default=str),
                json.dumps(turn.get("context_trace") or {}, ensure_ascii=False, default=str),
                gen.get("prompt_tokens"),
                gen.get("output_tokens"),
                gen.get("tokens_per_second"),
                config_revision,
                corpus_generation or "",
                prompt_versions_json,
            ),
        )

        auto_title = (question or "Cuộc trò chuyện mới").strip()[:60] or "Cuộc trò chuyện mới"
        conn.execute(
            """
            UPDATE chat_sessions
            SET title = CASE WHEN title = 'Cuộc trò chuyện mới' THEN ? ELSE title END,
                updated_at = ?
            WHERE session_id = ? AND deleted_at IS NULL
            """,
            (auto_title, now, session_id),
        )
        saved_row = conn.execute("SELECT * FROM chat_turns WHERE turn_id = ?", (turn_id,)).fetchone()
        return _hydrate_turn_row(conn, saved_row)


def _hydrate_turn_row(conn, row) -> Dict[str, Any]:
    """Ghép dữ liệu từ `chat_turns` cùng `turn_sources`, `turn_evidences` và `turn_retrieval_traces`."""
    turn_id = row["turn_id"]
    src_rows = conn.execute(
        "SELECT title, url FROM turn_sources WHERE turn_id = ? ORDER BY rank_order ASC",
        (turn_id,),
    ).fetchall()
    ev_rows = conn.execute(
        "SELECT source_index, chunk_id, line_id, quote_text FROM turn_evidences WHERE turn_id = ? ORDER BY id ASC",
        (turn_id,),
    ).fetchall()
    trace_row = conn.execute(
        "SELECT * FROM turn_retrieval_traces WHERE turn_id = ?",
        (turn_id,),
    ).fetchone()

    timing = json.loads(trace_row["timing_json"] or "{}") if trace_row else {}
    generation = {
        "prompt_tokens": trace_row["prompt_tokens"] if trace_row else None,
        "output_tokens": trace_row["output_tokens"] if trace_row else None,
        "tokens_per_sec": trace_row["tokens_per_sec"] if trace_row else None,
    }
    if generation["tokens_per_sec"] is not None:
        generation["tokens_per_second"] = generation["tokens_per_sec"]

    prompt_versions = {}
    if trace_row and "prompt_versions_json" in trace_row.keys():
        try:
            prompt_versions = json.loads(trace_row["prompt_versions_json"] or "{}")
        except Exception:
            prompt_versions = {}

    return {
        "turn_id": turn_id,
        "session_id": row["session_id"],
        "request_id": row["request_id"],
        "request_payload_hash": row["request_payload_hash"] if "request_payload_hash" in row.keys() else "",
        "question": row["question"],
        "answer": row["answer"],
        "status": row["status"],
        "action": row["action"],
        "method": row["method"],
        "new_topic": bool(row["new_topic"]),
        "campus_scope": row["campus_scope"],
        "detected_topic": row["detected_topic"],
        "detected_major": row["detected_major"],
        "mode": row["retrieval_mode"],
        "model": row["model_name"],
        "duration": row["duration_sec"],
        "sources": [{"title": r["title"], "url": r["url"]} for r in src_rows],
        "evidence": [
            {
                "source": r["source_index"],
                "chunk_id": r["chunk_id"],
                "line_id": r["line_id"],
                "quote": r["quote_text"],
            }
            for r in ev_rows
        ],
        "query": trace_row["rewritten_query"] if trace_row else "",
        "extra_query": trace_row["extra_query"] if trace_row and trace_row["extra_query"] else None,
        "prompt_ids": json.loads(trace_row["prompt_chunk_ids_json"] or "[]") if trace_row else [],
        "retrieval_trace": json.loads(trace_row["retrieval_trace_json"] or "{}") if trace_row else {},
        "context_trace": json.loads(trace_row["context_trace_json"] or "{}") if trace_row else {},
        "config_revision": trace_row["config_revision"] if trace_row and "config_revision" in trace_row.keys() else None,
        "corpus_generation": trace_row["corpus_generation"] if trace_row and "corpus_generation" in trace_row.keys() else "",
        "prompt_versions": prompt_versions,
        "timing": timing,
        "generation": generation,
        "created_at": row["created_at"],
    }


def list_session_history(session_id: str, limit: int = 50) -> Dict[str, Any]:
    """Lấy toàn bộ lịch sử lượt hỏi đáp (`turns` và `messages`) của một phiên hội thoại."""
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT * FROM chat_turns
            WHERE session_id = ?
            ORDER BY turn_index DESC, created_at DESC
            LIMIT ?
            """,
            (session_id, max(1, limit)),
        ).fetchall()

        turns: List[Dict[str, Any]] = []
        messages: List[Dict[str, Any]] = []
        for row in reversed(rows):
            item = _hydrate_turn_row(conn, row)
            turns.append(item)
            messages.append({
                "id": f"{item['turn_id']}-user",
                "role": "user",
                "content": item["question"],
                "created_at": item["created_at"],
            })
            messages.append({
                "id": f"{item['turn_id']}-assistant",
                "role": "assistant",
                "content": item["answer"],
                "status": item["status"],
                "sources": item["sources"],
                "created_at": item["created_at"],
            })
        return {"session_id": session_id, "turns": turns, "messages": messages, "count": len(turns)}
