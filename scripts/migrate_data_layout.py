"""
Tệp: scripts/migrate_data_layout.py
Phân hệ: Quản trị dữ liệu nền ChatBDU v1.0-stable
Mục đích:
    Chuyển đổi (sao chép an toàn, KHÔNG xóa hay sửa nguồn cũ) 3 tệp dữ liệu nền
    từ cấu trúc cũ v7.5.0 sang cấu trúc chuẩn v1 từ thư mục gốc dự án:
      1) chunks-v7.5.0-filtered/chunks-v7.5.0-filtered.jsonl
         -> data/bdu-knowledge-v1/chunks.jsonl
      2) chunks-v7.5.0-filtered/chunks-v7.5.0-link-only.jsonl
         -> data/bdu-knowledge-v1/chunks_link_only.jsonl
      3) embedding-colab-v7.5.0/vectors_bge_m3_with_linkonly-v7.5.0.npz
         (hoặc vector-result/vectors_bge_m3_with_linkonly-v7.5.0.npz)
         -> data/bdu-vector-v1/vectors_bge_m3.npz

    Quy tắc an toàn:
      - Mặc định chỉ kiểm tra (--dry-run) nếu không truyền --apply hoặc --verify.
      - Copy qua tệp tạm + os.replace nguyên tử; bỏ qua nếu đích đã tồn tại và trùng SHA-256;
        dừng báo lỗi nếu đích tồn tại nhưng khác SHA-256 với nguồn.
      - Không bao giờ xóa, di chuyển, cắt lại chunk hay nhúng lại vector nền.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from rag_engine.data_paths import (
    EXPECTED_BASE_SHA256,
    LEGACY_CHUNKS_REL,
    LEGACY_LINK_ONLY_REL,
    LEGACY_VECTOR_ALT_REL,
    LEGACY_VECTOR_REL,
    V1_CHUNKS_REL,
    V1_LINK_ONLY_REL,
    V1_VECTOR_REL,
    resolve_corpus_paths,
)


def sha256_file(path: Path) -> str:
    """Tính mã SHA-256 theo khối 1 MiB để tiết kiệm RAM."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _source_target_pairs(root: Path) -> List[Tuple[str, Path, Path]]:
    """Trả danh sách 3 cặp `(tên_logic, đường_dẫn_cũ, đường_dẫn_mới)` theo thư mục `root`."""
    vec_src = root / LEGACY_VECTOR_REL
    if not vec_src.is_file() and (root / LEGACY_VECTOR_ALT_REL).is_file():
        vec_src = root / LEGACY_VECTOR_ALT_REL
    return [
        ("chunks", root / LEGACY_CHUNKS_REL, root / V1_CHUNKS_REL),
        ("link_only", root / LEGACY_LINK_ONLY_REL, root / V1_LINK_ONLY_REL),
        ("vector", vec_src, root / V1_VECTOR_REL),
    ]


def _atomic_copy(src: Path, dst: Path) -> None:
    """Sao chép nguyên tử trong cùng thư mục đích rồi dùng `os.replace`."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
    except Exception:
        if tmp.is_file():
            tmp.unlink(missing_ok=True)
        raise


def run_dry_run(root: Path, skip_expected_hash: bool = False) -> int:
    """Kiểm tra trước nguồn, đích và SHA-256 mà không ghi xuống đĩa."""
    print(f"[DRY-RUN] Thư mục gốc kiểm tra: {root}")
    has_error = False
    for key, src, dst in _source_target_pairs(root):
        if not src.is_file():
            print(f"  [THIẾU NGUỒN] {key}: không tìm thấy {src}")
            has_error = True
            continue
        src_hash = sha256_file(src)
        exp = EXPECTED_BASE_SHA256.get(key, "")
        hash_note = "skip-check" if skip_expected_hash else ("khớp chuẩn v7.5.0" if src_hash == exp else f"KHÁC chuẩn v7.5.0 ({src_hash})")
        if not skip_expected_hash and src_hash != exp:
            has_error = True
        if dst.is_file():
            dst_hash = sha256_file(dst)
            if dst_hash == src_hash:
                action = "SKIP (đích đã tồn tại và trùng SHA-256)"
            else:
                action = "CONFLICT (đích tồn tại nhưng KHÁC SHA-256 — sẽ chặn ghi đè)"
                has_error = True
        else:
            action = f"COPY -> {dst}"
        print(f"  [{key}] {src.name} ({src.stat().st_size:,} B, sha256={src_hash[:16]}..., {hash_note}) | {action}")
    return 1 if has_error else 0


def run_apply(root: Path, skip_expected_hash: bool = False) -> int:
    """Sao chép an toàn 3 tệp sang cấu trúc v1 (idempotent, không ghi đè xung đột, không xóa nguồn cũ)."""
    print(f"[APPLY] Sao chép dữ liệu nền sang cấu trúc v1 tại: {root}")
    for key, src, dst in _source_target_pairs(root):
        if not src.is_file():
            print(f"  [LỖI] Thiếu tệp nguồn {src}", file=sys.stderr)
            return 1
        src_hash = sha256_file(src)
        exp = EXPECTED_BASE_SHA256.get(key, "")
        if not skip_expected_hash and src_hash != exp:
            print(
                f"  [LỖI] SHA-256 tệp nguồn {src} ({src_hash}) không khớp chuẩn ({exp}). Dừng để bảo vệ dữ liệu.",
                file=sys.stderr,
            )
            return 1
        if dst.is_file():
            dst_hash = sha256_file(dst)
            if dst_hash == src_hash:
                print(f"  [OK/SKIP] {dst.relative_to(root)} đã có sẵn và trùng SHA-256.")
                continue
            print(
                f"  [XUNG ĐỘT] {dst} đã tồn tại nhưng SHA-256 khác nguồn ({dst_hash} != {src_hash}). "
                "Không tự ghi đè; hãy kiểm tra thủ công.",
                file=sys.stderr,
            )
            return 1
        _atomic_copy(src, dst)
        copied_hash = sha256_file(dst)
        if copied_hash != src_hash:
            print(f"  [LỖI] Bản sao {dst} bị sai hash sau khi ghi!", file=sys.stderr)
            return 1
        print(f"  [COPIED] {src.relative_to(root)} -> {dst.relative_to(root)} (sha256={copied_hash[:16]}...)")
    return 0


def _read_jsonl_chunk_ids(path: Path) -> Tuple[int, List[str]]:
    """Đọc số dòng hợp lệ và danh sách `chunk_id` từ JSONL."""
    ids: List[str] = []
    with path.open("r", encoding="utf-8") as fh:
        for line_no, raw in enumerate(fh, 1):
            s = raw.strip()
            if not s:
                continue
            obj = json.loads(s)
            cid = obj.get("chunk_id")
            if not isinstance(cid, str) or not cid:
                raise ValueError(f"{path.name}:{line_no} thiếu chunk_id hợp lệ.")
            ids.append(cid)
    return len(ids), ids


def run_verify(root: Path, skip_expected_hash: bool = False) -> int:
    """
    Kiểm tra toàn vẹn layout v1 sau migrate:
      - Khớp SHA-256 giữa nguồn (nếu có) và đích; khớp chuẩn v7.5.0 (trừ khi --skip-expected-hash).
      - Kiểm tra JSONL đọc được, không trùng `chunk_id`.
      - Mở NPZ kiểm tra mảng `embeddings`, `chunk_ids`, vector hữu hạn/khác 0, và khớp 100% tập `chunk_id`.
      - Kiểm tra bộ phân giải `resolve_corpus_paths(root)` nhận đúng `layout == 'v1'`.
    """
    import numpy as np

    print(f"[VERIFY] Kiểm tra toàn vẹn cấu trúc v1 tại: {root}")
    resolved = resolve_corpus_paths(root)
    if resolved.layout != "v1" or not resolved.hybrid_ready:
        print(f"  [LỖI] resolve_corpus_paths trả về layout={resolved.layout}, hybrid_ready={resolved.hybrid_ready}, error={resolved.error}", file=sys.stderr)
        return 1

    for key, src, dst in _source_target_pairs(root):
        if not dst.is_file():
            print(f"  [LỖI] Thiếu tệp đích {dst}", file=sys.stderr)
            return 1
        dst_hash = sha256_file(dst)
        if not skip_expected_hash and dst_hash != EXPECTED_BASE_SHA256[key]:
            print(f"  [LỖI] {dst} có SHA-256={dst_hash}, khác chuẩn {EXPECTED_BASE_SHA256[key]}", file=sys.stderr)
            return 1
        if src.is_file():
            src_hash = sha256_file(src)
            if src_hash != dst_hash:
                print(f"  [LỖI] {dst} khác SHA-256 với tệp nguồn {src}", file=sys.stderr)
                return 1
        print(f"  [SHA-256 OK] {dst.relative_to(root)} = {dst_hash}")

    n_chunks, c_ids = _read_jsonl_chunk_ids(resolved.chunks_path)
    n_links, l_ids = _read_jsonl_chunk_ids(resolved.link_only_path)
    all_ids = c_ids + l_ids
    if len(set(all_ids)) != len(all_ids):
        print("  [LỖI] Phát hiện chunk_id bị trùng giữa chunks và chunks_link_only.", file=sys.stderr)
        return 1

    with np.load(resolved.vector_path) as data:
        if "embeddings" not in data or "chunk_ids" not in data:
            print("  [LỖI] Tệp NPZ thiếu khóa 'embeddings' hoặc 'chunk_ids'.", file=sys.stderr)
            return 1
        emb = np.asarray(data["embeddings"], dtype=np.float32)
        vec_ids = [str(x) for x in data["chunk_ids"].tolist()]

    if emb.ndim != 2 or len(emb) != len(vec_ids):
        print(f"  [LỖI] Kích thước mảng embeddings {emb.shape} không khớp chunk_ids ({len(vec_ids)}).", file=sys.stderr)
        return 1
    if len(set(vec_ids)) != len(vec_ids) or set(vec_ids) != set(all_ids):
        print(
            f"  [LỖI] Tập chunk_id giữa JSONL ({len(all_ids)}) và NPZ ({len(vec_ids)}) không khớp.",
            file=sys.stderr,
        )
        return 1
    norms = np.linalg.norm(emb, axis=1)
    if not np.isfinite(norms).all() or (norms == 0).any():
        print("  [LỖI] Tệp vector chứa NaN/Inf hoặc vector norm = 0.", file=sys.stderr)
        return 1

    order_note = "khớp thứ tự 1-1" if vec_ids == all_ids else "cùng tập ID (sẽ căn chỉnh lúc nạp VectorStore)"
    print(
        f"  [INTEGRITY OK] chunks={n_chunks:,} + link_only={n_links:,} = {len(all_ids):,} | "
        f"vectors={emb.shape[0]:,} x {emb.shape[1]} ({order_note}) | layout={resolved.layout}"
    )
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Chuyển đổi & kiểm tra cấu trúc 3 tệp dữ liệu nền ChatBDU sang v1.")
    parser.add_argument("--root", type=Path, default=ROOT_DIR, help="Thư mục gốc dự án chứa data/ và bản cũ v7.5.0")
    parser.add_argument("--dry-run", action="store_true", help="Chỉ kiểm tra trước và báo cáo (mặc định nếu không truyền --apply/--verify)")
    parser.add_argument("--apply", action="store_true", help="Thực hiện copy an toàn sang cấu trúc mới v1")
    parser.add_argument("--verify", action="store_true", help="Kiểm tra SHA-256, số dòng JSONL và ma trận vector NPZ sau copy")
    parser.add_argument("--skip-expected-hash", action="store_true", help="Bỏ qua đối chiếu hash cố định của bộ v7.5.0 (chỉ dùng cho fixture test)")
    args = parser.parse_args(argv)

    root = args.root.expanduser().resolve()
    if not args.apply and not args.verify:
        return run_dry_run(root, skip_expected_hash=args.skip_expected_hash)

    if args.apply:
        rc = run_apply(root, skip_expected_hash=args.skip_expected_hash)
        if rc != 0:
            return rc
    if args.verify:
        return run_verify(root, skip_expected_hash=args.skip_expected_hash)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
