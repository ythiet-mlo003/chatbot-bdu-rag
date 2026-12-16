"""
Kiểm thử chuẩn hóa đường dẫn dữ liệu (data_paths), script migrate_data_layout.py,
migration prompt 1 lần bảo toàn tùy chỉnh Admin và validate URL nội bộ `/api/v1/documents/{id}`.
"""
from __future__ import annotations

import contextlib
import json
import sqlite3
from pathlib import Path

import numpy as np
import pytest

from rag_engine import HybridRetriever
from rag_engine import rag_pipeline as core
from rag_engine.data_paths import (
    LEGACY_CHUNKS_REL,
    LEGACY_LINK_ONLY_REL,
    LEGACY_VECTOR_REL,
    V1_CHUNKS_REL,
    V1_LINK_ONLY_REL,
    V1_VECTOR_REL,
    resolve_corpus_paths,
)
from scripts import migrate_data_layout


def _write_min_corpus_files(base: Path, layout: str, include_vector: bool = True):
    c1 = {"chunk_id": "doc#0", "file": "bdu/a.txt", "chunk_idx": 0, "title": "Thông báo BDU", "year": "2026", "source_url": "https://bdu.edu.vn/a", "text": "Học phí CNTT năm 2026."}
    c2 = {"chunk_id": "link#0", "file": "bdu/l.txt", "chunk_idx": 0, "title": "Biểu mẫu", "year": "2026", "source_url": "https://bdu.edu.vn/l", "text": "Biểu mẫu."}
    if layout == "v1":
        cp, lp, vp = base / V1_CHUNKS_REL, base / V1_LINK_ONLY_REL, base / V1_VECTOR_REL
    else:
        cp, lp, vp = base / LEGACY_CHUNKS_REL, base / LEGACY_LINK_ONLY_REL, base / LEGACY_VECTOR_REL
    cp.parent.mkdir(parents=True, exist_ok=True)
    vp.parent.mkdir(parents=True, exist_ok=True)
    cp.write_text(json.dumps(c1, ensure_ascii=False) + "\n", encoding="utf-8")
    lp.write_text(json.dumps(c2, ensure_ascii=False) + "\n", encoding="utf-8")
    if include_vector:
        emb = np.array([[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]], dtype=np.float32)
        np.savez_compressed(vp, embeddings=emb, chunk_ids=np.array(["doc#0", "link#0"]))


def test_data_paths_resolution_prioritizes_v1_and_never_mixes_layouts(tmp_path: Path, monkeypatch):
    # 1. Chỉ có layout cũ
    _write_min_corpus_files(tmp_path, "legacy", include_vector=True)
    r_leg = resolve_corpus_paths(tmp_path)
    assert r_leg.layout == "legacy_v750" and r_leg.bm25_ready and r_leg.hybrid_ready

    # 2. Cả hai tồn tại nhưng layout mới THIẾU vector -> tuyệt đối KHÔNG trộn hoặc tự fallback âm thầm
    _write_min_corpus_files(tmp_path, "v1", include_vector=False)
    r_partial = resolve_corpus_paths(tmp_path)
    assert r_partial.layout == "partial_v1"
    assert not r_partial.hybrid_ready and not r_partial.bm25_ready
    assert "vectors_bge_m3.npz" in r_partial.error

    # Đặt BDU_DATA_LAYOUT=legacy vẫn dùng bộ cũ hoàn chỉnh khi cần rollback
    monkeypatch.setenv("BDU_DATA_LAYOUT", "legacy")
    r_forced_leg = resolve_corpus_paths(tmp_path)
    assert r_forced_leg.layout == "legacy_v750" and r_forced_leg.hybrid_ready
    monkeypatch.delenv("BDU_DATA_LAYOUT")

    # 3. Khi layout mới đủ cả 3 tệp -> ưu tiên v1; truyền nhầm <root>/data cũng không ghép data/data
    _write_min_corpus_files(tmp_path, "v1", include_vector=True)
    r_v1 = resolve_corpus_paths(tmp_path / "data")
    assert r_v1.layout == "v1" and r_v1.bm25_ready and r_v1.hybrid_ready
    assert r_v1.data_root == tmp_path

    # 4. HybridRetriever nạp được từ root layout mới mà không cần truyền corpus_spec thủ công
    monkeypatch.setenv("BDU_DATA_ROOT", str(tmp_path))
    ret = HybridRetriever("bm25")
    assert len(ret.rows) == 2


def test_migrate_data_layout_script_dry_run_apply_verify_and_conflict_guard(tmp_path: Path):
    _write_min_corpus_files(tmp_path, "legacy", include_vector=True)

    assert migrate_data_layout.main(["--root", str(tmp_path), "--dry-run", "--skip-expected-hash"]) == 0
    assert not (tmp_path / V1_CHUNKS_REL).exists()

    assert migrate_data_layout.main(["--root", str(tmp_path), "--apply", "--verify", "--skip-expected-hash"]) == 0
    # Nguồn cũ giữ nguyên 100%, đích mới khớp SHA-256
    assert (tmp_path / LEGACY_CHUNKS_REL).is_file()
    assert migrate_data_layout.sha256_file(tmp_path / LEGACY_CHUNKS_REL) == migrate_data_layout.sha256_file(tmp_path / V1_CHUNKS_REL)

    # Chạy lại lần 2 idempotent
    assert migrate_data_layout.main(["--root", str(tmp_path), "--apply", "--verify", "--skip-expected-hash"]) == 0

    # Nếu đích bị thay đổi nội dung -> từ chối ghi đè (exit != 0)
    (tmp_path / V1_CHUNKS_REL).write_text('{"chunk_id":"tampered"}\n', encoding="utf-8")
    assert migrate_data_layout.main(["--root", str(tmp_path), "--apply", "--skip-expected-hash"]) == 1


def test_v10_prompt_migration_preserves_admin_customized_prompt(isolated_env):
    """Migration prompt v1.0 chỉ nâng cấp prompt hệ thống (`updated_by IS NULL`), giữ nguyên prompt Admin tự sửa."""
    from backend.database.migrations import DDL_PATH, run_migrations

    db_path: Path = isolated_env["db_path"]
    now = "2026-12-13T10:00:00+00:00"
    with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
        conn.executescript(DDL_PATH.read_text(encoding="utf-8"))
        conn.execute(
            "INSERT INTO users (id, username, email, password_hash, role, display_name, auth_provider, has_password, created_at) "
            "VALUES (10, 'editor1', 'ed@example.test', 'x', 'admin', 'Admin', 'local', 1, ?)",
            (now,),
        )
        # Admin tự tùy chỉnh rag_system_prompt (updated_by = 10), còn dialogue_planner vẫn là mặc định hệ thống (updated_by IS NULL)
        conn.execute(
            "INSERT INTO prompt_templates (prompt_key, version_no, content, change_note, is_active, updated_by, created_at) "
            "VALUES ('rag_system_prompt', 2, 'Prompt riêng do Admin tự viết.', 'custom', 1, 10, ?)",
            (now,),
        )
        conn.execute(
            "INSERT INTO prompt_templates (prompt_key, version_no, content, change_note, is_active, updated_by, created_at) "
            "VALUES ('dialogue_planner', 1, 'Planner cũ mặc định.', 'default', 1, NULL, ?)",
            (now,),
        )
        conn.commit()

    run_migrations()
    run_migrations()  # Restart lần 2 idempotent

    with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
        conn.row_factory = sqlite3.Row
        rag_active = conn.execute(
            "SELECT version_no, content FROM prompt_templates WHERE prompt_key='rag_system_prompt' AND is_active=1"
        ).fetchone()
        assert rag_active["content"] == "Prompt riêng do Admin tự viết."
        assert rag_active["version_no"] == 2

        plan_active = conn.execute(
            "SELECT version_no, content FROM prompt_templates WHERE prompt_key='dialogue_planner' AND is_active=1"
        ).fetchone()
        assert plan_active["version_no"] == 2
        assert "ChatBDU" in plan_active["content"]


def test_single_validate_reply_accepts_internal_document_url():
    chunks = [
        {
            "n": 1,
            "chunk_id": "up#0",
            "title": "Thông báo thử nghiệm nội bộ",
            "source_url": "/api/v1/documents/42",
            "text": "Sinh viên nộp lệ phí thử nghiệm 100.000 đồng tại Phòng Tài chính.",
        }
    ]
    reply = {
        "status": "answer",
        "sources": [1],
        "evidence": [{"source": 1, "quote": "Sinh viên nộp lệ phí thử nghiệm 100.000 đồng"}],
        "answer": "Lệ phí thử nghiệm là 100.000 đồng.",
    }
    ans, srcs = core.validate_reply(reply, chunks)
    assert "100.000 đồng" in ans
    assert srcs == [("/api/v1/documents/42", "Thông báo thử nghiệm nội bộ")]
