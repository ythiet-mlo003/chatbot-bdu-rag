"""
Tệp: backend/core/model_catalog.py
Phân hệ: Hạ tầng Backend — Quản lý danh mục Model chính thức
Mục đích:
    Cầu nối re-export allowlist 2 model chính thức (`qwen3.8:27b` mặc định,
    `gemma4:26b-a4b-it-qat` thay thế) và helper `think` từ `rag_engine.model_compat`,
    đồng thời dựng payload trạng thái cài đặt Ollama phục vụ API Admin/Health
    và phân giải biến môi trường `BDU_MODEL`.
"""
from __future__ import annotations

import os
from typing import Any, Dict, Iterable, List

from rag_engine.model_compat import (
    ALLOWED_MODEL_MAP,
    ALLOWED_MODEL_TAGS,
    DEFAULT_OLLAMA_MODEL,
    OFFICIAL_MODELS,
    get_model_spec,
    is_allowed_model,
    is_model_installed,
    ollama_think_option,
)

__all__ = [
    "DEFAULT_OLLAMA_MODEL",
    "OFFICIAL_MODELS",
    "ALLOWED_MODEL_TAGS",
    "ALLOWED_MODEL_MAP",
    "is_allowed_model",
    "get_model_spec",
    "ollama_think_option",
    "is_model_installed",
    "resolve_default_model_from_env",
    "build_allowed_models_payload",
]


def resolve_default_model_from_env() -> str:
    """
    Đọc biến môi trường `BDU_MODEL`; chỉ chấp nhận nếu khớp chính xác allowlist,
    ngược lại luôn dùng `DEFAULT_OLLAMA_MODEL` (`qwen3.8:27b`).
    """
    env_val = str(os.getenv("BDU_MODEL", "") or "").strip()
    if is_allowed_model(env_val):
        return env_val
    return DEFAULT_OLLAMA_MODEL


def build_allowed_models_payload(
    *,
    installed_models: Iterable[str] | None,
    active_model: str | None,
    ollama_available: bool | None,
    mock_mode: bool,
) -> List[Dict[str, Any]]:
    """
    Dựng danh sách đúng 2 model chính thức theo thứ tự cho Admin UI và API trạng thái,
    kèm cờ đã cài đặt (`/api/tags`), model đang hoạt động và quyền kích hoạt.
    Khi `mock_mode=True`, giữ `installed=None` để không giả báo model thật đã cài.
    """
    installed_list = list(installed_models or [])
    active_tag = str(active_model or "").strip()
    out: List[Dict[str, Any]] = []
    for item in OFFICIAL_MODELS:
        tag = item["tag"]
        installed = (
            None
            if mock_mode
            else (is_model_installed(tag, installed_list) if ollama_available else (False if ollama_available is False else None))
        )
        can_activate = bool(mock_mode or (ollama_available and installed))
        out.append(
            {
                "order": item["order"],
                "display_name": item["display_name"],
                "tag": tag,
                "think": item["think"],
                "role": item["role"],
                "is_default": bool(item["is_default"]),
                "is_active": active_tag == tag,
                "installed": installed,
                "can_activate": can_activate,
                "mock_mode": bool(mock_mode),
                "pull_command": item["pull_command"],
            }
        )
    return out
