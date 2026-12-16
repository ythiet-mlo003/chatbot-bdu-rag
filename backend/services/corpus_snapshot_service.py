"""
Tệp: backend/services/corpus_snapshot_service.py
Phân hệ: Kho tri thức RAG — Snapshot bất biến theo Generation (Biện pháp 6.3)
Mục đích:
    - Tuyệt đối KHÔNG sửa hay ghi đè 3 tệp dữ liệu gốc v7.5.0
      (chunks-v7.5.0-filtered.jsonl, chunks-v7.5.0-link-only.jsonl, vectors_bge_m3_with_linkonly-v7.5.0.npz).
    - Mỗi tài liệu Admin tải lên có vector staging riêng tại `backend/data/doc_vectors/doc_{id}.npz`.
    - Mỗi lần thay đổi dữ liệu ở phiên bản active (upload/delete/activate/reindex), dựng thư mục
      snapshot bất biến `backend/data/snapshots/gen_{ts}_{rand}/` gồm:
        * `overlay_chunks.jsonl` (chỉ tài liệu `synced` của phiên bản active)
        * `overlay_vectors.npz` (nếu có overlay chunk)
        * `manifest.json` (ghi rõ base paths, counts, vector_ready, generation_id)
      và chuyển trỏ nguyên tử `active_manifest.json` kèm kiểm tra toàn vẹn + rollback nếu lỗi.
    - Kiểm kê an toàn tệp `uploaded_chunks.jsonl` cũ mà không xóa mù quáng dữ liệu.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from backend.core.app_settings import get_settings
from backend.database.repositories import admin_repository, knowledge_repository
from rag_engine import ENGINE_VERSION, HybridRetriever, rag_pipeline
from rag_engine.data_paths import ResolvedCorpusPaths, resolve_corpus_paths

logger = logging.getLogger("bdu_corpus_snapshot")

_EMBEDDER_CACHE: Dict[str, Any] = {}
_EMBEDDER_LOCK = threading.Lock()
_SNAPSHOT_LOCK = threading.RLock()


def _resolve_base_corpus() -> ResolvedCorpusPaths:
    """Phân giải bộ 3 tệp dữ liệu nền thông qua nguồn duy nhất `rag_engine.data_paths`."""
    return resolve_corpus_paths(os.getenv("BDU_DATA_ROOT"))


def _base_corpus_paths() -> Tuple[Path, Path, Path]:
    """Trả bộ đường dẫn `(chunks, link_only, vector)` theo kết quả phân giải thống nhất."""
    resolved = _resolve_base_corpus()
    return resolved.chunks_path, resolved.link_only_path, resolved.vector_path


def _get_bge_m3_embedder(device: str):
    """Nạp model BAAI/bge-m3 một lần theo device (`cpu` hoặc `cuda`)."""
    with _EMBEDDER_LOCK:
        if device not in _EMBEDDER_CACHE:
            from sentence_transformers import SentenceTransformer

            logger.info("Đang nạp mô hình BAAI/bge-m3 (device=%s) để nhúng tài liệu mới...", device)
            _EMBEDDER_CACHE[device] = SentenceTransformer("BAAI/bge-m3", device=device)
        return _EMBEDDER_CACHE[device]


def _embed_chunk_rows(
    rows: List[Dict[str, Any]],
    *,
    embed_fn: Optional[Callable[[List[str]], Any]] = None,
) -> Any:
    """Nhúng danh sách chunk theo đúng định dạng `{title}\\n{text}` chuẩn hóa L2."""
    import numpy as np

    texts = [f"{r['title']}\n{r['text']}" for r in rows]
    if embed_fn is not None:
        vecs = embed_fn(texts)
    else:
        device = os.getenv("BDU_QUERY_EMBED_DEVICE", "cpu")
        model = _get_bge_m3_embedder(device)
        vecs = model.encode(texts, normalize_embeddings=True, show_progress_bar=False)

    arr = np.asarray(vecs, dtype=np.float32)
    if arr.ndim != 2 or len(arr) != len(rows) or arr.shape[1] == 0:
        raise ValueError("Model nhúng trả về kích thước vector không khớp số lượng chunk.")
    norms = np.linalg.norm(arr, axis=1)
    if not np.isfinite(norms).all() or (norms == 0).any():
        raise ValueError("Vector nhúng chứa giá trị NaN/Inf hoặc vector 0.")
    arr = arr / norms[:, None]
    return np.ascontiguousarray(arr, dtype=np.float32)


def _write_npz_atomic(target: Path, embeddings, chunk_ids: List[str]) -> None:
    """Ghi tệp .npz qua tệp tạm cùng thư mục rồi `os.replace` nguyên tử."""
    import numpy as np

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.{uuid.uuid4().hex[:8]}.tmp.npz")
    try:
        np.savez_compressed(
            tmp,
            embeddings=np.ascontiguousarray(embeddings, dtype=np.float32),
            chunk_ids=np.array(chunk_ids),
        )
        os.replace(tmp, target)
    except Exception:
        if tmp.is_file():
            tmp.unlink(missing_ok=True)
        raise


def _read_jsonl_rows(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    out: List[Dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            s = line.strip()
            if s:
                out.append(json.loads(s))
    return out


class CorpusSnapshotService:
    """Quản lý snapshot corpus theo generation và đồng bộ vector an toàn."""

    def __init__(self) -> None:
        self._lock = _SNAPSHOT_LOCK
        self._cached_base_sig: Optional[Tuple[int, int, int, int]] = None
        self._cached_base_ids: Set[str] = set()
        self._cached_base_dim: Optional[int] = None

    @property
    def active_manifest_path(self) -> Path:
        return get_settings().snapshots_dir / "active_manifest.json"

    def doc_vector_path(self, doc_id: int) -> Path:
        return get_settings().doc_vectors_dir / f"doc_{doc_id}.npz"

    def _base_ids_and_dim(self) -> Tuple[Set[str], Optional[int], bool]:
        """Đọc danh sách `chunk_id` và chiều vector của corpus gốc v7.5.0 (chỉ đọc)."""
        resolved = _resolve_base_corpus()
        if not resolved.bm25_ready:
            return set(), None, False
        chunks_p, link_p, vec_p = resolved.chunks_path, resolved.link_only_path, resolved.vector_path
        c_st = chunks_p.stat()
        l_st = link_p.stat()
        v_mtime = vec_p.stat().st_mtime_ns if vec_p.is_file() else 0
        v_size = vec_p.stat().st_size if vec_p.is_file() else 0
        sig = (c_st.st_size, c_st.st_mtime_ns, l_st.st_size, l_st.st_mtime_ns + v_mtime + v_size)
        if self._cached_base_sig == sig:
            return set(self._cached_base_ids), self._cached_base_dim, vec_p.is_file()

        ids: Set[str] = set()
        for p in (chunks_p, link_p):
            for r in _read_jsonl_rows(p):
                cid = str(r.get("chunk_id") or "")
                if cid:
                    ids.add(cid)

        dim: Optional[int] = None
        if vec_p.is_file():
            import numpy as np
            with np.load(vec_p) as data:
                emb = data["embeddings"]
                if emb.ndim == 2:
                    dim = int(emb.shape[1])

        self._cached_base_sig = sig
        self._cached_base_ids = ids
        self._cached_base_dim = dim
        return set(ids), dim, vec_p.is_file()

    def get_active_manifest(self) -> Optional[Dict[str, Any]]:
        """Đọc `active_manifest.json` hiện hành nếu tồn tại và hợp lệ."""
        path = self.active_manifest_path
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return None
            return data
        except Exception:
            return None

    def get_active_generation_id(self, active_version_tag: Optional[str] = None) -> str:
        """Lấy `generation_id` đang active (khớp với version active hiện hành)."""
        manifest = self.get_active_manifest()
        ver = active_version_tag or knowledge_repository.get_active_version_tag()
        if manifest and manifest.get("version_tag") == ver and manifest.get("generation_id"):
            return str(manifest["generation_id"])
        info = knowledge_repository.get_version_info(ver)
        if info and info.get("active_generation_id"):
            return str(info["active_generation_id"])
        return f"base_{ver}"

    def build_corpus_spec(self, active_version_tag: Optional[str] = None) -> Dict[str, Any]:
        """Tạo `corpus_spec` để `Retriever7521` nạp đúng corpus nền + overlay snapshot active."""
        chunks_p, link_p, vec_p = _base_corpus_paths()
        ver = active_version_tag or knowledge_repository.get_active_version_tag()
        manifest = self.get_active_manifest()

        overlay_chunks = None
        overlay_vec = None
        gen_id = f"base_{ver}"
        if manifest and manifest.get("version_tag") == ver:
            gen_dir = get_settings().snapshots_dir / str(manifest.get("generation_id") or "")
            oc = gen_dir / "overlay_chunks.jsonl"
            ov = gen_dir / "overlay_vectors.npz"
            if oc.is_file() and manifest.get("overlay_chunks_count", 0) > 0:
                overlay_chunks = str(oc)
                if ov.is_file():
                    overlay_vec = str(ov)
            gen_id = str(manifest.get("generation_id") or gen_id)

        return {
            "version_tag": ver,
            "generation_id": gen_id,
            "chunks_path": str(chunks_p),
            "link_only_path": str(link_p),
            "vector_path": str(vec_p),
            "overlay_chunks_path": overlay_chunks,
            "overlay_vector_path": overlay_vec,
        }

    def stage_document_vectors(
        self,
        doc_id: int,
        chunk_rows: List[Dict[str, Any]],
        *,
        embed_fn: Optional[Callable[[List[str]], Any]] = None,
    ) -> Tuple[bool, str]:
        """
        Nhúng các đoạn chunk của tài liệu `doc_id` và lưu staging nguyên tử tại `doc_vectors/doc_{id}.npz`.
        Không ghi bất kỳ thay đổi nào vào 3 tệp corpus gốc v7.5.0.
        """
        if not chunk_rows:
            return False, "Tài liệu không có đoạn chunk nào để nhúng."
        _, base_dim, _ = self._base_ids_and_dim()
        try:
            vecs = _embed_chunk_rows(chunk_rows, embed_fn=embed_fn)
            if base_dim is not None and vecs.shape[1] != base_dim:
                return False, f"Số chiều vector ({vecs.shape[1]}) không khớp với vector nền ({base_dim})."
            chunk_ids = [str(r["chunk_id"]) for r in chunk_rows]
            _write_npz_atomic(self.doc_vector_path(doc_id), vecs, chunk_ids)
            return True, f"Đã nhúng {len(chunk_ids)} vector BGE-M3 vào vùng staging."
        except Exception as exc:
            msg = f"Chưa thể đồng bộ vector BGE-M3 ({type(exc).__name__}: {exc}) — chunk đã lưu CSDL ở trạng thái chunked_only (chưa vào Hybrid)."
            logger.warning(msg)
            return False, msg

    def _collect_overlay_for_version(
        self,
        version_tag: str,
        *,
        include_doc_ids: Optional[Set[int]] = None,
    ) -> Tuple[List[Dict[str, Any]], Any, List[str], List[int]]:
        """Gom tất cả tài liệu đã sẵn sàng vector của phiên bản `version_tag`."""
        import numpy as np

        docs = knowledge_repository.list_documents_for_version(version_tag)
        base_ids, base_dim, _ = self._base_ids_and_dim()
        seen_overlay_ids: Set[str] = set()

        all_rows: List[Dict[str, Any]] = []
        vec_parts: List[Any] = []
        vec_ids: List[str] = []
        included_doc_ids: List[int] = []

        for doc in docs:
            did = int(doc["id"])
            is_candidate = doc["vector_status"] == "synced" or (include_doc_ids and did in include_doc_ids)
            if not is_candidate:
                continue
            vpath = self.doc_vector_path(did)
            if not vpath.is_file():
                raise ValueError(f"Tài liệu #{did} thiếu tệp vector staging {vpath.name}.")

            rows = knowledge_repository.build_chunk_dicts_for_document(doc)
            if not rows:
                continue

            with np.load(vpath) as data:
                arr = np.asarray(data["embeddings"], dtype=np.float32)
                cids = [str(x) for x in data["chunk_ids"].tolist()]

            expected_cids = [r["chunk_id"] for r in rows]
            if cids != expected_cids or arr.ndim != 2 or len(arr) != len(rows):
                raise ValueError(f"Tài liệu #{did} có vector không khớp với các đoạn chunk trong CSDL.")
            if base_dim is not None and arr.shape[1] != base_dim:
                raise ValueError(f"Tài liệu #{did} có số chiều ({arr.shape[1]}) khác vector nền ({base_dim}).")
            norms = np.linalg.norm(arr, axis=1)
            if not np.isfinite(norms).all() or (norms == 0).any():
                raise ValueError(f"Tài liệu #{did} chứa vector không hợp lệ.")

            for cid in expected_cids:
                if cid in base_ids or cid in seen_overlay_ids:
                    raise ValueError(f"Trùng mã chunk_id '{cid}' khi dựng snapshot.")
                seen_overlay_ids.add(cid)

            all_rows.extend(rows)
            vec_parts.append(arr)
            vec_ids.extend(expected_cids)
            included_doc_ids.append(did)

        if vec_parts:
            merged_vecs = np.ascontiguousarray(np.vstack(vec_parts), dtype=np.float32)
        else:
            dim = base_dim or 1024
            merged_vecs = np.zeros((0, dim), dtype=np.float32)
        return all_rows, merged_vecs, vec_ids, included_doc_ids

    def publish_active_snapshot(
        self,
        version_tag: Optional[str] = None,
        *,
        include_doc_ids: Optional[Set[int]] = None,
        verify_fn: Optional[Callable[[Dict[str, Any]], None]] = None,
        rollback_on_failure: bool = True,
    ) -> Dict[str, Any]:
        """
        Dựng thư mục snapshot bất biến mới cho phiên bản active và publish nguyên tử `active_manifest.json`.
        Nếu kiểm tra index hoặc reload thất bại -> tự động rollback về generation trước đó.
        """
        with self._lock:
            target_ver = version_tag or knowledge_repository.get_active_version_tag()
            resolved = _resolve_base_corpus()
            chunks_p, link_p, vec_p = resolved.chunks_path, resolved.link_only_path, resolved.vector_path
            base_ids, base_dim, base_vec_exists = self._base_ids_and_dim()
            prev_manifest_bytes = (
                self.active_manifest_path.read_bytes() if self.active_manifest_path.is_file() else None
            )
            prev_ver_info = knowledge_repository.get_version_info(target_ver)
            prev_gen_id = prev_ver_info.get("active_generation_id", "") if prev_ver_info else ""

            ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            gen_id = f"gen_{ts}_{uuid.uuid4().hex[:8]}"
            snapshots_root = get_settings().snapshots_dir
            gen_dir = snapshots_root / gen_id
            gen_dir.mkdir(parents=True, exist_ok=True)

            try:
                overlay_rows, overlay_vecs, overlay_ids, doc_ids = self._collect_overlay_for_version(
                    target_ver,
                    include_doc_ids=include_doc_ids,
                )

                # Ghi overlay_chunks.jsonl và overlay_vectors.npz bên trong thư mục generation bất biến
                oc_path = gen_dir / "overlay_chunks.jsonl"
                with oc_path.open("w", encoding="utf-8") as fh:
                    for row in overlay_rows:
                        fh.write(json.dumps(row, ensure_ascii=False) + "\n")

                ov_path = gen_dir / "overlay_vectors.npz"
                if overlay_rows:
                    _write_npz_atomic(ov_path, overlay_vecs, overlay_ids)

                vector_ready = bool(base_vec_exists and resolved.hybrid_ready and (not overlay_rows or ov_path.is_file()))
                manifest = {
                    "generation_id": gen_id,
                    "version_tag": target_ver,
                    "engine_version": ENGINE_VERSION,
                    "data_layout": resolved.layout,
                    "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "base_chunks_count": len(base_ids),
                    "base_vector_dim": base_dim,
                    "base_vector_ready": base_vec_exists,
                    "link_only_exists": link_p.is_file(),
                    "overlay_chunks_count": len(overlay_rows),
                    "overlay_doc_ids": doc_ids,
                    "vector_ready": vector_ready,
                    "index_status": "ready" if resolved.bm25_ready else (resolved.layout if resolved.layout == "partial_v1" else "missing_base_corpus"),
                }
                (gen_dir / "manifest.json").write_text(
                    json.dumps(manifest, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )

                # Publish nguyên tử active_manifest.json
                tmp_manifest = snapshots_root / f"active_manifest.{uuid.uuid4().hex[:8]}.tmp.json"
                tmp_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
                os.replace(tmp_manifest, self.active_manifest_path)

                knowledge_repository.update_version_generation(target_ver, gen_id)

                spec = self.build_corpus_spec(target_ver)
                if verify_fn is not None:
                    verify_fn(spec)
                elif resolved.bm25_ready:
                    cfg = admin_repository.get_all_configs()
                    mode = str(cfg.get("retrieval_mode", "hybrid"))
                    mock_mode = bool(cfg.get("mock_mode", False))
                    if not mock_mode and mode in {"hybrid", "vector"} and resolved.hybrid_ready and vec_p.is_file():
                        # Trên máy thật có GPU/FAISS: kiểm tra nạp thực tế VectorStore + BM25 + Metadata
                        _ = HybridRetriever(mode=mode, corpus_spec=spec)
                    else:
                        # Khi chạy Mock Mode (hoặc máy không có FAISS): vẫn xác thực BM25 + Metadata thật trên JSONL
                        _ = HybridRetriever(mode="bm25", corpus_spec=spec)

                # Dọn bớt các snapshot cũ quá 5 generation để tránh đầy đĩa (giữ lại hiện hành & gần nhất)
                self._prune_old_snapshots(keep_ids={gen_id, prev_gen_id})
                return manifest

            except Exception:
                if rollback_on_failure:
                    if prev_manifest_bytes is not None:
                        tmp_rb = snapshots_root / f"rollback.{uuid.uuid4().hex[:8]}.tmp.json"
                        tmp_rb.write_bytes(prev_manifest_bytes)
                        os.replace(tmp_rb, self.active_manifest_path)
                    else:
                        self.active_manifest_path.unlink(missing_ok=True)
                    knowledge_repository.update_version_generation(target_ver, prev_gen_id)
                shutil.rmtree(gen_dir, ignore_errors=True)
                raise

    def _prune_old_snapshots(self, keep_ids: Set[str], max_keep: int = 5) -> None:
        snapshots_root = get_settings().snapshots_dir
        if not snapshots_root.is_dir():
            return
        dirs = sorted(
            [p for p in snapshots_root.iterdir() if p.is_dir() and p.name.startswith("gen_")],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        kept = set(keep_ids)
        for d in dirs[:max_keep]:
            kept.add(d.name)
        for d in dirs:
            if d.name not in kept:
                shutil.rmtree(d, ignore_errors=True)

    def inspect_legacy_uploaded_chunks(self) -> Dict[str, Any]:
        """Kiểm kê an toàn tệp `uploaded_chunks.jsonl` cũ mà không xóa dữ liệu."""
        settings = get_settings()
        path = settings.database_path.parent / "uploaded_chunks.jsonl"
        if not path.is_file():
            return {"exists": False, "path": str(path), "line_count": 0, "untracked_chunks": 0}
        rows = _read_jsonl_rows(path)
        from backend.database.sqlite_connection import db_session

        with db_session() as conn:
            tracked = {r["chunk_id"] for r in conn.execute("SELECT chunk_id FROM document_chunks").fetchall()}
        untracked = [r["chunk_id"] for r in rows if r.get("chunk_id") not in tracked]
        return {
            "exists": True,
            "path": str(path),
            "line_count": len(rows),
            "untracked_chunks": len(untracked),
        }

    def reconcile_on_startup(self) -> Optional[Dict[str, Any]]:
        """
        Đối soát nhất quán lúc khởi động máy chủ:
        đảm bảo `active_manifest.json` khớp với phiên bản active trong SQLite (giữ nguyên khi restart).
        """
        with self._lock:
            active_ver = knowledge_repository.get_active_version_tag()
            manifest = self.get_active_manifest()
            synced_docs = knowledge_repository.list_documents_for_version(active_ver, statuses=("synced",))
            if manifest and manifest.get("version_tag") == active_ver:
                gen_dir = get_settings().snapshots_dir / str(manifest.get("generation_id") or "")
                if (gen_dir / "manifest.json").is_file():
                    return manifest
            if synced_docs:
                try:
                    return self.publish_active_snapshot(active_ver, verify_fn=lambda _: None)
                except Exception as exc:
                    logger.warning("Không thể dựng lại snapshot khi khởi động (%s): %s", active_ver, exc)
                    return manifest
            return manifest


corpus_snapshot_service = CorpusSnapshotService()
