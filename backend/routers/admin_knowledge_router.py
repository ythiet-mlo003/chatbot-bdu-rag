"""
Tệp: backend/routers/admin_knowledge_router.py
Phân hệ: Quản trị Admin — Kho tri thức, Phiên bản dữ liệu & Upload PDF/DOCX (Biện pháp 6.3)
Mục đích:
    Quản lý phiên bản corpus, tải lên PDF/DOCX/TXT/MD, reindex idempotent và xóa tài liệu
    thông qua hàng đợi bảo trì `scheduler.run_maintenance` để không chặn event loop
    và không xung đột GPU với lượt hỏi đang chạy.
"""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from backend.core.config_manager import config_manager
from backend.core.security_auth import require_admin
from backend.database.repositories import admin_repository, knowledge_repository
from backend.schemas.admin_schemas import DataVersionCreateRequest
from backend.services.corpus_snapshot_service import corpus_snapshot_service
from backend.services.document_ingestion_service import (
    delete_document_and_republish,
    ingest_uploaded_document,
    reindex_document,
)
from backend.services.rag_engine_adapter import engine_adapter

router = APIRouter(prefix="/api/v1/admin/data", tags=["admin-knowledge"])


@router.get("/versions")
def list_versions(_: Dict[str, Any] = Depends(require_admin)):
    """Liệt kê tất cả phiên bản dữ liệu RAG trong hệ thống."""
    return {
        "versions": knowledge_repository.list_versions(),
        "corpus_generation": corpus_snapshot_service.get_active_generation_id(),
    }


@router.post("/versions")
def create_version(
    payload: DataVersionCreateRequest,
    request: Request,
    admin_user: Dict[str, Any] = Depends(require_admin),
):
    """Tạo mới một phiên bản bộ dữ liệu RAG."""
    try:
        ver = knowledge_repository.create_version(payload.version_tag, payload.description)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    admin_repository.log_admin_action(
        admin_user["id"],
        "create_data_version",
        "corpus_versions",
        ver["version_tag"],
        {"description": ver["description"]},
        request.client.host if request.client else "",
    )
    return {"version": ver}


@router.post("/versions/{version_tag}/activate")
async def activate_version(
    version_tag: str,
    request: Request,
    admin_user: Dict[str, Any] = Depends(require_admin),
):
    """Kích hoạt một phiên bản dữ liệu: dựng lại snapshot + nạp lại Retriever, lỗi thì rollback."""
    def _do_activate():
        prev_tag = knowledge_repository.get_active_version_tag()
        ver = knowledge_repository.activate_version(version_tag)
        try:
            manifest = corpus_snapshot_service.publish_active_snapshot(
                version_tag,
                rollback_on_failure=True,
            )
            config_manager.bump_revision(bump_reload_nonce=True)
            return ver, manifest
        except Exception:
            if prev_tag and prev_tag != version_tag:
                try:
                    knowledge_repository.activate_version(prev_tag)
                except Exception:
                    pass
            raise

    try:
        ver, manifest = await run_in_threadpool(lambda: engine_adapter.scheduler.run_maintenance(_do_activate))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Không thể kích hoạt phiên bản '{version_tag}': {exc}")

    admin_repository.log_admin_action(
        admin_user["id"],
        "activate_data_version",
        "corpus_versions",
        version_tag,
        {"generation_id": manifest.get("generation_id"), "overlay_chunks_count": manifest.get("overlay_chunks_count", 0)},
        request.client.host if request.client else "",
    )
    return {"version": ver, "snapshot": manifest, "corpus_generation": manifest.get("generation_id", "")}


@router.get("/documents")
def list_documents(
    version: str = Query(default="all"),
    campus: str = Query(default="all"),
    doc_type: str = Query(default="all"),
    q: str = Query(default=""),
    _: Dict[str, Any] = Depends(require_admin),
):
    """Liệt kê và lọc tài liệu đã tải lên theo phiên bản, cơ sở, loại văn bản và từ khóa."""
    return {
        "documents": knowledge_repository.list_documents(
            version_tag=version,
            campus_scope=campus,
            doc_type=doc_type,
            search_q=q,
        )
    }


@router.get("/documents/{doc_id}/chunks")
def get_document_chunks(doc_id: int, _: Dict[str, Any] = Depends(require_admin)):
    """Lấy danh sách các đoạn chunk của một tài liệu."""
    return {"chunks": knowledge_repository.get_document_chunks(doc_id)}


@router.post("/upload")
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    title: str = Form(""),
    version_tag: str = Form("v7.5.0"),
    campus_scope: str = Form("co_so_chinh"),
    doc_type: str = Form("notice"),
    academic_year: str = Form(""),
    published_date: str = Form(""),
    source_url: str = Form(""),
    admin_user: Dict[str, Any] = Depends(require_admin),
):
    """
    Tải lên tài liệu PDF / DOCX / TXT / MD mới (không chặn event loop):
    trích xuất văn bản + bảng biểu, quét dữ liệu cá nhân, lưu SQLite và đồng bộ snapshot an toàn.
    """
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Tệp tải lên bị rỗng.")
    if len(raw_bytes) > 25 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Tệp vượt quá giới hạn 25 MB.")

    safe_campus = campus_scope if campus_scope in {"co_so_chinh", "ca_mau", "ca_hai"} else "co_so_chinh"
    safe_doc_type = (
        doc_type
        if doc_type in {"notice", "decision", "regulation", "form", "schedule_or_notice", "handbook"}
        else "notice"
    )

    def _do_upload():
        return ingest_uploaded_document(
            filename=file.filename or "document.txt",
            raw_bytes=raw_bytes,
            title=title,
            version_tag=version_tag,
            campus_scope=safe_campus,
            doc_type=safe_doc_type,
            academic_year=academic_year,
            published_date=published_date,
            source_url=source_url,
            uploaded_by=admin_user["id"],
        )

    try:
        res = await run_in_threadpool(lambda: engine_adapter.scheduler.run_maintenance(_do_upload))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    doc = res["document"]
    sync_detail = res["sync_detail"]
    admin_repository.log_admin_action(
        admin_user["id"],
        "upload_doc",
        "documents",
        str(doc["id"]),
        {
            "title": doc["title"],
            "version_tag": version_tag,
            "chunk_count": doc["chunk_count"],
            "vector_status": doc["vector_status"],
            "sync_reason": sync_detail.get("reason", ""),
            "generation_id": sync_detail.get("generation_id", ""),
        },
        request.client.host if request.client else "",
    )
    return {"document": doc, "sync_detail": sync_detail}


@router.post("/documents/{doc_id}/reindex")
async def reindex_single_document(
    doc_id: int,
    request: Request,
    admin_user: Dict[str, Any] = Depends(require_admin),
):
    """Đồng bộ lại (idempotent) vector & snapshot cho một tài liệu chưa synced."""
    def _do_reindex():
        return reindex_document(doc_id)

    try:
        res = await run_in_threadpool(lambda: engine_adapter.scheduler.run_maintenance(_do_reindex))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    admin_repository.log_admin_action(
        admin_user["id"],
        "reindex_doc",
        "documents",
        str(doc_id),
        res["sync_detail"],
        request.client.host if request.client else "",
    )
    return res


@router.post("/reindex")
async def reindex_active_corpus(
    request: Request,
    admin_user: Dict[str, Any] = Depends(require_admin),
):
    """Đồng bộ lại toàn bộ tài liệu đang ở phiên bản active và publish snapshot mới."""
    def _do_reindex_all():
        active_ver = knowledge_repository.get_active_version_tag()
        docs = knowledge_repository.list_documents_for_version(active_ver)
        results = []
        for d in docs:
            if d["vector_status"] != "synced" or not corpus_snapshot_service.doc_vector_path(int(d["id"])).is_file():
                results.append(reindex_document(int(d["id"])))
        manifest = corpus_snapshot_service.publish_active_snapshot(active_ver, rollback_on_failure=True)
        config_manager.bump_revision(bump_reload_nonce=True)
        return {"reindexed_docs": len(results), "snapshot": manifest}

    res = await run_in_threadpool(lambda: engine_adapter.scheduler.run_maintenance(_do_reindex_all))
    admin_repository.log_admin_action(
        admin_user["id"],
        "reindex_corpus",
        "corpus_versions",
        res["snapshot"].get("version_tag", ""),
        {"reindexed_docs": res["reindexed_docs"], "generation_id": res["snapshot"].get("generation_id", "")},
        request.client.host if request.client else "",
    )
    return {"ok": True, **res}


@router.delete("/documents/{doc_id}")
async def delete_document(
    doc_id: int,
    request: Request,
    admin_user: Dict[str, Any] = Depends(require_admin),
):
    """Xóa tài liệu khỏi CSDL, xóa tệp vật lý + vector staging và dựng lại snapshot active."""
    def _do_delete():
        return delete_document_and_republish(doc_id)

    try:
        res = await run_in_threadpool(lambda: engine_adapter.scheduler.run_maintenance(_do_delete))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    deleted = res["deleted"]
    admin_repository.log_admin_action(
        admin_user["id"],
        "delete_doc",
        "documents",
        str(doc_id),
        {"title": deleted.get("title"), "generation_id": res.get("generation_id", "")},
        request.client.host if request.client else "",
    )
    return {"ok": True, "generation_id": res.get("generation_id", "")}
