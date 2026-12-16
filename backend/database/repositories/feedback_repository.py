"""
Tệp: backend/database/repositories/feedback_repository.py
Phân hệ: Quản lý phản hồi & lỗ hổng tri thức
Mục đích:
    Thao tác với bảng `turn_feedbacks` để lưu đánh giá Like/Dislike từ sinh viên
    và hỗ trợ Admin lọc, đánh dấu quy trình xử lý (`open` -> `reviewed` -> `resolved`).
"""
from typing import Any, Dict, List, Optional

from backend.database.sqlite_connection import db_session, utc_now


def get_turn_for_feedback(turn_id: str) -> Optional[Dict[str, Any]]:
    """
    Tra cứu thông tin lượt hỏi đáp kèm chủ sở hữu phiên (`user_id`, `guest_id`, `deleted_at`)
    để xác thực quyền gửi phản hồi và lấy câu hỏi/câu trả lời xác thực từ DB.
    """
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT ct.turn_id, ct.session_id, ct.question, ct.answer,
                   cs.user_id, cs.guest_id, cs.deleted_at
            FROM chat_turns ct
            JOIN chat_sessions cs ON cs.session_id = ct.session_id
            WHERE ct.turn_id = ?
            """,
            (turn_id,),
        ).fetchone()
        return dict(row) if row else None


def create_feedback(
    question: str,
    answer: str,
    rating: str,
    reason_code: str = "",
    comment: str = "",
    turn_id: Optional[str] = None,
    user_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Lưu phản hồi Like ('up') hoặc Dislike ('down') của người dùng vào CSDL."""
    now = utc_now()
    with db_session(write=True) as conn:
        valid_turn_id = turn_id or None
        stored_q = question
        stored_a = answer
        if valid_turn_id:
            row = conn.execute(
                "SELECT turn_id, question, answer FROM chat_turns WHERE turn_id = ?",
                (valid_turn_id,),
            ).fetchone()
            if not row:
                raise ValueError("Không tìm thấy lượt hỏi đáp cần đánh giá.")
            stored_q = row["question"]
            stored_a = row["answer"]

        cur = conn.execute(
            """
            INSERT INTO turn_feedbacks (
                turn_id, user_id, question, answer, rating, reason_code, comment, review_status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?)
            """,
            (valid_turn_id, user_id, stored_q, stored_a, rating, reason_code or "", comment.strip()[:600], now),
        )
        row = conn.execute("SELECT * FROM turn_feedbacks WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


def list_feedbacks_for_admin(
    rating_filter: str = "all",
    review_status: str = "all",
    limit: int = 80,
) -> List[Dict[str, Any]]:
    """Liệt kê danh sách phản hồi kèm thông tin lượt hỏi đáp liên quan để Admin xem xét."""
    with db_session() as conn:
        clauses = []
        params: List[Any] = []
        if rating_filter in {"up", "down"}:
            clauses.append("f.rating = ?")
            params.append(rating_filter)
        if review_status in {"open", "reviewed", "resolved"}:
            clauses.append("f.review_status = ?")
            params.append(review_status)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(200, limit)))
        rows = conn.execute(
            f"""
            SELECT f.*,
                   COALESCE(u.display_name, 'Khách') AS user_name,
                   COALESCE(u.email, '') AS user_email,
                   COALESCE(adm.display_name, '') AS reviewer_name,
                   ct.status AS turn_status,
                   ct.campus_scope,
                   ct.detected_topic,
                   ct.duration_sec
            FROM turn_feedbacks f
            LEFT JOIN users u ON u.id = f.user_id
            LEFT JOIN users adm ON adm.id = f.reviewed_by
            LEFT JOIN chat_turns ct ON ct.turn_id = f.turn_id
            {where_sql}
            ORDER BY CASE f.review_status WHEN 'open' THEN 0 WHEN 'reviewed' THEN 1 ELSE 2 END, f.id DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
        return [dict(r) for r in rows]


def update_feedback_review_status(
    feedback_id: int,
    review_status: str,
    admin_id: int,
) -> Optional[Dict[str, Any]]:
    """Cập nhật trạng thái xử lý phản hồi ('open' | 'reviewed' | 'resolved')."""
    if review_status not in {"open", "reviewed", "resolved"}:
        raise ValueError("Trạng thái xử lý không hợp lệ.")
    with db_session(write=True) as conn:
        row = conn.execute("SELECT 1 FROM turn_feedbacks WHERE id = ?", (feedback_id,)).fetchone()
        if not row:
            return None
        conn.execute(
            "UPDATE turn_feedbacks SET review_status = ?, reviewed_by = ? WHERE id = ?",
            (review_status, admin_id, feedback_id),
        )
        updated = conn.execute("SELECT * FROM turn_feedbacks WHERE id = ?", (feedback_id,)).fetchone()
        return dict(updated)
