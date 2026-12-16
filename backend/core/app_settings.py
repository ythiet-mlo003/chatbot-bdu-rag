"""
Tệp: backend/core/app_settings.py
Phân hệ: Hạ tầng Backend
Mục đích:
    Đọc các biến môi trường (.env hoặc .env.backend) và chuẩn hóa thành đối tượng Settings
    dùng chung cho toàn bộ FastAPI Backend và tầng Database.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

# Thư mục gốc toàn dự án (chứa rag_engine/, backend/, frontend/)
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Nạp tệp .env nếu có thư viện python-dotenv
try:
    from dotenv import load_dotenv
    for candidate in (PROJECT_ROOT / ".env", PROJECT_ROOT / ".env.backend", PROJECT_ROOT / "backend" / ".env"):
        if candidate.is_file():
            load_dotenv(candidate, override=False)
            break
except ImportError:
    pass


def _parse_origins(raw: str | None) -> list[str]:
    """Tách chuỗi CORS origins thành danh sách URL sạch."""
    if not raw or raw.strip() == "*":
        return ["*"]
    return [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]


def _resolve_path(raw: str | None, base: Path, default_rel: Path) -> Path:
    """Chuyển đổi đường dẫn tương đối sang tuyệt đối dựa trên thư mục gốc dự án."""
    path = Path(raw).expanduser() if raw else default_rel
    if not path.is_absolute():
        path = base / path
    return path.resolve()


@dataclass(frozen=True)
class AppSettings:
    """Lớp lưu cấu hình tĩnh lúc khởi động máy chủ."""
    project_root: Path
    data_root: Path
    database_path: Path
    uploads_dir: Path
    doc_vectors_dir: Path
    snapshots_dir: Path
    logs_dir: Path
    frontend_dist_dir: Path
    cors_origins: list[str]
    api_host: str
    api_port: int
    cookie_secure: bool = False
    guest_cookie_name: str = "bdu_guest_token"


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    """
    Khởi tạo và cache cấu hình tĩnh từ biến môi trường.

    Trả về:
        AppSettings: Đối tượng cấu hình dùng chung toàn ứng dụng.
    """
    root = _resolve_path(os.getenv("BDU_PROJECT_ROOT"), PROJECT_ROOT, PROJECT_ROOT)
    data_root = _resolve_path(os.getenv("BDU_DATA_ROOT"), root, root)
    db_path = _resolve_path(
        os.getenv("BDU_CHAT_DB"),
        root,
        Path("backend") / "data" / "chatbot_bdu_v2.sqlite3",
    )
    uploads_dir = _resolve_path(
        os.getenv("BDU_UPLOADS_DIR"),
        root,
        Path("backend") / "data" / "uploads",
    )
    doc_vectors_dir = _resolve_path(
        os.getenv("BDU_DOC_VECTORS_DIR"),
        db_path.parent,
        Path("doc_vectors"),
    )
    snapshots_dir = _resolve_path(
        os.getenv("BDU_SNAPSHOTS_DIR"),
        db_path.parent,
        Path("snapshots"),
    )
    logs_dir = _resolve_path(
        os.getenv("BDU_LOGS_DIR"),
        root,
        Path("backend") / "logs",
    )
    frontend_dist = root / "frontend" / "dist"
    cookie_secure = os.getenv("BDU_COOKIE_SECURE", "0").strip().lower() in {"1", "true", "yes"}

    return AppSettings(
        project_root=root,
        data_root=data_root,
        database_path=db_path,
        uploads_dir=uploads_dir,
        doc_vectors_dir=doc_vectors_dir,
        snapshots_dir=snapshots_dir,
        logs_dir=logs_dir,
        frontend_dist_dir=frontend_dist,
        cors_origins=_parse_origins(os.getenv("BDU_CORS_ORIGINS", "*")),
        api_host=os.getenv("BDU_API_HOST", "0.0.0.0"),
        api_port=max(1, min(65535, int(os.getenv("BDU_API_PORT", "8000")))),
        cookie_secure=cookie_secure,
    )
