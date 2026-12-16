"""
Tệp: backend/main.py
Phân hệ: Điểm khởi chạy máy chủ FastAPI
Mục đích:
    Khởi tạo ứng dụng FastAPI, chạy migration CSDL SQLite 16 bảng lúc khởi động,
    nạp cấu hình nóng vào lõi Retrieval 7.5.2.1, gắn toàn bộ API routers (/api/v1/*)
    và phục vụ giao diện Frontend đã build (frontend/dist) trên cùng một cổng.
"""
import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

# Đảm bảo thư mục gốc dự án nằm trong sys.path dù chạy từ thư mục gốc hay từ backend/
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.core.app_settings import get_settings  # noqa: E402
from backend.core.model_catalog import DEFAULT_OLLAMA_MODEL, is_model_installed  # noqa: E402
from backend.core.runtime_config_loader import apply_runtime_config  # noqa: E402
from backend.database.migrations import run_migrations  # noqa: E402
from backend.routers import (  # noqa: E402
    admin_analytics_router,
    admin_config_router,
    admin_knowledge_router,
    admin_users_router,
    auth_router,
    chat_router,
    feedback_router,
    system_router,
)
from backend.services.corpus_snapshot_service import corpus_snapshot_service  # noqa: E402
from backend.services.rag_engine_adapter import engine_adapter  # noqa: E402
from rag_engine import ENGINE_VERSION  # noqa: E402

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s %(message)s")
logger = logging.getLogger("bdu_main")


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Khởi tạo CSDL SQLite, đối soát snapshot corpus và nạp cấu hình Retrieval 7.5.2.1."""
    get_settings.cache_clear()
    run_migrations()
    corpus_snapshot_service.reconcile_on_startup()
    cfg = apply_runtime_config()
    engine_adapter.update_concurrency(int(cfg.get("max_concurrency", 1)))
    mock_mode = bool(cfg.get("mock_mode", False))
    active_model = str(cfg.get("model") or DEFAULT_OLLAMA_MODEL)
    logger.info(
        "Đã khởi tạo ChatBDU API (Retrieval %s | Model = %s | Mock Mode = %s)",
        ENGINE_VERSION,
        active_model,
        mock_mode,
    )
    if not mock_mode:
        ollama_info = engine_adapter.check_ollama(str(cfg.get("ollama_url", "http://127.0.0.1:11434")))
        if not ollama_info.get("available"):
            logger.warning(
                "Ollama chưa sẵn sàng tại %s. Model hiện hành '%s' sẽ chưa thể trả lời thật cho tới khi dịch vụ Ollama chạy.",
                cfg.get("ollama_url", "http://127.0.0.1:11434"),
                active_model,
            )
        elif not is_model_installed(active_model, ollama_info.get("models", [])):
            logger.warning(
                "Model '%s' chưa được cài trên Ollama. Hãy chạy trên VM: ollama pull %s",
                active_model,
                active_model,
            )
    try:
        yield
    finally:
        engine_adapter.shutdown(timeout=10.0)


def create_app() -> FastAPI:
    """Hàm nhà máy (Factory) dựng đối tượng FastAPI hoàn chỉnh."""
    settings = get_settings()
    app = FastAPI(
        title="ChatBDU — Trợ lý sinh viên Trường Đại học Bình Dương API v1",
        description="Hệ thống hỏi đáp RAG Retrieval 7.5.2.1 tích hợp Quản trị CSDL SQLite.",
        version=ENGINE_VERSION,
        lifespan=lifespan,
    )

    def _account_path(path: str) -> bool:
        return path.startswith("/api/v1/auth/") or path == "/api/v1/admin/users" or path.startswith("/api/v1/admin/users/")

    @app.exception_handler(RequestValidationError)
    async def account_validation_error(request: Request, exc: RequestValidationError):
        if not _account_path(request.url.path):
            return await request_validation_exception_handler(request, exc)
        # Do not echo raw submitted values or custom validator context.
        return JSONResponse(status_code=422, content={"detail": [
            {"loc": list(e.get("loc", ())), "type": e.get("type", "invalid"),
             "msg": "Dữ liệu không hợp lệ hoặc không đúng độ dài yêu cầu."}
            for e in exc.errors()
        ]}, headers={"Cache-Control": "no-store"})

    class AccountNoCacheMiddleware:
        # Raw ASGI: do not wrap or buffer the chatbot SSE stream.
        def __init__(self, app):
            self.app = app

        async def __call__(self, scope, receive, send):
            if scope["type"] != "http" or not _account_path(scope.get("path", "")):
                return await self.app(scope, receive, send)

            async def send_no_cache(message):
                if message["type"] == "http.response.start":
                    headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"]
                    message = {**message, "headers": headers + [(b"cache-control", b"no-store")]}
                await send(message)

            await self.app(scope, receive, send_no_cache)

    app.add_middleware(AccountNoCacheMiddleware)

    allow_credentials = "*" not in settings.cors_origins
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=allow_credentials,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Gắn các nhóm API router theo phân hệ
    app.include_router(system_router.router)
    app.include_router(auth_router.router)
    app.include_router(chat_router.router)
    app.include_router(feedback_router.router)
    app.include_router(admin_analytics_router.router)
    app.include_router(admin_config_router.router)
    app.include_router(admin_knowledge_router.router)
    app.include_router(admin_users_router.router)

    # Phục vụ giao diện Web React đã build (frontend/dist)
    dist_dir = settings.frontend_dist_dir
    if dist_dir.is_dir():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        def serve_frontend_spa(full_path: str):
            if full_path.startswith("api/") or full_path == "api":
                raise HTTPException(status_code=404, detail="API endpoint không tồn tại.")
            candidate = (dist_dir / full_path).resolve()
            if full_path and candidate.is_file() and candidate.is_relative_to(dist_dir.resolve()):
                return FileResponse(str(candidate))
            return FileResponse(str(dist_dir / "index.html"))
    else:
        @app.get("/")
        def frontend_not_built():
            return HTMLResponse(
                "<h2>Backend ChatBDU (Retrieval 7.5.2.1) đang chạy!</h2>"
                "<p>Chưa tìm thấy bản build Frontend tại <code>frontend/dist</code>. "
                "Hãy chạy <code>npm run build</code> trong thư mục <code>frontend/</code> rồi tải lại trang.</p>"
            )

    return app


app = create_app()
