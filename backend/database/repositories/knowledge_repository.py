"""
Tệp: backend/database/repositories/knowledge_repository.py
Phân hệ: Quản trị Kho tri thức & Phiên bản dữ liệu RAG
Mục đích:
    Quản lý 3 bảng `corpus_versions`, `documents` và `document_chunks`:
    tạo/kích hoạt phiên bản dữ liệu, lưu tài liệu PDF/DOCX/TXT/MD tải lên kèm `doc_sha256`,
    trạng thái đồng bộ (`pending` | `chunked_only` | `synced` | `failed`), và nạp lại cho snapshot.
"""
import json
from typing import Any, Dict, List, Optional

from backend.database.sqlite_connection import db_session, utc_now
from rag_engine import ENGINE_VERSION


def list_versions() -> List[Dict[str, Any]]:
    """Liệt kê tất cả phiên bản dữ liệu RAG (đưa phiên bản đang hoạt động lên đầu)."""
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM corpus_versions ORDER BY is_active DESC, id DESC").fetchall()
        out = []
        for r in rows:
            item = dict(r)
            item["is_active"] = bool(r["is_active"])
            item["doc_count"] = item.get("total_documents", 0)
            out.append(item)
        return out


def get_active_version_tag() -> str:
    """Trả về mã phiên bản dữ liệu đang hoạt động (mặc định 'v7.5.0')."""
    with db_session() as conn:
        row = conn.execute("SELECT version_tag FROM corpus_versions WHERE is_active = 1 LIMIT 1").fetchone()
        return row["version_tag"] if row else "v7.5.0"


def get_version_info(version_tag: str) -> Optional[Dict[str, Any]]:
    """Lấy thông tin chi tiết một phiên bản dữ liệu."""
    with db_session() as conn:
        row = conn.execute("SELECT * FROM corpus_versions WHERE version_tag = ?", (version_tag,)).fetchone()
        if not row:
            return None
        item = dict(row)
        item["is_active"] = bool(row["is_active"])
        return item


def update_version_generation(version_tag: str, generation_id: str) -> None:
    """Cập nhật mã `active_generation_id` cho phiên bản dữ liệu tương ứng."""
    with db_session(write=True) as conn:
        conn.execute(
            "UPDATE corpus_versions SET active_generation_id = ? WHERE version_tag = ?",
            (generation_id, version_tag),
        )


def create_version(version_tag: str, description: str = "") -> Dict[str, Any]:
    """Tạo một phiên bản kho tri thức mới."""
    tag = version_tag.strip()
    if not tag or len(tag) > 40:
        raise ValueError("Mã phiên bản dữ liệu không hợp lệ (1–40 ký tự).")
    with db_session(write=True) as conn:
        if conn.execute("SELECT 1 FROM corpus_versions WHERE version_tag = ? COLLATE NOCASE", (tag,)).fetchone():
            raise ValueError(f"Phiên bản '{tag}' đã tồn tại.")
        conn.execute(
            """
            INSERT INTO corpus_versions (version_tag, engine_version, description, is_active, created_at)
            VALUES (?, ?, ?, 0, ?)
            """,
            (tag, ENGINE_VERSION, description.strip()[:300], utc_now()),
        )
        row = conn.execute("SELECT * FROM corpus_versions WHERE version_tag = ?", (tag,)).fetchone()
        item = dict(row)
        item["is_active"] = bool(row["is_active"])
        return item


def activate_version(version_tag: str) -> Dict[str, Any]:
    """Kích hoạt một phiên bản dữ liệu làm bản đang phục vụ chính thức."""
    with db_session(write=True) as conn:
        row = conn.execute("SELECT * FROM corpus_versions WHERE version_tag = ?", (version_tag,)).fetchone()
        if not row:
            raise ValueError("Không tìm thấy phiên bản dữ liệu.")
        conn.execute("UPDATE corpus_versions SET is_active = 0")
        conn.execute("UPDATE corpus_versions SET is_active = 1 WHERE version_tag = ?", (version_tag,))
        updated = conn.execute("SELECT * FROM corpus_versions WHERE version_tag = ?", (version_tag,)).fetchone()
        item = dict(updated)
        item["is_active"] = True
        return item


def record_uploaded_document(
    version_tag: str,
    uploaded_by: Optional[int],
    filename: str,
    file_path: str,
    file_type: str,
    title: str,
    campus_scope: str,
    doc_type: str,
    academic_year: str,
    published_date: Optional[str],
    source_url: str,
    size_bytes: int,
    vector_status: str,
    chunks: List[Dict[str, Any]],
    doc_sha256: str = "",
    error_detail: str = "",
) -> Dict[str, Any]:
    """
    Ghi nhận tài liệu mới tải lên và toàn bộ các đoạn chunk cắt ra vào bảng `documents` và `document_chunks`.
    Nếu `source_url` bỏ trống, tự động gán URL nội bộ `/api/v1/documents/{doc_id}` sau khi cấp ID.
    """
    now = utc_now()
    with db_session(write=True) as conn:
        ver = conn.execute("SELECT id FROM corpus_versions WHERE version_tag = ?", (version_tag,)).fetchone()
        if not ver:
            cur_v = conn.execute(
                """
                INSERT INTO corpus_versions (version_tag, engine_version, description, is_active, created_at)
                VALUES (?, ?, 'Tạo tự động khi tải lên tài liệu', 0, ?)
                """,
                (version_tag, ENGINE_VERSION, now),
            )
            version_id = cur_v.lastrowid
        else:
            version_id = ver["id"]

        cur_doc = conn.execute(
            """
            INSERT INTO documents (
                version_id, uploaded_by, origin_type, filename, file_path, file_type,
                title, campus_scope, doc_type, academic_year, published_date,
                source_url, size_bytes, chunk_count, vector_status, doc_sha256, error_detail, created_at
            ) VALUES (?, ?, 'admin_upload', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                version_id, uploaded_by, filename, file_path, file_type,
                title, campus_scope, doc_type, academic_year, published_date or None,
                source_url.strip(), size_bytes, len(chunks), vector_status, doc_sha256, error_detail[:500], now,
            ),
        )
        doc_id = cur_doc.lastrowid

        final_source_url = source_url.strip() or f"/api/v1/documents/{doc_id}"
        if not source_url.strip():
            conn.execute("UPDATE documents SET source_url = ? WHERE id = ?", (final_source_url, doc_id))

        for chunk in chunks:
            meta = dict(chunk)
            meta["source_url"] = final_source_url
            meta.pop("text", None)
            conn.execute(
                """
                INSERT INTO document_chunks (chunk_id, document_id, chunk_idx, quality, content, char_count, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    chunk["chunk_id"],
                    doc_id,
                    int(chunk["chunk_idx"]),
                    str(chunk.get("quality") or "admin-upload"),
                    chunk["text"],
                    len(chunk["text"]),
                    json.dumps(meta, ensure_ascii=False),
                ),
            )

        conn.execute(
            """
            UPDATE corpus_versions
            SET total_documents = total_documents + 1,
                total_chunks = total_chunks + ?
            WHERE id = ?
            """,
            (len(chunks), version_id),
        )

        row = conn.execute(
            """
            SELECT d.*, cv.version_tag
            FROM documents d
            JOIN corpus_versions cv ON cv.id = d.version_id
            WHERE d.id = ?
            """,
            (doc_id,),
        ).fetchone()
        return dict(row)


def update_document_sync_state(
    doc_id: int,
    vector_status: str,
    error_detail: str = "",
) -> Optional[Dict[str, Any]]:
    """Cập nhật trạng thái đồng bộ vector và lý do chi tiết của tài liệu."""
    with db_session(write=True) as conn:
        conn.execute(
            "UPDATE documents SET vector_status = ?, error_detail = ? WHERE id = ?",
            (vector_status, (error_detail or "")[:500], doc_id),
        )
        row = conn.execute(
            """
            SELECT d.*, cv.version_tag
            FROM documents d
            JOIN corpus_versions cv ON cv.id = d.version_id
            WHERE d.id = ?
            """,
            (doc_id,),
        ).fetchone()
        return dict(row) if row else None


def get_document(doc_id: int) -> Optional[Dict[str, Any]]:
    """Lấy thông tin một tài liệu kèm `version_tag` và trạng thái version active."""
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT d.*, cv.version_tag, cv.is_active AS version_is_active
            FROM documents d
            JOIN corpus_versions cv ON cv.id = d.version_id
            WHERE d.id = ?
            """,
            (doc_id,),
        ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["version_is_active"] = bool(d["version_is_active"])
        return d


def list_documents_for_version(
    version_tag: str,
    *,
    statuses: Optional[tuple[str, ...]] = None,
) -> List[Dict[str, Any]]:
    """Liệt kê tất cả tài liệu thuộc một phiên bản (phục vụ build snapshot hoặc reindex)."""
    with db_session() as conn:
        clauses = ["cv.version_tag = ?"]
        params: List[Any] = [version_tag]
        if statuses:
            placeholders = ",".join("?" for _ in statuses)
            clauses.append(f"d.vector_status IN ({placeholders})")
            params.extend(statuses)
        rows = conn.execute(
            f"""
            SELECT d.*, cv.version_tag
            FROM documents d
            JOIN corpus_versions cv ON cv.id = d.version_id
            WHERE {' AND '.join(clauses)}
            ORDER BY d.id ASC
            """,
            params,
        ).fetchall()
        return [dict(r) for r in rows]


def build_chunk_dicts_for_document(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Dựng danh sách chunk JSONL chuẩn từ bảng `documents` + `document_chunks` (idempotent)."""
    db_chunks = get_document_chunks(int(doc["id"]))
    out: List[Dict[str, Any]] = []
    for ck in db_chunks:
        meta = {}
        try:
            meta = json.loads(ck.get("metadata_json") or "{}")
        except Exception:
            meta = {}
        campus_scope = meta.get("campus_scope") or doc.get("campus_scope") or "co_so_chinh"
        is_camau = campus_scope == "ca_mau"
        site_val = meta.get("site") or ("camau" if is_camau else ("ca_hai" if campus_scope == "ca_hai" else "bdu"))
        row = {
            "chunk_id": ck["chunk_id"],
            "file": meta.get("file") or f"{'camau' if is_camau else 'bdu'}/admin-upload/{doc['filename']}",
            "chunk_idx": int(ck["chunk_idx"]),
            "title": meta.get("title") or doc["title"],
            "site": site_val,
            "campus_scope": campus_scope,
            "section": meta.get("section") or "admin-upload",
            "year": meta.get("year") if meta.get("year") is not None else (doc.get("academic_year") or ""),
            "date": meta.get("date") if "date" in meta else doc.get("published_date"),
            "published_date": doc.get("published_date"),
            "doc_type": meta.get("doc_type") or doc.get("doc_type") or "notice",
            "source_url": doc.get("source_url") or meta.get("source_url") or f"/api/v1/documents/{doc['id']}",
            "quality": ck.get("quality") or "admin-upload",
            "method": meta.get("method") or "admin-upload",
            "version": doc.get("version_tag") or meta.get("version") or "v7.5.0",
            "chars": len(ck["content"]),
            "text": ck["content"],
        }
        out.append(row)
    return out


def list_documents(
    version_tag: str = "all",
    campus_scope: str = "all",
    doc_type: str = "all",
    search_q: str = "",
) -> List[Dict[str, Any]]:
    """Liệt kê và lọc danh sách tài liệu trong kho tri thức."""
    with db_session() as conn:
        clauses = []
        params: List[Any] = []
        if version_tag and version_tag != "all":
            clauses.append("cv.version_tag = ?")
            params.append(version_tag)
        if campus_scope and campus_scope != "all":
            clauses.append("d.campus_scope = ?")
            params.append(campus_scope)
        if doc_type and doc_type != "all":
            clauses.append("d.doc_type = ?")
            params.append(doc_type)
        if search_q.strip():
            like = f"%{search_q.strip()}%"
            clauses.append("(d.title LIKE ? OR d.filename LIKE ?)")
            params.extend([like, like])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f"""
            SELECT d.*, cv.version_tag, COALESCE(u.display_name, 'Hệ thống') AS uploader_name
            FROM documents d
            JOIN corpus_versions cv ON cv.id = d.version_id
            LEFT JOIN users u ON u.id = d.uploaded_by
            {where_sql}
            ORDER BY d.id DESC
            LIMIT 120
            """,
            params,
        ).fetchall()
        return [dict(r) for r in rows]


def get_document_chunks(doc_id: int) -> List[Dict[str, Any]]:
    """Lấy toàn bộ các đoạn chunk của một tài liệu để Admin kiểm tra chất lượng cắt đoạn."""
    with db_session() as conn:
        rows = conn.execute(
            "SELECT *, chunk_idx AS chunk_index, char_count AS token_estimate FROM document_chunks WHERE document_id = ? ORDER BY chunk_idx ASC",
            (doc_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def delete_document(doc_id: int) -> Optional[Dict[str, Any]]:
    """Xóa tài liệu khỏi CSDL (CASCADE xóa các chunk liên quan) và cập nhật lại bộ đếm phiên bản."""
    with db_session(write=True) as conn:
        row = conn.execute(
            """
            SELECT d.*, cv.version_tag, cv.is_active AS version_is_active
            FROM documents d
            JOIN corpus_versions cv ON cv.id = d.version_id
            WHERE d.id = ?
            """,
            (doc_id,),
        ).fetchone()
        if not row:
            return None
        conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
        conn.execute(
            """
            UPDATE corpus_versions
            SET total_documents = MAX(0, total_documents - 1),
                total_chunks = MAX(0, total_chunks - ?)
            WHERE id = ?
            """,
            (row["chunk_count"], row["version_id"]),
        )
        d = dict(row)
        d["version_is_active"] = bool(d["version_is_active"])
        return d
