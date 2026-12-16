"""
Tệp: backend/core/exceptions.py
Phân hệ: Hạ tầng Backend
Mục đích:
    Định nghĩa các ngoại lệ nghiệp vụ dùng chung giữa tầng Repository, Scheduler và Router
    nhằm tránh phụ thuộc vòng (circular import).
"""


class SessionAccessError(PermissionError):
    """Không có quyền truy cập phiên hội thoại hoặc phiên đã bị xóa."""

    def __init__(self, detail: str = "Không có quyền truy cập phiên hội thoại.", status_code: int = 403):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


class PayloadConflictError(ValueError):
    """Xung đột idempotency: cùng `(session_id, request_id)` nhưng khác nội dung câu hỏi/tham số."""

    def __init__(self, detail: str = "request_id đã được sử dụng cho một nội dung yêu cầu khác."):
        super().__init__(detail)
        self.detail = detail


class ConfigurationApplyError(RuntimeError):
    """Lỗi khi nạp lại cấu hình hoặc dựng lại Retriever/Corpus snapshot."""
