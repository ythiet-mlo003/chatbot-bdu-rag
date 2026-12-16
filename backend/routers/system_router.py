"""
Tệp: backend/routers/system_router.py
Phân hệ: Hệ thống, Kiểm tra sức khỏe & Truy cập tài liệu nội bộ có phân quyền
Mục đích:
    Cung cấp các endpoint `/health/live`, `/health/ready`, `/api/v1/config`
    và `/api/v1/documents/{doc_id}` (chỉ phục vụ tài liệu thuộc phiên bản active hoặc cho Admin,
    tuân thủ quyền đăng nhập / `allow_guest_chat`).
"""
from fastapi import APIRouter, Depends, HTTPException

from backend.core.config_manager import config_manager
from backend.core.model_catalog import (
    DEFAULT_OLLAMA_MODEL,
    get_model_spec,
    is_allowed_model,
    is_model_installed,
)
from backend.core.session_authz import Principal, get_request_principal
from backend.database.repositories import admin_repository, knowledge_repository
from backend.services.corpus_snapshot_service import corpus_snapshot_service
from backend.services.rag_engine_adapter import engine_adapter
from rag_engine import ENGINE_VERSION

router = APIRouter(tags=["system"])


@router.get("/health/live")
def health_live():
    """Kiểm tra tiến trình API FastAPI đang hoạt động."""
    return {
        "status": "alive",
        "engine_version": ENGINE_VERSION,
        "corpus_generation": corpus_snapshot_service.get_active_generation_id(),
        "config_revision": config_manager.revision,
    }


@router.get("/health/ready")
def health_ready():
    """Kiểm tra toàn diện dữ liệu RAG, snapshot corpus, Ollama và model hiện hành đã sẵn sàng hay chưa."""
    cfg = admin_repository.get_all_configs()
    mock_mode = bool(cfg.get("mock_mode", False))
    active_model = str(cfg.get("model") or DEFAULT_OLLAMA_MODEL).strip()
    ollama_info = (
        {"available": True, "models": [active_model]}
        if mock_mode
        else engine_adapter.check_ollama(str(cfg.get("ollama_url", "http://127.0.0.1:11434")))
    )
    model_allowed = is_allowed_model(active_model)
    model_installed = (
        None
        if mock_mode
        else (bool(ollama_info.get("available")) and is_model_installed(active_model, ollama_info.get("models", [])))
    )
    spec = get_model_spec(active_model)
    pull_command = spec["pull_command"] if spec else f"ollama pull {active_model}"

    data_info = engine_adapter.inspect_data_files(compute_hash=False)
    manifest = data_info.get("active_snapshot") or {}
    cfg_mode = str(cfg.get("retrieval_mode", "hybrid"))
    data_ready = bool(
        data_info.get("bm25_ready")
        and (mock_mode or cfg_mode == "bm25" or data_info.get("layout_valid"))
    )
    ready = mock_mode or (
        bool(ollama_info.get("available"))
        and model_allowed
        and model_installed
        and data_ready
    )
    body = {
        "status": "ready" if ready else "not_ready",
        "readiness_mode": "mock" if mock_mode else "real",
        "engine_version": ENGINE_VERSION,
        "mock_mode": mock_mode,
        "model": active_model,
        "default_model": DEFAULT_OLLAMA_MODEL,
        "model_allowed": model_allowed,
        "model_installed": None if mock_mode else model_installed,
        "model_pull_command": "" if (mock_mode or model_installed) else pull_command,
        "ollama": {"available": None, "models": [], "mock": True} if mock_mode else ollama_info,
        "data_layout": data_info.get("data_layout", "missing"),
        "layout_error": data_info.get("layout_error", ""),
        "bm25_ready": bool(data_info.get("bm25_ready")),
        "data_ready": data_ready,
        "active_version_tag": knowledge_repository.get_active_version_tag(),
        "corpus_generation": data_info.get("corpus_generation", ""),
        "overlay_chunks_count": manifest.get("overlay_chunks_count", 0),
        "vector_ready": manifest.get("vector_ready", bool(data_info.get("layout_valid"))),
        "index_status": manifest.get("index_status", "ready" if data_info["chunks_file"]["exists"] else "missing_base_corpus"),
        "config_revision": config_manager.revision,
    }
    if not ready:
        raise HTTPException(status_code=503, detail=body)
    return body


@router.get("/api/v1/config")
def public_config():
    """Trả cấu hình công khai cho giao diện người dùng (tiêu đề, thông báo, banner, gợi ý, quyền khách)."""
    cfg = admin_repository.get_all_configs()
    mock_mode = bool(cfg.get("mock_mode", False))
    active_model = str(cfg.get("model") or DEFAULT_OLLAMA_MODEL).strip()
    ollama_info = (
        {"available": None, "models": []}
        if mock_mode
        else engine_adapter.check_ollama(str(cfg.get("ollama_url", "http://127.0.0.1:11434")))
    )
    model_installed = (
        None
        if mock_mode
        else (bool(ollama_info.get("available")) and is_model_installed(active_model, ollama_info.get("models", [])))
    )
    active_ver = knowledge_repository.get_active_version_tag()
    manifest = corpus_snapshot_service.get_active_manifest()
    raw_avatar = str(cfg.get("bot_avatar_url") or "/bdu-bot-avatar.png")
    bot_avatar = "/bdu-bot-avatar.png" if raw_avatar == "/bdu-bot-avatar.jpg" else raw_avatar
    return {
        "status": "ok",
        "version": active_ver,
        "corpus_generation": corpus_snapshot_service.get_active_generation_id(active_ver),
        "overlay_chunks_count": (manifest or {}).get("overlay_chunks_count", 0),
        "config_revision": config_manager.revision,
        "engine_version": ENGINE_VERSION,
        "mock_mode": mock_mode,
        "model": active_model,
        "default_model": DEFAULT_OLLAMA_MODEL,
        "model_installed": model_installed,
        "retrieval_mode": cfg.get("retrieval_mode", "hybrid"),
        "chatbot_title": cfg.get("chatbot_title", "ChatBDU"),
        "bot_avatar_url": bot_avatar,
        "welcome_notice": cfg.get("welcome_notice", ""),
        "announcement_banner": cfg.get("announcement_banner", ""),
        "announcement_enabled": bool(cfg.get("announcement_enabled", False)),
        "allow_guest_chat": bool(cfg.get("allow_guest_chat", True)),
        "allow_registration": bool(cfg.get("allow_registration", True)),
        "allow_google_login": False,
        "show_starter_prompts": bool(cfg.get("show_starter_prompts", True)),
        "quick_links": cfg.get("quick_links", []),
        "starter_prompts": admin_repository.list_starter_prompts(only_active=True),
        "max_message_chars": int(cfg.get("max_message_chars", 4000)),
        "ollama_connected": ollama_info.get("available"),
        "active_requests": engine_adapter.active_requests,
        "queued_requests": engine_adapter.queued_requests,
        "max_concurrency": int(cfg.get("max_concurrency", 1)),
    }


@router.get("/api/v1/documents/{doc_id}")
def get_internal_document(
    doc_id: int,
    principal: Principal = Depends(get_request_principal),
):
    """
    Cung cấp nội dung trích xuất đã chuẩn hóa của tài liệu nội bộ không có URL công khai
    (chỉ cho xem tài liệu đang active hoặc Admin; tuân thủ quyền đăng nhập / `allow_guest_chat`).
    """
    cfg = admin_repository.get_all_configs()
    if principal.kind != "user" and not bool(cfg.get("allow_guest_chat", True)):
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập để xem tài liệu nội bộ.")
    if principal.kind == "anonymous" and not bool(cfg.get("allow_guest_chat", True)):
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập để xem tài liệu.")

    doc = knowledge_repository.get_document(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Không tìm thấy tài liệu.")
    if not principal.is_admin and (not doc.get("version_is_active") or doc.get("vector_status") != "synced"):
        raise HTTPException(status_code=403, detail="Tài liệu chưa được phát hành ở phiên bản hiện hành.")

    chunks = knowledge_repository.get_document_chunks(doc_id)
    return {
        "document": {
            "id": doc["id"],
            "title": doc["title"],
            "filename": doc["filename"],
            "doc_type": doc["doc_type"],
            "campus_scope": doc["campus_scope"],
            "academic_year": doc["academic_year"],
            "published_date": doc["published_date"],
            "version_tag": doc["version_tag"],
            "vector_status": doc["vector_status"],
        },
        "chunks": [
            {
                "chunk_id": ck["chunk_id"],
                "chunk_idx": ck["chunk_idx"],
                "content": ck["content"],
            }
            for ck in chunks
        ],
    }
