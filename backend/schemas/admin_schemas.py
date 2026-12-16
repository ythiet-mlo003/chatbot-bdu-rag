"""
Tệp: backend/schemas/admin_schemas.py
Phân hệ: Quản trị Admin
Mục đích:
    Định nghĩa Pydantic schemas cho cấu hình LLM/Hybrid Retrieval v1.0, tùy biến UI,
    quản lý Prompt có phiên bản, câu hỏi chủ đề, kho tri thức và quản lý tài khoản.
"""
from backend.core.model_catalog import ALLOWED_MODEL_TAGS, is_allowed_model

from typing import List, Optional
from urllib.parse import urlsplit
from pydantic import BaseModel, Field, field_validator


class QuickLinkItem(BaseModel):
    """Một liên kết nhanh trong menu Sidebar."""
    label: str = Field(..., min_length=1, max_length=60)
    url: str = Field(..., min_length=5, max_length=300)


class StarterPromptItem(BaseModel):
    """Một thẻ câu hỏi chủ đề khởi đầu trên màn hình chào."""
    category: str = Field(..., min_length=1, max_length=50)
    title: str = Field(..., min_length=1, max_length=100)
    question: str = Field(..., min_length=1, max_length=400)
    is_active: bool = Field(default=True)


class AdminConfigUpdateRequest(BaseModel):
    """Cập nhật các tham số trong bảng `system_configs`."""
    # Nhóm LLM
    model: Optional[str] = Field(default=None, min_length=1, max_length=120)
    ollama_url: Optional[str] = Field(default=None, max_length=300)
    num_ctx: Optional[int] = Field(default=None, ge=1024, le=65536)
    num_predict: Optional[int] = Field(default=None, ge=256, le=8192)
    num_predict_max: Optional[int] = Field(default=None, ge=256, le=12000)
    max_context_chars: Optional[int] = Field(default=None, ge=2000, le=40000)
    embed_device: Optional[str] = Field(default=None, pattern="^(cpu|cuda)$")
    rerank_device: Optional[str] = Field(default=None, pattern="^(cpu|cuda)$")
    temperature_rag: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    temperature_social: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    presence_penalty: Optional[float] = Field(default=None, ge=0.0, le=2.0)
    keep_alive: Optional[str] = Field(default=None, min_length=1, max_length=20)
    output_repair: Optional[bool] = None
    history_turns: Optional[int] = Field(default=None, ge=1, le=10)

    # Nhóm 10 tham số Retrieval 7.5.2.1
    retrieval_mode: Optional[str] = Field(default=None, pattern="^(hybrid|bm25|vector)$")
    candidate_cap: Optional[int] = Field(default=None, ge=30, le=240)
    meta_candidate_cap: Optional[int] = Field(default=None, ge=10, le=160)
    expansion_weight: Optional[float] = Field(default=None, ge=0.05, le=0.8)
    decomposition_weight: Optional[float] = Field(default=None, ge=0.1, le=1.0)
    metadata_list_weight: Optional[float] = Field(default=None, ge=0.1, le=1.5)
    rrf_k: Optional[int] = Field(default=None, ge=1, le=200)
    reranker_weight: Optional[float] = Field(default=None, ge=0.1, le=1.0)
    rrf_weight: Optional[float] = Field(default=None, ge=0.0, le=0.8)
    metadata_weight: Optional[float] = Field(default=None, ge=0.0, le=0.5)
    metadata_cache: Optional[str] = None

    # Nhóm Tùy biến UI
    chatbot_title: Optional[str] = Field(default=None, max_length=80)
    bot_avatar_url: Optional[str] = Field(default=None, max_length=500000)
    welcome_notice: Optional[str] = Field(default=None, max_length=400)
    announcement_banner: Optional[str] = Field(default=None, max_length=500)
    announcement_enabled: Optional[bool] = None
    allow_guest_chat: Optional[bool] = None
    allow_registration: Optional[bool] = None
    allow_google_login: Optional[bool] = None
    show_starter_prompts: Optional[bool] = None
    quick_links: Optional[List[QuickLinkItem]] = None
    max_message_chars: Optional[int] = Field(default=None, ge=200, le=12000)
    max_history_turns: Optional[int] = Field(default=None, ge=4, le=100)

    # Nhóm Vận hành
    mock_mode: Optional[bool] = None
    max_concurrency: Optional[int] = Field(default=None, ge=1, le=16)

    @field_validator("model")
    @classmethod
    def _validate_model(cls, v: Optional[str]) -> Optional[str]:
        """Chỉ cho phép đúng 2 tag model chính thức trong allowlist."""
        if v is None:
            return None
        cleaned = v.strip()
        if not is_allowed_model(cleaned):
            allowed = ", ".join(ALLOWED_MODEL_TAGS)
            raise ValueError(f"Model '{cleaned}' không thuộc danh sách được phép ({allowed}).")
        return cleaned

    @field_validator("ollama_url")
    @classmethod
    def _validate_ollama_url(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip().rstrip("/")
        parsed = urlsplit(cleaned)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("Ollama URL phải có định dạng http:// hoặc https:// kèm tên máy chủ.")
        return cleaned

    @field_validator("keep_alive")
    @classmethod
    def _validate_keep_alive(cls, v: Optional[str]) -> Optional[str]:
        """Kiểm tra thời lượng keep_alive hợp lệ cho Ollama (vd: 0, -1, 5m, 10m, 30m, 1h)."""
        if v is None:
            return None
        import re as _re
        cleaned = v.strip()
        if not _re.fullmatch(r"(?:0|-1|\d+(?:ns|us|µs|ms|s|m|h))", cleaned):
            raise ValueError("keep_alive phải có dạng hợp lệ như '0', '-1', '5m', '10m', '30m', '1h'.")
        return cleaned


class PromptCreateRequest(BaseModel):
    """Tạo phiên bản Prompt mới và kích hoạt."""
    prompt_key: str = Field(..., pattern="^(rag_system_prompt|dialogue_planner)$")
    content: str = Field(..., min_length=10)
    change_note: str = Field(default="", max_length=250)


class StarterPromptsReplaceRequest(BaseModel):
    """Cập nhật toàn bộ danh sách câu hỏi chủ đề khởi đầu."""
    items: List[StarterPromptItem]


class FeedbackReviewRequest(BaseModel):
    """Cập nhật trạng thái xử lý của một phản hồi."""
    review_status: str = Field(..., pattern="^(open|reviewed|resolved)$")


class DataVersionCreateRequest(BaseModel):
    """Tạo phiên bản bộ dữ liệu RAG mới."""
    version_tag: str = Field(..., min_length=1, max_length=40)
    description: str = Field(default="", max_length=300)


class AdminUserCreateRequest(BaseModel):
    """Admin tạo mới tài khoản người dùng."""
    username: str = Field(..., min_length=6, max_length=32)
    email: str = Field(..., min_length=5, max_length=120)
    display_name: str = Field(..., min_length=1, max_length=80)
    password: str = Field(..., min_length=12, max_length=128)
    role: str = Field(default="student", pattern="^(student|content_editor|admin)$")
    student_id: str = Field(default="", max_length=32)


class AdminUserRoleRequest(BaseModel):
    """Thay đổi vai trò của tài khoản."""
    role: str = Field(..., pattern="^(student|content_editor|admin)$")


class AdminResetPasswordRequest(BaseModel):
    """Đặt lại mật khẩu cho người dùng."""
    new_password: str = Field(..., min_length=12, max_length=128)
