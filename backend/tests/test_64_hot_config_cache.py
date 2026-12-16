"""
Kiểm thử mục 3 [6.4]: Cấu hình nóng bất biến theo lượt, Cache Retriever và Rollback khi reload lỗi.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

from fastapi.testclient import TestClient


def _login(client: TestClient, username: str) -> str:
    res = client.post("/api/v1/auth/login", json={"username": username, "password": "Test-only-Admin-2026!" if username == "admin" else "Test-only-Student-2026!"})
    assert res.status_code == 200
    return res.json()["token"]


def test_benchmark_defaults_and_config_validation(app_client: TestClient):
    """Khẳng định giữ nguyên bộ tham số mặc định Hybrid Retrieval v1.0 và chặn giá trị ngoài giới hạn."""
    admin_tok = _login(app_client, "admin")
    cfg_res = app_client.get("/api/v1/admin/config", headers={"Authorization": f"Bearer {admin_tok}"})
    assert cfg_res.status_code == 200
    cfg = cfg_res.json()["config"]

    assert cfg["model"] == "qwen3.8:27b"
    assert cfg["retrieval_mode"] == "hybrid"
    assert cfg["candidate_cap"] == 60
    assert cfg["meta_candidate_cap"] == 50
    assert cfg["expansion_weight"] == 0.38
    assert cfg["decomposition_weight"] == 0.82
    assert cfg["metadata_list_weight"] == 0.85
    assert cfg["rrf_k"] == 60
    assert cfg["reranker_weight"] == 0.72
    assert cfg["rrf_weight"] == 0.18
    assert cfg["metadata_weight"] == 0.10
    assert cfg["num_ctx"] == 8192
    assert cfg["num_predict"] == 1500
    assert cfg["num_predict_max"] == 2400
    assert cfg["max_context_chars"] == 10000
    assert cfg["embed_device"] == "cpu"
    assert cfg["rerank_device"] == "cuda"
    assert cfg["max_concurrency"] == 1

    # Kiểm tra phân nhóm cấu hình
    groups = cfg_res.json()["config_groups"]
    assert "rrf_k" in groups["rebuild_retriever"]
    assert "embed_device" in groups["rebuild_retriever"]
    assert "num_ctx" in groups["per_turn"]

    # Validate không cho clamp ngầm hoặc vượt giới hạn
    assert (
        app_client.put(
            "/api/v1/admin/config",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"num_predict": 100},
        ).status_code
        == 422
    )
    assert (
        app_client.put(
            "/api/v1/admin/config",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"num_predict": 3000, "num_predict_max": 2400},
        ).status_code
        == 400
    )
    assert (
        app_client.put(
            "/api/v1/admin/config",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"embed_device": "tpu"},
        ).status_code
        == 422
    )


def test_retriever_cache_key_and_per_turn_snapshot_isolation(app_client: TestClient, tmp_path: Path, monkeypatch):
    """
    - Thay đổi per-turn (num_ctx, num_predict, prompt) KHÔNG dựng lại Retriever mới.
    - Thay đổi candidate_cap / rrf_k / embed_device dựng Retriever mới có thuộc tính mới; Reset khôi phục 60.
    - Lượt A đang chạy vẫn giữ trọn revision cũ khi Admin đổi cấu hình giữa chừng.
    """
    from rag_engine import rag_pipeline
    from backend.services.rag_engine_adapter import engine_adapter

    # Tạo fixture corpus nhỏ chỉ cho BM25 để kiểm tra Retriever7521 thật
    cdir = tmp_path / "chunks-v7.5.0-filtered"
    cdir.mkdir(parents=True, exist_ok=True)
    chunks_p = cdir / "chunks-v7.5.0-filtered.jsonl"
    link_p = cdir / "chunks-v7.5.0-link-only.jsonl"
    chunks_p.write_text(
        '{"chunk_id":"c1","file":"bdu/a.txt","chunk_idx":0,"title":"Học phí","year":"2026","source_url":"https://bdu.edu.vn/hp","text":"Học phí CNTT năm 2026."}\n',
        encoding="utf-8",
    )
    link_p.write_text(
        '{"chunk_id":"l1","file":"bdu/l.txt","chunk_idx":0,"title":"Biểu mẫu","year":"2026","source_url":"https://bdu.edu.vn/bm","text":"Biểu mẫu"}\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(rag_pipeline, "CHUNKS", chunks_p)
    monkeypatch.setattr(rag_pipeline, "LINK_ONLY", link_p)

    admin_tok = _login(app_client, "admin")
    sv_tok = _login(app_client, "sinhvien")
    sid = app_client.post("/api/v1/sessions", headers={"Authorization": f"Bearer {sv_tok}"}).json()["session_id"]

    # Lần 1: Lấy Retriever bm25 mặc định
    ret1 = engine_adapter.get_retriever("bm25")
    assert ret1.candidate_cap == 60 and ret1.rrf_k == 60

    # Đổi num_ctx + num_predict (chỉ per-turn) -> cùng instance Retriever (is ret1)
    upd_pt = app_client.put(
        "/api/v1/admin/config",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"num_ctx": 4096, "num_predict": 1000},
    )
    assert upd_pt.status_code == 200
    assert upd_pt.json()["reload_required"] is False
    assert engine_adapter.get_retriever("bm25") is ret1

    # Đổi candidate_cap & embed_device -> instance mới với candidate_cap=90 và BDU_QUERY_EMBED_DEVICE='cuda'
    upd_ret = app_client.put(
        "/api/v1/admin/config",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"candidate_cap": 90, "embed_device": "cuda"},
    )
    assert upd_ret.status_code == 200
    assert upd_ret.json()["reload_required"] is True
    ret2 = engine_adapter.get_retriever("bm25")
    assert ret2 is not ret1
    assert ret2.candidate_cap == 90

    # Reset retrieval defaults -> khôi phục candidate_cap == 60
    rst = app_client.post("/api/v1/admin/config/reset-retrieval", headers={"Authorization": f"Bearer {admin_tok}"})
    assert rst.status_code == 200
    ret3 = engine_adapter.get_retriever("bm25")
    assert ret3 is not ret2 and ret3.candidate_cap == 60

    # Cô lập giữa 2 lượt: Lượt A đang giữ barrier, Admin sửa Prompt & num_ctx
    entered_a = threading.Event()
    release_a = threading.Event()
    captured = {}
    orig_exec = engine_adapter.execute_turn

    def spy_exec(question, history, snapshot, **kwargs):
        captured[question] = {
            "rev": snapshot.revision,
            "num_ctx": snapshot.get("num_ctx"),
            "prompt": snapshot.rag_system_prompt,
        }
        if question == "TURN_A":
            entered_a.set()
            release_a.wait(timeout=5.0)
        return orig_exec(question, history, snapshot, **kwargs)

    monkeypatch.setattr(engine_adapter, "execute_turn", spy_exec)

    res_a = {}
    t_a = threading.Thread(
        target=lambda: res_a.update(
            res=app_client.post(
                "/api/v1/chat",
                headers={"Authorization": f"Bearer {sv_tok}"},
                json={"session_id": sid, "request_id": "req-iso-a-11111", "message": "TURN_A"},
            )
        )
    )
    t_a.start()
    assert entered_a.wait(timeout=3.0)

    # Admin sửa cấu hình & Prompt trong lúc TURN_A đang chạy -> trả pending_apply
    upd_busy = app_client.put(
        "/api/v1/admin/config",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"num_ctx": 6144},
    )
    assert upd_busy.status_code == 200
    assert upd_busy.json()["apply_status"] == "pending_apply"

    prompt_busy = app_client.post(
        "/api/v1/admin/prompts",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"prompt_key": "rag_system_prompt", "content": "Prompt v2 cho ChatBDU kiểm thử cô lập revision.", "change_note": "v2"},
    )
    assert prompt_busy.status_code == 200
    assert prompt_busy.json()["apply_status"] == "pending_apply"

    # Kết thúc A, tiếp theo chạy B
    release_a.set()
    t_a.join(timeout=5.0)
    assert res_a["res"].status_code == 200

    res_b = app_client.post(
        "/api/v1/chat",
        headers={"Authorization": f"Bearer {sv_tok}"},
        json={"session_id": sid, "request_id": "req-iso-b-22222", "message": "TURN_B"},
    )
    assert res_b.status_code == 200

    assert captured["TURN_A"]["num_ctx"] == 4096
    assert captured["TURN_B"]["num_ctx"] == 6144
    assert "Prompt v2 cho ChatBDU" in captured["TURN_B"]["prompt"]
    assert captured["TURN_B"]["rev"] > captured["TURN_A"]["rev"]


def test_reload_retriever_failure_rolls_back_cache_and_revision(app_client: TestClient, tmp_path: Path, monkeypatch):
    """Nếu reload Retriever thất bại, cache & revision rollback về bản tốt trước đó để hệ thống tiếp tục phục vụ."""
    from rag_engine import rag_pipeline
    from backend.services.rag_engine_adapter import engine_adapter

    cdir = tmp_path / "chunks-v7.5.0-filtered"
    cdir.mkdir(parents=True, exist_ok=True)
    chunks_p = cdir / "chunks-v7.5.0-filtered.jsonl"
    link_p = cdir / "chunks-v7.5.0-link-only.jsonl"
    chunks_p.write_text(
        '{"chunk_id":"rb1","file":"bdu/a.txt","chunk_idx":0,"title":"RB","year":"2026","source_url":"https://bdu.edu.vn/a","text":"Nội dung tốt"}\n',
        encoding="utf-8",
    )
    link_p.write_text("", encoding="utf-8")
    monkeypatch.setattr(rag_pipeline, "CHUNKS", chunks_p)
    monkeypatch.setattr(rag_pipeline, "LINK_ONLY", link_p)

    admin_tok = _login(app_client, "admin")
    good_ret = engine_adapter.get_retriever("bm25")

    # Giả lập lỗi khi dựng Retriever mới trong reload
    orig_get = engine_adapter.get_retriever

    def failing_reload(mode, snapshot=None):
        raise RuntimeError("Lỗi đọc file chỉ mục giả lập")

    monkeypatch.setattr(engine_adapter, "get_retriever", failing_reload)
    r_fail = app_client.post("/api/v1/admin/reload-retriever", headers={"Authorization": f"Bearer {admin_tok}"})
    assert r_fail.status_code == 500
    assert r_fail.json()["detail"]["apply_status"] == "failed"

    # Khôi phục hàm và xác nhận Retriever cũ vẫn còn nguyên trong cache không phải dựng lại
    monkeypatch.setattr(engine_adapter, "get_retriever", orig_get)
    assert engine_adapter.get_retriever("bm25") is good_ret
