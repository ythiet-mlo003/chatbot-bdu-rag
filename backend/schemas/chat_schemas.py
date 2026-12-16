"""
Tệp: backend/schemas/chat_schemas.py
Phân hệ: Hội thoại RAG & Phản hồi
Mục đích:
    Định nghĩa Pydantic schemas tương thích hợp đồng API 7.5.2.1 (`ChatRequest`, `ChatResponse`,
    `SessionCreateRequest`, `SessionPatchRequest`) kèm phần mở rộng `evidence`, `retrieval_trace` và `FeedbackRequest`.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional
from pydantic import AliasChoices, BaseModel, ConfigDict, Field


class ChatRequest(BaseModel):
    """Yêu cầu gửi câu hỏi tới Chatbot BDU (hỗ trợ cả /chat đồng bộ và /chat/stream SSE)."""
    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)

    message: str = Field(..., min_length=1, max_length=12000, validation_alias=AliasChoices("message", "question"))
    session_id: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("session_id", "sessionId", "conversation_id"),
    )
    request_id: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("request_id", "requestId"),
    )
    default_scope: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("default_scope", "campus_scope"),
    )
    mode: Optional[str] = Field(default=None)


class SessionCreateRequest(BaseModel):
    """Yêu cầu tạo phiên hội thoại mới."""
    title: Optional[str] = Field(default=None, max_length=100)
    default_campus_scope: Optional[str] = Field(default="")


class SessionPatchRequest(BaseModel):
    """Yêu cầu đổi tên hoặc ghim/bỏ ghim cuộc trò chuyện."""
    title: Optional[str] = Field(default=None, max_length=120)
    is_pinned: Optional[bool] = None


class CancelChatRequest(BaseModel):
    """Yêu cầu hủy một lượt xử lý đang chờ hàng đợi hoặc đang chạy."""
    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)

    session_id: str = Field(..., min_length=8, max_length=80)
    request_id: str = Field(..., min_length=8, max_length=80)


class SourceItem(BaseModel):
    """Một mục tài liệu nguồn chính thức hiển thị dưới câu trả lời."""
    title: str
    url: str


class ChatResponse(BaseModel):
    """Cấu trúc phản hồi chuẩn của Backend 7.5.2.1 mở rộng thêm evidence và chi tiết truy xuất."""
    session_id: str
    turn_id: str
    request_id: str
    question: str
    answer: str
    status: str
    action: Optional[str] = None
    method: Optional[str] = None
    new_topic: bool = False
    campus_scope: Optional[str] = None
    detected_topic: Optional[str] = None
    detected_major: Optional[str] = None
    sources: List[SourceItem] = Field(default_factory=list)
    evidence: List[Dict[str, Any]] = Field(default_factory=list)
    created_at: str
    metrics: Dict[str, Any] = Field(default_factory=dict)
    retrieval_details: Optional[Dict[str, Any]] = None


class FeedbackRequest(BaseModel):
    """Dữ liệu đánh giá Like / Dislike cho một câu trả lời."""
    turn_id: Optional[str] = None
    question: str
    answer: str
    rating: str = Field(..., pattern="^(up|down)$")
    reason_code: str = Field(default="", max_length=40)
    comment: str = Field(default="", max_length=600)
