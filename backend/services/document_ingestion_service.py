"""
Tệp: backend/services/document_ingestion_service.py
Phân hệ: Dịch vụ Kho tri thức RAG (Biện pháp 6.3)
Mục đích:
    Điều phối quy trình nạp, đồng bộ lại (reindex idempotent) và xóa tài liệu:
      1) Trích xuất văn bản + bảng biểu chuẩn v7.3.2/v7.5.0 (`document_chunking`).
      2) Quét dữ liệu cá nhân (MSSV/CCCD) trước khi ghi tệp hoặc CSDL.
      3) Lưu tài liệu + chunk vào SQLite ở trạng thái trung thực (`pending` -> `chunked_only` | `synced` | `failed`).
      4) Nhúng BGE-M3 vào vùng staging `doc_vectors/` và publish snapshot bất biến qua `CorpusSnapshotService`
         (TUYỆT ĐỐI KHÔNG ghi đè 3 tệp corpus gốc v7.5.0).
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from backend.core.app_settings import get_settings
from backend.core.config_manager import config_manager
from backend.database.repositories import knowledge_repository
from backend.services.corpus_snapshot_service import corpus_snapshot_service
from backend.services.document_chunking import (
    blocks_to_plain_text,
    build_chunk_rows,
    extract_blocks_from_file,
    scan_personal_data,
)

logger = logging.getLogger("bdu_ingestion")


def ingest_uploaded_document(
    *,
    filename: str,
    raw_bytes: bytes,
    title: str,
    version_tag: str,
    campus_scope: str,
    doc_type: str,
    academic_year: str,
    published_date: str,
    source_url: str,
    uploaded_by: Optional[int],
    embed_fn: Optional[Callable[[list[str]], Any]] = None,
    verify_fn: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """
    Quy trình nạp một tài liệu mới an toàn, có rollback khi publish lỗi:
      - Bước 1: Validate tệp, trích xuất khối nội dung, quét dữ liệu cá nhân.
      - Bước 2: Lưu tệp gốc + ghi `documents` (trạng thái `pending`) + `document_chunks`.
      - Bước 3: Nhúng BGE-M3 vào staging `doc_{id}.npz`.
      - Bước 4: Nếu thuộc phiên bản active, dựng & publish snapshot bất biến; lỗi thì rollback snapshot cũ
        và cập nhật trạng thái thực tế (`chunked_only` hoặc `failed`) kèm lý do chi tiết.
    """
    settings = get_settings()
    file_type, blocks = extract_blocks_from_file(filename, raw_bytes)
    full_text = blocks_to_plain_text(blocks)
    if len(full_text.strip()) < 20:
        raise ValueError("Nội dung tài liệu quá ngắn hoặc trống.")

    scan = scan_personal_data(full_text)
    scan_mode = os.getenv("BDU_UPLOAD_SCAN_MODE", "block").strip().lower()
    if scan["level"] == "block" and scan_mode == "block":
        raise ValueError(scan["message"])
    if scan["level"] != "ok":
        logger.warning("Quét dữ liệu cá nhân khi tải tài liệu %s: %s", filename, scan["message"])

    doc_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(filename).name)
    unique_id = uuid.uuid4().hex[:8]
    stored_path = settings.uploads_dir / f"{unique_id}_{safe_name}"
    stored_path.write_bytes(raw_bytes)

    chunk_rows = build_chunk_rows(
        blocks,
        unique_id=unique_id,
        safe_name=safe_name,
        title=title,
        version_tag=version_tag,
        campus_scope=campus_scope,
        doc_type=doc_type,
        academic_year=academic_year,
        published_date=published_date,
        source_url=source_url,
    )
    if not chunk_rows:
        stored_path.unlink(missing_ok=True)
        raise ValueError("Tài liệu không cắt được đoạn nội dung nào.")

    clean_title = title.strip() or Path(filename or "Tài liệu BDU").stem
    derived_year = chunk_rows[0]["year"]
    doc = knowledge_repository.record_uploaded_document(
        version_tag=version_tag,
        uploaded_by=uploaded_by,
        filename=filename or "document",
        file_path=str(stored_path),
        file_type=file_type,
        title=clean_title,
        campus_scope=campus_scope,
        doc_type=doc_type,
        academic_year=derived_year,
        published_date=published_date.strip() or None,
        source_url=source_url.strip(),
        size_bytes=len(raw_bytes),
        vector_status="pending",
        chunks=chunk_rows,
        doc_sha256=doc_sha256,
        error_detail="",
    )

    doc_id = int(doc["id"])
    canonical_rows = knowledge_repository.build_chunk_dicts_for_document(doc)
    sync_detail: Dict[str, Any] = {"status": "pending", "reason": "", "generation_id": ""}

    # Thử nhúng vector vào staging
    embedded_ok, embed_reason = corpus_snapshot_service.stage_document_vectors(
        doc_id,
        canonical_rows,
        embed_fn=embed_fn,
    )
    if not embedded_ok:
        doc = knowledge_repository.update_document_sync_state(doc_id, "chunked_only", embed_reason) or doc
        sync_detail = {"status": "chunked_only", "reason": embed_reason, "generation_id": ""}
    else:
        active_tag = knowledge_repository.get_active_version_tag()
        if version_tag == active_tag:
            try:
                manifest = corpus_snapshot_service.publish_active_snapshot(
                    version_tag,
                    include_doc_ids={doc_id},
                    verify_fn=verify_fn,
                    rollback_on_failure=True,
                )
                msg = f"Đã đồng bộ {len(canonical_rows)} chunk vào snapshot {manifest['generation_id']}."
                doc = knowledge_repository.update_document_sync_state(doc_id, "synced", "") or doc
                sync_detail = {
                    "status": "synced",
                    "reason": msg,
                    "generation_id": manifest["generation_id"],
                }
            except Exception as exc:
                err_msg = f"Lỗi publish snapshot (đã hoàn tác về bản trước): {type(exc).__name__}: {exc}"
                logger.exception("Lỗi publish snapshot sau khi upload doc #%s", doc_id)
                doc = knowledge_repository.update_document_sync_state(doc_id, "failed", err_msg) or doc
                sync_detail = {"status": "failed", "reason": err_msg, "generation_id": ""}
        else:
            msg = f"Đã nhúng vector sẵn sàng cho phiên bản chưa kích hoạt '{version_tag}' (chưa đưa vào bản đang chạy '{active_tag}')."
            doc = knowledge_repository.update_document_sync_state(doc_id, "synced", "") or doc
            sync_detail = {"status": "synced", "reason": msg, "generation_id": ""}

    if scan["level"] == "warn":
        sync_detail["scan_warning"] = scan["message"]

    config_manager.bump_revision(bump_reload_nonce=True)
    return {
        "document": doc,
        "sync_detail": sync_detail,
        "chunks": canonical_rows,
    }


def reindex_document(
    doc_id: int,
    *,
    embed_fn: Optional[Callable[[list[str]], Any]] = None,
    verify_fn: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """
    Đồng bộ lại (idempotent) một tài liệu đã lưu trong CSDL mà không nhân bản chunk:
    nhúng lại vector còn thiếu -> cập nhật snapshot nếu thuộc phiên bản đang kích hoạt.
    """
    doc = knowledge_repository.get_document(doc_id)
    if not doc:
        raise ValueError("Không tìm thấy tài liệu.")

    canonical_rows = knowledge_repository.build_chunk_dicts_for_document(doc)
    embedded_ok, embed_reason = corpus_snapshot_service.stage_document_vectors(
        doc_id,
        canonical_rows,
        embed_fn=embed_fn,
    )
    if not embedded_ok:
        updated = knowledge_repository.update_document_sync_state(doc_id, "chunked_only", embed_reason) or doc
        return {
            "document": updated,
            "sync_detail": {"status": "chunked_only", "reason": embed_reason, "generation_id": ""},
        }

    active_tag = knowledge_repository.get_active_version_tag()
    if doc["version_tag"] == active_tag:
        try:
            manifest = corpus_snapshot_service.publish_active_snapshot(
                active_tag,
                include_doc_ids={doc_id},
                verify_fn=verify_fn,
                rollback_on_failure=True,
            )
            updated = knowledge_repository.update_document_sync_state(doc_id, "synced", "") or doc
            config_manager.bump_revision(bump_reload_nonce=True)
            return {
                "document": updated,
                "sync_detail": {
                    "status": "synced",
                    "reason": f"Đã reindex thành công vào snapshot {manifest['generation_id']}.",
                    "generation_id": manifest["generation_id"],
                },
            }
        except Exception as exc:
            err_msg = f"Reindex thất bại (đã giữ nguyên snapshot cũ): {type(exc).__name__}: {exc}"
            updated = knowledge_repository.update_document_sync_state(doc_id, "failed", err_msg) or doc
            return {
                "document": updated,
                "sync_detail": {"status": "failed", "reason": err_msg, "generation_id": ""},
            }

    updated = knowledge_repository.update_document_sync_state(doc_id, "synced", "") or doc
    return {
        "document": updated,
        "sync_detail": {
            "status": "synced",
            "reason": f"Đã tạo vector staging cho phiên bản '{doc['version_tag']}'.",
            "generation_id": "",
        },
    }


def delete_document_and_republish(
    doc_id: int,
    *,
    verify_fn: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """
    Xóa tài liệu khỏi DB (CASCADE xóa `document_chunks`, giữ nguyên lịch sử hội thoại),
    xóa tệp vật lý + staging vector, và dựng snapshot mới nếu tài liệu thuộc phiên bản active.
    """
    deleted = knowledge_repository.delete_document(doc_id)
    if not deleted:
        raise ValueError("Không tìm thấy tài liệu.")

    stored = deleted.get("file_path")
    if stored and Path(stored).is_file():
        Path(stored).unlink(missing_ok=True)
    corpus_snapshot_service.doc_vector_path(doc_id).unlink(missing_ok=True)

    republished_gen = ""
    if deleted.get("version_is_active") and deleted.get("vector_status") == "synced":
        manifest = corpus_snapshot_service.publish_active_snapshot(
            deleted["version_tag"],
            verify_fn=verify_fn,
            rollback_on_failure=True,
        )
        republished_gen = manifest.get("generation_id", "")
        config_manager.bump_revision(bump_reload_nonce=True)

    return {"deleted": deleted, "generation_id": republished_gen}
