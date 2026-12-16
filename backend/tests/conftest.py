"""
Tệp: backend/tests/conftest.py
Phân hệ: Kiểm thử tự động Backend ChatBDU
Mục đích:
    Cung cấp môi trường SQLite, uploads, snapshots và dữ liệu giả lập hoàn toàn cô lập
    trong `tmp_path` cho mọi bài test pytest (tuyệt đối không đụng DB thật hoặc 3 tệp v7.5.0 gốc).
"""
from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def fake_bge_embed(texts: list[str]) -> np.ndarray:
    """Sinh vector giả lập xác định 64 chiều đã chuẩn hóa L2 phục vụ test snapshot & VectorStore."""
    vecs = []
    for text in texts:
        seed = int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:8], 16)
        rng = np.random.default_rng(seed)
        vec = rng.standard_normal(64).astype(np.float32)
        vec /= np.linalg.norm(vec)
        vecs.append(vec)
    return np.asarray(vecs, dtype=np.float32)


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Cô lập hoàn toàn CSDL SQLite, uploads, doc_vectors, snapshots và cấu hình môi trường."""
    db_path = tmp_path / "test_chatbot.sqlite3"
    uploads_dir = tmp_path / "uploads"
    doc_vectors_dir = tmp_path / "doc_vectors"
    snapshots_dir = tmp_path / "snapshots"
    logs_dir = tmp_path / "logs"

    monkeypatch.setenv("BDU_CHAT_DB", str(db_path))
    monkeypatch.setenv("BDU_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("BDU_UPLOADS_DIR", str(uploads_dir))
    monkeypatch.setenv("BDU_DOC_VECTORS_DIR", str(doc_vectors_dir))
    monkeypatch.setenv("BDU_SNAPSHOTS_DIR", str(snapshots_dir))
    monkeypatch.setenv("BDU_LOGS_DIR", str(logs_dir))
    monkeypatch.setenv("BDU_MOCK_MODE", "1")
    monkeypatch.setenv("BDU_INITIAL_ADMIN_PASSWORD", "Test-only-Admin-2026!")
    monkeypatch.setenv("BDU_MAX_CONCURRENCY", "1")
    monkeypatch.setenv("BDU_R7521_METADATA_CACHE", "off")

    from backend.core.app_settings import get_settings
    from backend.core.config_manager import config_manager
    from backend.services.corpus_snapshot_service import corpus_snapshot_service
    from backend.services.job_scheduler import GpuJobScheduler
    from backend.services.rag_engine_adapter import engine_adapter

    get_settings.cache_clear()
    config_manager.restore_revision_state(1, 0)
    corpus_snapshot_service._cached_base_sig = None

    # Khởi tạo lại scheduler mới sạch cho mỗi test để tránh giữ trạng thái cũ
    old_scheduler = engine_adapter.scheduler
    engine_adapter.scheduler = GpuJobScheduler(capacity=1)
    engine_adapter._retrievers.clear()
    engine_adapter._active_cache_keys.clear()
    if old_scheduler is not None:
        old_scheduler.shutdown(timeout=2.0)

    yield {
        "tmp_path": tmp_path,
        "db_path": db_path,
        "uploads_dir": uploads_dir,
        "doc_vectors_dir": doc_vectors_dir,
        "snapshots_dir": snapshots_dir,
        "logs_dir": logs_dir,
    }

    engine_adapter.scheduler.shutdown(timeout=2.0)
    engine_adapter._retrievers.clear()
    engine_adapter._active_cache_keys.clear()
    get_settings.cache_clear()


@pytest.fixture()
def app_client(isolated_env):
    """Tạo FastAPI TestClient gắn với môi trường SQLite cô lập."""
    from backend.main import create_app

    app = create_app()
    with TestClient(app) as client:
        # Explicit test fixture, never a production default account.
        from backend.database.repositories.user_repository import create_user_by_admin
        create_user_by_admin("sinhvien", "fixture@student.bdu.edu.vn", "Sinh viên kiểm thử", "Test-only-Student-2026!")
        yield client
