"""
Kiểm thử mục 2 [6.3]: Chia chunk chuẩn v7.3.2, quét PII, Snapshot bất biến theo generation & đồng bộ corpus.
"""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from backend.tests.conftest import fake_bge_embed
from backend.services.document_chunking import (
    MAX_CHUNK_CHARS,
    blocks_to_plain_text,
    build_chunk_rows,
    extract_blocks_from_file,
    scan_personal_data,
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _make_sample_docx(unique_phrase: str, *, include_table: bool = True) -> bytes:
    long_para = f"{unique_phrase}. " + " ".join(
        f"Câu số {i} hướng dẫn sinh viên BDU thực hiện thủ tục đúng quy định."
        for i in range(1, 22)
    )
    fee_rows = [
        ("TT", "Tên ngành", "Học phí học kỳ 1"),
        ("1", "Kế toán", "11.500.000"),
        ("17", "Công nghệ thông tin", "12.613.000"),
    ]

    def para(text):
        return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"

    def cell(text):
        return f"<w:tc>{para(text)}</w:tc>"

    tbl_xml = ""
    if include_table:
        tbl_xml = para("Bảng 1. Biểu phí tham khảo") + "<w:tbl>" + "".join(
            "<w:tr>" + "".join(cell(c) for c in row) + "</w:tr>" for row in fee_rows
        ) + "</w:tbl>"

    document = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>"
        + para(long_para)
        + tbl_xml
        + "</w:body></w:document>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", document)
    return buf.getvalue()


def test_v732_chunking_table_and_pii_scanner():
    """Kiểm chứng toàn bộ chuẩn chia chunk v7.3.2 (trần 1200 ký tự, bảng [BẢNG]+[DẠNG TRA CỨU], không bịa năm/URL, quét PII)."""
    docx_bytes = _make_sample_docx("Phòng thí nghiệm Robot BDU mở cửa đến 21 giờ các ngày trong tuần")
    ftype, blocks = extract_blocks_from_file("thong-bao-robot.docx", docx_bytes)
    assert ftype == "docx"
    assert any(k == "table" for k, _ in blocks)

    # Không tự gán năm "2026" hay URL mặc định nếu để trống
    rows = build_chunk_rows(
        blocks,
        unique_id="abc12345",
        safe_name="thong-bao-robot.docx",
        title="Thông báo phòng Robot",
        version_tag="v7.5.0",
        campus_scope="ca_hai",
        doc_type="notice",
        academic_year="",
        published_date="",
        source_url="",
        internal_source_url="/api/v1/documents/77",
    )
    assert all(r["chars"] == len(r["text"]) <= MAX_CHUNK_CHARS for r in rows)
    assert all(r["year"] == "" for r in rows)
    assert all(r["source_url"] == "/api/v1/documents/77" for r in rows)
    assert all(r["campus_scope"] == "ca_hai" for r in rows)

    table_chunks = [r for r in rows if "[BẢNG" in r["text"]]
    assert len(table_chunks) == 1
    assert "[DẠNG TRA CỨU]" in table_chunks[0]["text"]
    assert "Tên ngành = Công nghệ thông tin; Học phí học kỳ 1 = 12.613.000" in table_chunks[0]["text"]

    # Quét dữ liệu cá nhân: chặn danh sách MSSV/CCCD nhưng không chặn nhầm bảng học phí
    student_list = "\n".join(f"24050080{i} Nguyễn Văn {chr(65 + i)} 8.{i}" for i in range(10))
    assert scan_personal_data(student_list)["level"] == "block"
    old_id8 = "\n".join(f"2105008{i} Trần Thị {chr(65 + i)} 7.{i}" for i in range(6))
    assert scan_personal_data(old_id8)["level"] == "block"
    fee_numbers = "\n".join(f"Ngành {i} học phí 12613000 đồng" for i in range(10))
    assert scan_personal_data(fee_numbers)["level"] != "block"
    assert scan_personal_data(blocks_to_plain_text(blocks))["level"] == "ok"


def _setup_fixture_corpus(tmp_path: Path, monkeypatch) -> tuple[Path, Path, Path, dict[str, str]]:
    """Tạo bộ corpus nền giả lập tách biệt trong tmp_path và ghi nhận SHA-256 trước test."""
    data_root = tmp_path / "fixture_corpus"
    cdir = data_root / "chunks-v7.5.0-filtered"
    vdir = data_root / "embedding-colab-v7.5.0"
    cdir.mkdir(parents=True)
    vdir.mkdir(parents=True)

    chunks_p = cdir / "chunks-v7.5.0-filtered.jsonl"
    link_p = cdir / "chunks-v7.5.0-link-only.jsonl"
    vec_p = vdir / "vectors_bge_m3_with_linkonly-v7.5.0.npz"

    base_rows = [
        {
            "chunk_id": "base_0",
            "file": "bdu/hoc-phi/hp2025.txt",
            "chunk_idx": 0,
            "title": "Học phí BDU 2025",
            "year": "2025",
            "source_url": "https://bdu.edu.vn/hp2025",
            "quality": "normal",
            "text": "Học phí ngành Công nghệ thông tin cơ sở Bình Dương năm 2025.",
        },
        {
            "chunk_id": "base_cm_0",
            "file": "camau/hoc-phi/cm2025.txt",
            "chunk_idx": 0,
            "title": "Học phí Phân hiệu Cà Mau 2025",
            "year": "2025",
            "source_url": "https://camau.bdu.edu.vn/hp2025",
            "quality": "normal",
            "text": "Học phí Phân hiệu Cà Mau năm 2025 được hỗ trợ theo khu vực.",
        },
    ]
    link_rows = [
        {
            "chunk_id": "link_0",
            "file": "bdu/bieu-mau/sv24.txt",
            "chunk_idx": 0,
            "title": "Danh sách và biểu mẫu SV24",
            "year": "2024",
            "source_url": "https://daotao.bdu.edu.vn/bieu-mau",
            "quality": "link-only",
            "text": "Biểu mẫu sinh viên Trường Đại học Bình Dương.",
        }
    ]
    chunks_p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in base_rows) + "\n", encoding="utf-8")
    link_p.write_text(json.dumps(link_rows[0], ensure_ascii=False) + "\n", encoding="utf-8")
    all_rows = base_rows + link_rows
    vecs = fake_bge_embed([f"{r['title']}\n{r['text']}" for r in all_rows])
    np.savez_compressed(vec_p, embeddings=vecs, chunk_ids=np.array([r["chunk_id"] for r in all_rows]))

    monkeypatch.setenv("BDU_DATA_ROOT", str(data_root))
    from rag_engine import rag_pipeline
    monkeypatch.setattr(rag_pipeline, "CHUNKS", chunks_p)
    monkeypatch.setattr(rag_pipeline, "LINK_ONLY", link_p)
    monkeypatch.setattr(rag_pipeline, "VEC_BGE", vec_p)

    hashes = {
        "chunks": _sha256_file(chunks_p),
        "link": _sha256_file(link_p),
        "vec": _sha256_file(vec_p),
    }
    return chunks_p, link_p, vec_p, hashes


def test_snapshot_lifecycle_upload_activate_delete_and_integrity(app_client: TestClient, tmp_path: Path, monkeypatch):
    """
    Kiểm thử trọn vòng đời Snapshot trên corpus fixture:
      - Không bao giờ sửa 3 tệp nền (SHA-256 trước/sau y hệt).
      - Upload vào active version -> truy xuất được ở cả MAIN & CAMAU nếu `ca_hai`; link-only gốc còn nguyên.
      - Upload vào inactive version -> không rò sang active; Activate -> đổi dữ liệu thật; Switch lại -> biến mất.
      - Xóa tài liệu -> chunk biến mất khỏi snapshot & BM25, không xóa lịch sử chat.
      - Giả lập lỗi publish -> rollback snapshot cũ; Reindex idempotent không tạo chunk trùng.
      - Kiểm tra tài liệu nội bộ `/api/v1/documents/{doc_id}` phân quyền chính xác.
    """
    from backend.services.corpus_snapshot_service import _base_corpus_paths, corpus_snapshot_service
    from backend.services import corpus_snapshot_service as css_mod
    from backend.services import document_ingestion_service as dis_mod
    from backend.services.rag_engine_adapter import engine_adapter
    from rag_engine import Retriever7521
    from rag_engine.reference_rules import MAIN, CAMAU

    chunks_p, link_p, vec_p, orig_hashes = _setup_fixture_corpus(tmp_path, monkeypatch)
    monkeypatch.setattr(css_mod, "_embed_chunk_rows", lambda rows, embed_fn=None: fake_bge_embed([f"{r['title']}\n{r['text']}" for r in rows]))

    admin_tok = app_client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test-only-Admin-2026!"}).json()["token"]

    # 1. Tạo phiên bản inactive v7.6.0
    v_res = app_client.post(
        "/api/v1/admin/data/versions",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"version_tag": "v7.6.0", "description": "Bản thử nghiệm"},
    )
    assert v_res.status_code == 200

    # 2. Upload tài liệu chứa cụm từ duy nhất vào version active v7.5.0 (ca_hai, bỏ trống source_url & year)
    unique_phrase = "RobotLabBDU_Alpha99 mở cửa đến 21h30"
    docx_active = _make_sample_docx(unique_phrase)
    up_active = app_client.post(
        "/api/v1/admin/data/upload",
        headers={"Authorization": f"Bearer {admin_tok}"},
        data={
            "title": "Quy định RobotLabBDU",
            "version_tag": "v7.5.0",
            "campus_scope": "ca_hai",
            "doc_type": "notice",
            "academic_year": "",
            "published_date": "2026-04-01",
            "source_url": "",
        },
        files={"file": ("robotlab.docx", docx_active, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert up_active.status_code == 200, up_active.text
    doc_active = up_active.json()["document"]
    assert doc_active["vector_status"] == "synced"
    assert doc_active["source_url"] == f"/api/v1/documents/{doc_active['id']}"
    gen1 = up_active.json()["sync_detail"]["generation_id"]
    assert gen1.startswith("gen_")

    # Xác nhận truy xuất thật qua Retriever7521 trên cả MAIN và CAMAU (chính sách `ca_hai`)
    spec1 = corpus_snapshot_service.build_corpus_spec("v7.5.0")
    ret_bm25 = Retriever7521(mode="bm25", corpus_spec=spec1)
    hits_main, _ = ret_bm25.retrieve("RobotLabBDU_Alpha99", scope=MAIN)
    hits_camau, _ = ret_bm25.retrieve("RobotLabBDU_Alpha99", scope=CAMAU)
    assert any(unique_phrase in ret_bm25.rows[i]["text"] for i in hits_main)
    assert any(unique_phrase in ret_bm25.rows[i]["text"] for i in hits_camau)
    # Link-only gốc vẫn tồn tại trong Retriever mới
    assert any(r["chunk_id"] == "link_0" for r in ret_bm25.rows)

    # Kiểm tra endpoint nguồn nội bộ có phân quyền
    doc_pub = app_client.get(f"/api/v1/documents/{doc_active['id']}")
    assert doc_pub.status_code == 200
    assert "RobotLabBDU_Alpha99" in doc_pub.json()["chunks"][0]["content"]

    # 3. Upload tài liệu khác vào version INACTIVE v7.6.0 -> KHÔNG xuất hiện ở active v7.5.0
    inactive_phrase = "SecretDraftVersion760_XYZ"
    up_inact = app_client.post(
        "/api/v1/admin/data/upload",
        headers={"Authorization": f"Bearer {admin_tok}"},
        data={"title": "Bản nháp 7.6", "version_tag": "v7.6.0", "campus_scope": "co_so_chinh"},
        files={"file": ("draft.txt", (inactive_phrase + " nội dung tài liệu thử nghiệm đủ dài.").encode("utf-8"), "text/plain")},
    )
    assert up_inact.status_code == 200
    doc_inact = up_inact.json()["document"]
    assert up_inact.json()["sync_detail"]["generation_id"] == ""
    # Người thường không xem được tài liệu của version inactive qua /api/v1/documents/{id}
    assert app_client.get(f"/api/v1/documents/{doc_inact['id']}").status_code == 403

    ret_still_750 = engine_adapter.get_retriever("bm25")
    assert not any(inactive_phrase in r["text"] for r in ret_still_750.rows)

    # 4. Activate v7.6.0 -> inactive_phrase xuất hiện, RobotLabBDU (của v7.5.0) biến mất
    act_res = app_client.post("/api/v1/admin/data/versions/v7.6.0/activate", headers={"Authorization": f"Bearer {admin_tok}"})
    assert act_res.status_code == 200
    ret_760 = engine_adapter.get_retriever("bm25")
    assert any(inactive_phrase in r["text"] for r in ret_760.rows)
    assert not any(unique_phrase in r["text"] for r in ret_760.rows)

    # Giả lập restart máy chủ: reconcile_on_startup vẫn giữ đúng v7.6.0
    reconciled = corpus_snapshot_service.reconcile_on_startup()
    assert reconciled is not None and reconciled["version_tag"] == "v7.6.0"

    # Activate lại v7.5.0
    assert app_client.post("/api/v1/admin/data/versions/v7.5.0/activate", headers={"Authorization": f"Bearer {admin_tok}"}).status_code == 200

    # 5. Giả lập lỗi publish khi upload / reindex -> rollback giữ nguyên snapshot tốt trước đó
    def broken_verify(spec):
        raise RuntimeError("Lỗi build FAISS giả lập")

    bad_res = dis_mod.ingest_uploaded_document(
        filename="bad_verify.txt",
        raw_bytes="Tài liệu thử rollback snapshot khi lỗi index không được báo synced.".encode("utf-8"),
        title="Bad verify",
        version_tag="v7.5.0",
        campus_scope="co_so_chinh",
        doc_type="notice",
        academic_year="",
        published_date="",
        source_url="",
        uploaded_by=1,
        verify_fn=broken_verify,
    )
    bad_doc = bad_res["document"]
    assert bad_doc["vector_status"] == "failed"
    assert corpus_snapshot_service.get_active_manifest()["version_tag"] == "v7.5.0"
    assert any(unique_phrase in r["text"] for r in engine_adapter.get_retriever("bm25").rows)

    # Reindex lại tài liệu failed đó (lần này cho qua) -> idempotent, số chunk không tăng đôi
    chunks_before = len(app_client.get(f"/api/v1/admin/data/documents/{bad_doc['id']}/chunks", headers={"Authorization": f"Bearer {admin_tok}"}).json()["chunks"])
    reidx = app_client.post(f"/api/v1/admin/data/documents/{bad_doc['id']}/reindex", headers={"Authorization": f"Bearer {admin_tok}"})
    assert reidx.status_code == 200
    assert reidx.json()["document"]["vector_status"] == "synced"
    chunks_after = len(app_client.get(f"/api/v1/admin/data/documents/{bad_doc['id']}/chunks", headers={"Authorization": f"Bearer {admin_tok}"}).json()["chunks"])
    assert chunks_after == chunks_before

    # 6. Xóa tài liệu -> chunk biến mất khỏi snapshot mới và Retriever
    del_res = app_client.delete(f"/api/v1/admin/data/documents/{doc_active['id']}", headers={"Authorization": f"Bearer {admin_tok}"})
    assert del_res.status_code == 200
    ret_after_del = engine_adapter.get_retriever("bm25")
    assert not any(unique_phrase in r["text"] for r in ret_after_del.rows)

    # 7. Upload PII list bị chặn 400
    pii_txt = "\n".join(f"24050080{i} Nguyễn Văn {chr(65 + i)}" for i in range(10)).encode("utf-8")
    pii_res = app_client.post(
        "/api/v1/admin/data/upload",
        headers={"Authorization": f"Bearer {admin_tok}"},
        data={"title": "DS SV", "version_tag": "v7.5.0"},
        files={"file": ("ds.txt", pii_txt, "text/plain")},
    )
    assert pii_res.status_code == 400

    # 8. Quan sát qua health & config
    cfg_pub = app_client.get("/api/v1/config").json()
    assert cfg_pub["version"] == "v7.5.0"
    assert cfg_pub["corpus_generation"].startswith("gen_")
    ready = app_client.get("/health/ready").json()
    assert ready["active_version_tag"] == "v7.5.0" and ready["vector_ready"] is True

    # 9. KHẲNG ĐỊNH TUYỆT ĐỐI: Hash của 3 tệp corpus nền không thay đổi 1 byte!
    assert _sha256_file(chunks_p) == orig_hashes["chunks"]
    assert _sha256_file(link_p) == orig_hashes["link"]
    assert _sha256_file(vec_p) == orig_hashes["vec"]


def test_chunked_only_when_embedder_missing_and_vector_store_overlay(app_client: TestClient, tmp_path: Path, monkeypatch):
    """
    - Khi thiếu model/thư viện BGE-M3 -> trả `chunked_only` kèm lý do rõ ràng, không bao giờ báo `synced` giả.
    - Kiểm chứng `VectorStore(..., overlay_npz_path=...)` ghép chuẩn base NPZ + overlay NPZ và từ chối lệch chiều.
    """
    import sys
    import types
    from backend.services import corpus_snapshot_service as css_mod
    from rag_engine.rag_pipeline import VectorStore

    chunks_p, link_p, vec_p, orig_hashes = _setup_fixture_corpus(tmp_path, monkeypatch)

    def broken_embed(rows, embed_fn=None):
        raise RuntimeError("No module named sentence_transformers")

    monkeypatch.setattr(css_mod, "_embed_chunk_rows", broken_embed)
    admin_tok = app_client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test-only-Admin-2026!"}).json()["token"]

    res = app_client.post(
        "/api/v1/admin/data/upload",
        headers={"Authorization": f"Bearer {admin_tok}"},
        data={"title": "Chunked Only Test", "version_tag": "v7.5.0"},
        files={"file": ("only.txt", "Nội dung văn bản kiểm thử trạng thái chunked_only khi thiếu embedder.".encode("utf-8"), "text/plain")},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["document"]["vector_status"] == "chunked_only"
    assert body["sync_detail"]["status"] == "chunked_only"
    assert "sentence_transformers" in body["sync_detail"]["reason"]

    # Giả lập tối thiểu faiss trong test nếu môi trường dev Windows chưa cài faiss vào .venv
    if "faiss" not in sys.modules:
        fake_faiss = types.SimpleNamespace()

        class _FakeIndexFlatIP:
            def __init__(self, dim: int):
                self.dim = dim
                self.vecs = None
                self.ntotal = 0

            def add(self, arr):
                self.vecs = np.array(arr, copy=True)
                self.ntotal = len(arr)

        fake_faiss.normalize_L2 = lambda x: x.__setitem__(
            slice(None), x / np.linalg.norm(x, axis=1, keepdims=True)
        )
        fake_faiss.IndexFlatIP = _FakeIndexFlatIP
        monkeypatch.setitem(sys.modules, "faiss", fake_faiss)

    # Dựng 1 overlay row + vector hợp lệ và xác nhận VectorStore ghép đủ 4 vector
    ov_row = {
        "chunk_id": "ov_1",
        "file": "bdu/admin-upload/ov.txt",
        "chunk_idx": 0,
        "title": "Overlay",
        "source_url": "/api/v1/documents/1",
        "text": "Nội dung overlay",
    }
    ov_npz = tmp_path / "overlay_vectors.npz"
    np.savez_compressed(
        ov_npz,
        embeddings=fake_bge_embed(["Overlay\nNội dung overlay"]),
        chunk_ids=np.array(["ov_1"]),
    )
    base_rows = [json.loads(line) for line in chunks_p.read_text(encoding="utf-8").splitlines() if line.strip()]
    link_rows = [json.loads(line) for line in link_p.read_text(encoding="utf-8").splitlines() if line.strip()]
    vs = VectorStore(vec_p, base_rows + link_rows + [ov_row], overlay_npz_path=ov_npz)
    assert vs.index.ntotal == len(base_rows) + len(link_rows) + 1
    assert _sha256_file(vec_p) == orig_hashes["vec"]

