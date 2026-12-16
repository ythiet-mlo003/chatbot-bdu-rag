"""
Tệp: backend/routers/feedback_router.py
Phân hệ: Phản hồi người dùng
Mục đích:
    Tiếp nhận đánh giá Like/Dislike kèm mã lý do và ghi chú của sinh viên vào bảng `turn_feedbacks`.
    Nếu gắn `turn_id`, xác thực quyền sở hữu phiên chứa lượt đó và lấy question/answer xác thực từ DB.
"""
from fastapi import APIRouter, Depends, HTTPException

from backend.core.session_authz import Principal, authorize_session_access, get_request_principal
from backend.database.repositories import feedback_repository
from backend.schemas.chat_schemas import FeedbackRequest

router = APIRouter(prefix="/api/v1/feedback", tags=["feedback"])


@router.post("")
def submit_feedback(
    payload: FeedbackRequest,
    principal: Principal = Depends(get_request_principal),
):
    """Lưu đánh giá của người dùng cho một câu trả lời của Chatbot BDU."""
    clean_turn_id = (payload.turn_id or "").strip() or None
    verified_question = payload.question
    verified_answer = payload.answer

    if clean_turn_id:
        turn_row = feedback_repository.get_turn_for_feedback(clean_turn_id)
        if not turn_row or turn_row.get("deleted_at") is not None:
            raise HTTPException(status_code=404, detail="Không tìm thấy lượt hỏi đáp cần đánh giá.")
        authorize_session_access(principal, turn_row)
        verified_question = turn_row["question"]
        verified_answer = turn_row["answer"]

    try:
        item = feedback_repository.create_feedback(
            question=verified_question,
            answer=verified_answer,
            rating=payload.rating,
            reason_code=payload.reason_code,
            comment=payload.comment,
            turn_id=clean_turn_id,
            user_id=principal.user_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return {"ok": True, "feedback_id": item["id"]}
