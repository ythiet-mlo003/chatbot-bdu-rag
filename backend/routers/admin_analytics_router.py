"""
Tệp: backend/routers/admin_analytics_router.py
Phân hệ: Quản trị Admin — Thống kê, Nhật ký & Xử lý phản hồi
Mục đích:
    Cung cấp API cho các tab Dashboard Tổng quan, Xử lý Phản hồi (Feedback Workflow),
    Nhật ký & Chi tiết truy xuất sâu và Giám sát sức khỏe hệ thống.
"""
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from backend.core.config_manager import config_manager
from backend.core.model_catalog import (
    DEFAULT_OLLAMA_MODEL,
    build_allowed_models_payload,
    get_model_spec,
    is_model_installed,
)
from backend.core.security_auth import require_admin
from backend.database.migrations import get_pending_model_migration_notice
from backend.database.repositories import admin_repository, feedback_repository, knowledge_repository
from backend.schemas.admin_schemas import FeedbackReviewRequest
from backend.services.rag_engine_adapter import engine_adapter

router = APIRouter(prefix="/api/v1/admin", tags=["admin-analytics"])


@router.get("/dashboard")
def get_dashboard(
    days: int = Query(default=30, ge=0, le=365),
    _: Dict[str, Any] = Depends(require_admin),
):
    """Lấy toàn bộ chỉ số KPI, biểu đồ chủ đề/ngành/cơ sở, xu hướng ngày và Top trích dẫn."""
    return admin_repository.get_dashboard_analytics(days=days)


@router.get("/system-status")
def get_system_status(
    with_hash: bool = Query(default=False),
    _: Dict[str, Any] = Depends(require_admin),
):
    """Kiểm tra trạng thái kết nối Ollama, danh mục 2 model, các tệp dữ liệu RAG và tải GPU."""
    cfg = admin_repository.get_all_configs()
    mock_mode = bool(cfg.get("mock_mode", False))
    active_model = str(cfg.get("model") or DEFAULT_OLLAMA_MODEL).strip()
    ollama = (
        {"available": None, "models": [], "mock": True}
        if mock_mode
        else engine_adapter.check_ollama(str(cfg.get("ollama_url", "http://127.0.0.1:11434")))
    )
    data = engine_adapter.inspect_data_files(compute_hash=with_hash)
    model_installed = (
        None
        if mock_mode
        else (bool(ollama.get("available")) and is_model_installed(active_model, ollama.get("models", [])))
    )
    spec = get_model_spec(active_model)
    pull_command = spec["pull_command"] if spec else f"ollama pull {active_model}"
    allowed_models = build_allowed_models_payload(
        installed_models=ollama.get("models"),
        active_model=active_model,
        ollama_available=ollama.get("available"),
        mock_mode=mock_mode,
    )
    return {
        "ollama": ollama,
        "data": data,
        "default_model": DEFAULT_OLLAMA_MODEL,
        "allowed_models": allowed_models,
        "pending_model_migration": get_pending_model_migration_notice(cfg, ollama),
        "runtime": {
            "active_requests": engine_adapter.active_requests,
            "queued_requests": engine_adapter.queued_requests,
            "max_concurrency": int(cfg.get("max_concurrency", 1)),
            "capacity": engine_adapter.scheduler.capacity,
            "config_revision": config_manager.revision,
            "active_version_tag": knowledge_repository.get_active_version_tag(),
            "corpus_generation": data.get("corpus_generation", ""),
            "mock_mode": mock_mode,
            "model": active_model,
            "model_installed": model_installed,
            "model_pull_command": "" if model_installed else pull_command,
            "retrieval_mode": cfg.get("retrieval_mode", "hybrid"),
        },
    }


@router.get("/logs")
def get_logs(
    status: str = Query(default="all"),
    campus: str = Query(default="all"),
    topic: str = Query(default="all"),
    q: str = Query(default=""),
    limit: int = Query(default=60, ge=1, le=200),
    _: Dict[str, Any] = Depends(require_admin),
):
    """Truy vấn danh sách nhật ký hội thoại và trace Hybrid Retrieval v1.0."""
    return {
        "logs": admin_repository.list_retrieval_logs(
            status_filter=status,
            campus_filter=campus,
            topic_filter=topic,
            search_q=q,
            limit=limit,
        )
    }


@router.get("/feedbacks")
def get_feedbacks(
    rating: str = Query(default="all"),
    review_status: str = Query(default="all"),
    limit: int = Query(default=80, ge=1, le=200),
    _: Dict[str, Any] = Depends(require_admin),
):
    """Lấy danh sách phản hồi Like/Dislike kèm trạng thái xử lý của Admin."""
    return {
        "feedbacks": feedback_repository.list_feedbacks_for_admin(
            rating_filter=rating,
            review_status=review_status,
            limit=limit,
        )
    }


@router.patch("/feedbacks/{feedback_id}")
def review_feedback(
    feedback_id: int,
    payload: FeedbackReviewRequest,
    request: Request,
    admin_user: Dict[str, Any] = Depends(require_admin),
):
    """Cập nhật trạng thái xử lý phản hồi ('open' -> 'reviewed' -> 'resolved') và ghi Audit Log."""
    updated = feedback_repository.update_feedback_review_status(
        feedback_id,
        payload.review_status,
        admin_user["id"],
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Không tìm thấy bản ghi phản hồi.")
    admin_repository.log_admin_action(
        admin_user["id"],
        "review_feedback",
        "turn_feedbacks",
        str(feedback_id),
        {"review_status": payload.review_status},
        request.client.host if request.client else "",
    )
    return {"feedback": updated}
