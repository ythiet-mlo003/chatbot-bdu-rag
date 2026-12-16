"""
Tệp: rag_engine/data_paths.py
Phân hệ: Quản lý đường dẫn dữ liệu nền thống nhất (dùng chung cho rag_engine và backend)
Mục đích:
    Cung cấp một nguồn phân giải đường dẫn duy nhất cho 3 tệp dữ liệu nền BDU:
    - Cấu trúc chuẩn v1 (ưu tiên):
        * data/bdu-knowledge-v1/chunks.jsonl
        * data/bdu-knowledge-v1/chunks_link_only.jsonl
        * data/bdu-vector-v1/vectors_bge_m3.npz
    - Cấu trúc cũ (tương thích trong giai đoạn chuyển tiếp):
        * chunks-v7.5.0-filtered/chunks-v7.5.0-filtered.jsonl
        * chunks-v7.5.0-filtered/chunks-v7.5.0-link-only.jsonl
        * embedding-colab-v7.5.0/vectors_bge_m3_with_linkonly-v7.5.0.npz
          (hoặc embedding-colab-v7.5.0/vector-result/vectors_bge_m3_with_linkonly-v7.5.0.npz)
    Quy tắc an toàn: tuyệt đối không trộn chunk của layout mới với vector của layout cũ
    hoặc ngược lại; nếu layout mới tồn tại không đầy đủ sẽ báo lỗi rõ ràng.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# Đường dẫn tương đối từ thư mục gốc dự án (BDU_DATA_ROOT) cho cấu trúc v1 mới
V1_CHUNKS_REL = Path("data") / "bdu-knowledge-v1" / "chunks.jsonl"
V1_LINK_ONLY_REL = Path("data") / "bdu-knowledge-v1" / "chunks_link_only.jsonl"
V1_VECTOR_REL = Path("data") / "bdu-vector-v1" / "vectors_bge_m3.npz"

# Đường dẫn tương đối cho cấu trúc v7.5.0 cũ
LEGACY_CHUNKS_REL = Path("chunks-v7.5.0-filtered") / "chunks-v7.5.0-filtered.jsonl"
LEGACY_LINK_ONLY_REL = Path("chunks-v7.5.0-filtered") / "chunks-v7.5.0-link-only.jsonl"
LEGACY_VECTOR_NAME = "vectors_bge_m3_with_linkonly-v7.5.0.npz"
LEGACY_VECTOR_REL = Path("embedding-colab-v7.5.0") / LEGACY_VECTOR_NAME
LEGACY_VECTOR_ALT_REL = Path("embedding-colab-v7.5.0") / "vector-result" / LEGACY_VECTOR_NAME

# Mã SHA-256 gốc đã xác minh của bộ 3 tệp dữ liệu nền
EXPECTED_BASE_SHA256: Dict[str, str] = {
    "chunks": "dec072d4ff9a926683670085bf2e87196ce220b843e900a26da7552bdfdb1e7b",
    "link_only": "3f88a3798d4f413aad897f7844b915528c9ace446b13a31b1c76a74ff5d71ea3",
    "vector": "e2d5e1f7ec2e0af7c8502eb2c06357dc9c54fabb16140e8c889ea4b7b61157f5",
}


@dataclass(frozen=True)
class ResolvedCorpusPaths:
    """Kết quả phân giải vị trí 3 tệp dữ liệu nền cùng trạng thái hợp lệ cho BM25 / Hybrid."""

    data_root: Path
    layout: str  # 'v1' | 'legacy_v750' | 'partial_v1' | 'partial_legacy' | 'missing'
    chunks_path: Path
    link_only_path: Path
    vector_path: Path
    bm25_ready: bool
    hybrid_ready: bool
    error: str = ""
    warnings: Tuple[str, ...] = ()


def _normalize_data_root_candidate(candidate: Path) -> Path:
    """
    Chuẩn hóa gốc dữ liệu để luôn trỏ vào thư mục gốc dự án (tránh lỗi ghép `data/data`).
    Nếu biến môi trường lỡ trỏ thẳng vào `<root>/data` chứa `bdu-knowledge-v1`, lùi về `<root>`.
    """
    resolved = candidate.expanduser()
    if (
        resolved.name == "data"
        and (resolved / "bdu-knowledge-v1").exists()
        and not (resolved / "data" / "bdu-knowledge-v1").exists()
    ):
        return resolved.parent
    return resolved


def resolve_data_root(explicit_root: Optional[str | Path] = None) -> Path:
    """
    Xác định thư mục gốc chứa dữ liệu từ tham số truyền vào, biến môi trường `BDU_DATA_ROOT`,
    hoặc tự dò quanh thư mục mã nguồn `rag_engine/`.
    """
    if explicit_root is not None and str(explicit_root).strip():
        return _normalize_data_root_candidate(Path(explicit_root))
    env_root = os.getenv("BDU_DATA_ROOT", "").strip()
    if env_root:
        return _normalize_data_root_candidate(Path(env_root))

    here = Path(__file__).resolve().parent
    # Ưu tiên thư mục có sẵn layout mới hoàn chỉnh, sau đó mới xét layout cũ
    for base in (here, here.parent):
        if (base / V1_CHUNKS_REL).is_file() and (base / V1_LINK_ONLY_REL).is_file():
            return base
    for base in (here, here.parent):
        if (base / "data" / "bdu-knowledge-v1").is_dir() or (base / "data" / "bdu-vector-v1").is_dir():
            return base
    for base in (here, here.parent):
        if (base / "chunks-v7.5.0-filtered").is_dir():
            return base
    return here.parent


def _legacy_paths_for_root(root: Path) -> Tuple[Path, Path, Path]:
    chunks = root / LEGACY_CHUNKS_REL
    link_only = root / LEGACY_LINK_ONLY_REL
    vec = root / LEGACY_VECTOR_REL
    if not vec.is_file():
        alt_vec = root / LEGACY_VECTOR_ALT_REL
        if alt_vec.is_file():
            vec = alt_vec
    return chunks, link_only, vec


def _v1_paths_for_root(root: Path) -> Tuple[Path, Path, Path]:
    return root / V1_CHUNKS_REL, root / V1_LINK_ONLY_REL, root / V1_VECTOR_REL


def _missing_labels(chunks: Path, link_only: Path, vec: Path) -> List[str]:
    missing: List[str] = []
    if not chunks.is_file():
        missing.append(chunks.name)
    if not link_only.is_file():
        missing.append(link_only.name)
    if not vec.is_file():
        missing.append(vec.name)
    return missing


def resolve_corpus_paths(
    data_root: Optional[str | Path] = None,
    prefer_layout: Optional[str] = None,
) -> ResolvedCorpusPaths:
    """
    Phân giải nhất quán 3 tệp dữ liệu nền theo nguyên tắc:
      1) `v1` đầy đủ luôn được ưu tiên khi `prefer_layout` là `'auto'` (mặc định).
      2) Nếu `v1` chỉ có một phần nhưng không đủ cả 3 tệp, báo lỗi rõ (`partial_v1`) và
         KHÔNG tự trộn hoặc âm thầm chuyển từng tệp sang layout cũ (trừ khi đặt `BDU_DATA_LAYOUT=legacy`).
      3) Hỗ trợ chọn tường minh qua `BDU_DATA_LAYOUT` (`auto` | `v1` | `legacy`).
    """
    root = resolve_data_root(data_root)
    policy = (prefer_layout or os.getenv("BDU_DATA_LAYOUT", "auto")).strip().lower() or "auto"
    if policy not in {"auto", "v1", "legacy"}:
        policy = "auto"

    v1_c, v1_l, v1_v = _v1_paths_for_root(root)
    leg_c, leg_l, leg_v = _legacy_paths_for_root(root)

    v1_files_count = sum(1 for p in (v1_c, v1_l, v1_v) if p.is_file())
    v1_dirs_exist = (root / "data" / "bdu-knowledge-v1").exists() or (root / "data" / "bdu-vector-v1").exists()
    leg_files_count = sum(1 for p in (leg_c, leg_l, leg_v) if p.is_file())

    if policy == "v1":
        if v1_files_count == 3:
            return ResolvedCorpusPaths(root, "v1", v1_c, v1_l, v1_v, True, True)
        if v1_files_count == 0 and not v1_dirs_exist:
            return ResolvedCorpusPaths(
                root,
                "missing",
                v1_c,
                v1_l,
                v1_v,
                False,
                False,
                error="Chưa có dữ liệu ở cấu trúc mới (data/bdu-knowledge-v1, data/bdu-vector-v1).",
            )
        missing = _missing_labels(v1_c, v1_l, v1_v)
        bm25_ok = v1_c.is_file() and v1_l.is_file()
        return ResolvedCorpusPaths(
            root,
            "partial_v1",
            v1_c,
            v1_l,
            v1_v,
            bm25_ok,
            False,
            error=f"Cấu trúc dữ liệu mới (v1) chưa đầy đủ: thiếu {', '.join(missing)}.",
        )

    if policy == "legacy":
        if leg_files_count == 3:
            return ResolvedCorpusPaths(
                root,
                "legacy_v750",
                leg_c,
                leg_l,
                leg_v,
                True,
                True,
                warnings=("Đang sử dụng cấu trúc dữ liệu cũ v7.5.0 theo BDU_DATA_LAYOUT=legacy.",),
            )
        if leg_files_count == 0:
            return ResolvedCorpusPaths(
                root,
                "missing",
                leg_c,
                leg_l,
                leg_v,
                False,
                False,
                error="Không tìm thấy bộ dữ liệu cũ v7.5.0 trong chunks-v7.5.0-filtered và embedding-colab-v7.5.0.",
            )
        missing = _missing_labels(leg_c, leg_l, leg_v)
        bm25_ok = leg_c.is_file() and leg_l.is_file()
        return ResolvedCorpusPaths(
            root,
            "partial_legacy",
            leg_c,
            leg_l,
            leg_v,
            bm25_ok,
            False,
            error=f"Cấu trúc dữ liệu cũ v7.5.0 chưa đầy đủ: thiếu {', '.join(missing)}.",
        )

    # Chế độ 'auto': ưu tiên cấu trúc mới đầy đủ, cấm trộn lẫn khi mới đang dở dang
    if v1_files_count == 3:
        warnings: Tuple[str, ...] = ()
        if leg_files_count > 0:
            warnings = ("Đang ưu tiên dữ liệu chuẩn mới (data/bdu-knowledge-v1, data/bdu-vector-v1); bộ cũ v7.5.0 vẫn được giữ nguyên làm dự phòng.",)
        return ResolvedCorpusPaths(root, "v1", v1_c, v1_l, v1_v, True, True, warnings=warnings)

    if v1_files_count > 0:
        missing = _missing_labels(v1_c, v1_l, v1_v)
        if leg_files_count > 0:
            # Nếu cả hai đều có mặt nhưng layout mới dở dang: báo lỗi rõ, không trộn hoặc tự fallback âm thầm
            return ResolvedCorpusPaths(
                root,
                "partial_v1",
                v1_c,
                v1_l,
                v1_v,
                False,
                False,
                error=(
                    f"Phát hiện dữ liệu cấu trúc mới (data/bdu-knowledge-v1, data/bdu-vector-v1) chưa đầy đủ "
                    f"(thiếu {', '.join(missing)}). Hãy chạy `python scripts/migrate_data_layout.py --apply` "
                    "để hoàn tất hoặc đặt `BDU_DATA_LAYOUT=legacy` nếu cần tạm dùng bộ cũ."
                ),
            )
        # Nếu chỉ có tệp JSONL mới (thường gặp trong fixture test BM25): cho phép bm25_ready, đánh dấu hybrid_ready=False
        bm25_ok = v1_c.is_file() and v1_l.is_file()
        return ResolvedCorpusPaths(
            root,
            "partial_v1",
            v1_c,
            v1_l,
            v1_v,
            bm25_ok,
            False,
            error=f"Cấu trúc dữ liệu mới (v1) thiếu {', '.join(missing)}.",
        )

    if leg_files_count == 3:
        return ResolvedCorpusPaths(
            root,
            "legacy_v750",
            leg_c,
            leg_l,
            leg_v,
            True,
            True,
            warnings=("Đang dùng cấu trúc dữ liệu cũ v7.5.0; khuyến nghị chạy scripts/migrate_data_layout.py để chuẩn hóa sang v1.",),
        )

    if leg_files_count > 0:
        missing = _missing_labels(leg_c, leg_l, leg_v)
        bm25_ok = leg_c.is_file() and leg_l.is_file()
        return ResolvedCorpusPaths(
            root,
            "partial_legacy",
            leg_c,
            leg_l,
            leg_v,
            bm25_ok,
            False,
            error=f"Cấu trúc dữ liệu cũ v7.5.0 thiếu {', '.join(missing)}.",
        )

    return ResolvedCorpusPaths(
        root,
        "missing",
        v1_c,
        v1_l,
        v1_v,
        False,
        False,
        error="Không tìm thấy bộ dữ liệu nền BDU trong thư mục data/bdu-knowledge-v1 hoặc cấu trúc v7.5.0 cũ.",
    )


__all__ = [
    "EXPECTED_BASE_SHA256",
    "LEGACY_CHUNKS_REL",
    "LEGACY_LINK_ONLY_REL",
    "LEGACY_VECTOR_ALT_REL",
    "LEGACY_VECTOR_NAME",
    "LEGACY_VECTOR_REL",
    "ResolvedCorpusPaths",
    "V1_CHUNKS_REL",
    "V1_LINK_ONLY_REL",
    "V1_VECTOR_REL",
    "resolve_corpus_paths",
    "resolve_data_root",
]
