"""
Tệp: rag_engine/model_compat.py
Phân hệ: Hybrid Retrieval v1.0 (`v1.0-stable`) — Quản lý Model LLM chính thức
Mục đích:
    Cung cấp nguồn cấu hình chính thức duy nhất cho đúng 2 model LLM Ollama được phép
    (Qwen 3.8 27B mặc định, Gemma 4 26B-A4B QAT thay thế ưu tiên tốc độ) và quy tắc
    tương thích tham số suy luận (`think: false`) khi gọi `/api/chat`.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, Optional, Tuple

# Tag Ollama mặc định chính thức của ChatBDU v1.0-stable
DEFAULT_OLLAMA_MODEL: str = "qwen3.8:27b"

# Danh sách đúng 2 model chính thức theo thứ tự bắt buộc
OFFICIAL_MODELS: Tuple[Dict[str, Any], ...] = (
    {
        "order": 1,
        "display_name": "Qwen 3.8 27B",
        "tag": "qwen3.8:27b",
        "think": False,
        "role": "Mặc định",
        "is_default": True,
        "pull_command": "ollama pull qwen3.8:27b",
    },
    {
        "order": 2,
        "display_name": "Gemma 4 26B-A4B (QAT)",
        "tag": "gemma4:26b-a4b-it-qat",
        "think": False,
        "role": "Thay thế, ưu tiên tốc độ",
        "is_default": False,
        "pull_command": "ollama pull gemma4:26b-a4b-it-qat",
    },
)

ALLOWED_MODEL_TAGS: Tuple[str, ...] = tuple(item["tag"] for item in OFFICIAL_MODELS)
ALLOWED_MODEL_MAP: Dict[str, Dict[str, Any]] = {item["tag"]: item for item in OFFICIAL_MODELS}


def is_allowed_model(tag: Any) -> bool:
    """Kiểm tra tag model có nằm chính xác trong danh sách 2 model chính thức hay không."""
    if not isinstance(tag, str):
        return False
    return tag.strip() in ALLOWED_MODEL_MAP


def get_model_spec(tag: Any) -> Optional[Dict[str, Any]]:
    """Lấy bản sao metadata của một model hợp lệ trong allowlist."""
    if not isinstance(tag, str):
        return None
    spec = ALLOWED_MODEL_MAP.get(tag.strip())
    return dict(spec) if spec is not None else None


def ollama_think_option(model: Any) -> bool:
    """
    Trả giá trị `think` tương thích khi gọi Ollama `/api/chat`.
    Cả hai model chính thức (`qwen3.8:27b` và `gemma4:26b-a4b-it-qat`) đều dùng `False`.
    """
    cleaned = str(model or "").strip()
    spec = ALLOWED_MODEL_MAP.get(cleaned)
    if spec is not None:
        return bool(spec["think"])
    return False


def is_model_installed(tag: Any, installed_models: Iterable[str] | None) -> bool:
    """
    Xác nhận model đã được cài trên Ollama dựa trên danh sách `/api/tags`.
    So khớp chính xác từng tag sau strip(), không chấp nhận alias khác lượng tử/kích thước.
    """
    if not isinstance(tag, str) or not tag.strip():
        return False
    target = tag.strip()
    installed_set = {str(m or "").strip() for m in (installed_models or []) if str(m or "").strip()}
    return target in installed_set
