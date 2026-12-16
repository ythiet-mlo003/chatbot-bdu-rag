"""
Kiểm thử toàn diện cho ChatBDU v1.0-stable:
- Chốt đúng 2 model chính thức: Qwen 3.8 27B (`qwen3.8:27b`, mặc định) và Gemma 4 26B QAT (`gemma4:26b-a4b-it-qat`, phụ).
- Loại bỏ GPT-OSS (`gpt-oss:20b`) và nhánh `think="low"`; sinh viên không có quyền đổi cấu hình.
- Migration 1 lần sang Qwen 3.8 27B không ghi đè lựa chọn Gemma khi khởi động lại.
- Bảo toàn thương hiệu `ChatBDU` trên trang chủ/public config và trong lịch sử hội thoại.
"""
from __future__ import annotations

import contextlib
import io
import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient


def _login(client: TestClient, username: str) -> str:
    res = client.post(
        "/api/v1/auth/login",
        json={
            "username": username,
            "password": "Test-only-Admin-2026!" if username == "admin" else "Test-only-Student-2026!",
        },
    )
    assert res.status_code == 200
    return res.json()["token"]


class _FakeHttpResp(io.BytesIO):
    """Giả lập HTTP response của `urllib.request.urlopen`."""

    def __init__(self, payload: Dict[str, Any]):
        super().__init__(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        self.status = 200

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


def test_allowlist_two_models_and_reject_invalid_tags(app_client: TestClient):
    """
    - Admin chỉ thấy đúng 2 model theo thứ tự: Qwen 3.8 27B (mặc định) và Gemma 4 26B-A4B QAT (phụ).
    - Từ chối `gpt-oss:20b` và mọi tag ngoài allowlist; sinh viên bị chặn với 403.
    - Mock Mode trả `installed=None` để không giả báo model thật đã cài.
    """
    admin_tok = _login(app_client, "admin")
    sv_tok = _login(app_client, "sinhvien")

    cfg_res = app_client.get("/api/v1/admin/config", headers={"Authorization": f"Bearer {admin_tok}"})
    assert cfg_res.status_code == 200
    data = cfg_res.json()

    assert data["default_model"] == "qwen3.8:27b"
    assert data["config"]["model"] == "qwen3.8:27b"

    allowed = data["allowed_models"]
    assert [(m["tag"], m["think"], m["is_default"]) for m in allowed] == [
        ("qwen3.8:27b", False, True),
        ("gemma4:26b-a4b-it-qat", False, False),
    ]
    assert all(m["installed"] is None and m["mock_mode"] is True for m in allowed)

    for bad_tag in ("gpt-oss:20b", "gemma4:latest", "gemma4:12b", "qwen3.8:27b-q4_K_M", "llama3.1:8b"):
        r = app_client.put(
            "/api/v1/admin/config",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"model": bad_tag},
        )
        assert r.status_code in (400, 422)

    r_sv = app_client.put(
        "/api/v1/admin/config",
        headers={"Authorization": f"Bearer {sv_tok}"},
        json={"model": "gemma4:26b-a4b-it-qat"},
    )
    assert r_sv.status_code == 403

    after = app_client.get("/api/v1/admin/config", headers={"Authorization": f"Bearer {admin_tok}"}).json()
    assert after["config"]["model"] == "qwen3.8:27b"


def test_real_mode_ollama_tags_check_and_health_ready(app_client: TestClient, tmp_path: Path, monkeypatch):
    """
    - Ở chế độ chạy thật (`mock_mode=False`), nếu model chưa có trong `/api/tags`:
      từ chối kích hoạt với lỗi 400 kèm lệnh `ollama pull <tag>` và không fallback ngầm.
    - `/health/ready` ở chế độ thật chỉ ready khi có đủ 3 tệp dữ liệu nền cùng layout và model có trong `/api/tags`.
    - Mock Mode báo `readiness_mode="mock"` và `model_installed=None`.
    """
    from backend.services.rag_engine_adapter import engine_adapter

    cdir = tmp_path / "data" / "bdu-knowledge-v1"
    vdir = tmp_path / "data" / "bdu-vector-v1"
    cdir.mkdir(parents=True, exist_ok=True)
    vdir.mkdir(parents=True, exist_ok=True)
    (cdir / "chunks.jsonl").write_text('{"chunk_id":"c1","text":"ok"}\n', encoding="utf-8")
    (cdir / "chunks_link_only.jsonl").write_text("", encoding="utf-8")
    (vdir / "vectors_bge_m3.npz").write_bytes(b"npz-stub")

    r_mock_ready = app_client.get("/health/ready")
    assert r_mock_ready.status_code == 200
    assert r_mock_ready.json()["readiness_mode"] == "mock"
    assert r_mock_ready.json()["model_installed"] is None

    installed_state = {"models": ["qwen3.8:27b"]}
    monkeypatch.setattr(
        engine_adapter,
        "check_ollama",
        staticmethod(lambda url: {"available": True, "models": list(installed_state["models"])}),
    )

    admin_tok = _login(app_client, "admin")

    r_real = app_client.put(
        "/api/v1/admin/config",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"mock_mode": False, "model": "qwen3.8:27b"},
    )
    assert r_real.status_code == 200
    r_ready = app_client.get("/health/ready")
    assert r_ready.status_code == 200
    assert r_ready.json()["model"] == "qwen3.8:27b"
    assert r_ready.json()["model_installed"] is True
    assert r_ready.json()["data_layout"] == "v1"

    # Chọn gemma4:26b-a4b-it-qat khi chưa cài -> từ chối 400 + nhắc lệnh ollama pull + giữ qwen3.8:27b
    r_missing = app_client.put(
        "/api/v1/admin/config",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"model": "gemma4:26b-a4b-it-qat"},
    )
    assert r_missing.status_code == 400
    assert "ollama pull gemma4:26b-a4b-it-qat" in r_missing.json()["detail"]

    pub = app_client.get("/api/v1/config").json()
    assert pub["model"] == "qwen3.8:27b"

    # Nếu qwen3.8:27b bị thiếu trên Ollama khi đang ở real mode -> /health/ready trả 503 (không tự fallback Gemma)
    installed_state["models"] = ["gemma4:26b-a4b-it-qat"]
    r_not_ready = app_client.get("/health/ready")
    assert r_not_ready.status_code == 503
    detail = r_not_ready.json()["detail"]
    assert detail["status"] == "not_ready"
    assert detail["model"] == "qwen3.8:27b"
    assert detail["model_installed"] is False
    assert detail["model_pull_command"] == "ollama pull qwen3.8:27b"


def test_one_time_migration_and_preserve_admin_choice_on_restart(isolated_env, monkeypatch):
    """
    - Tạo DB cũ có `model="gemma4:26b-a4b-it-qat"` (từng chạy migration Gemma), prompt cũ và lịch sử chat.
    - Chạy `run_migrations()` -> tự backup, chuyển 1 lần sang `qwen3.8:27b` và prompt v1.0-stable.
    - Sau khi Admin chủ động đổi sang `gemma4:26b-a4b-it-qat`, gọi lại `run_migrations()` (restart)
      -> giữ nguyên `gemma4:26b-a4b-it-qat`, không ép quay lại Qwen.
    """
    from backend.database.migrations import DDL_PATH, MIGRATION_DEFAULT_MODEL_KEY, run_migrations
    from backend.main import create_app

    db_path: Path = isolated_env["db_path"]
    ddl = DDL_PATH.read_text(encoding="utf-8")
    now = "2026-12-13T10:00:00+00:00"

    with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
        conn.executescript(ddl)
        conn.execute(
            "INSERT INTO schema_migrations (migration_key, applied_at, details_json) VALUES (?, ?, '{}')",
            (MIGRATION_DEFAULT_MODEL_KEY, now),
        )
        conn.execute(
            "INSERT INTO system_configs (config_key, config_value, value_type, config_group, updated_at) VALUES (?, ?, 'string', 'llm', ?)",
            ("model", json.dumps("gemma4:26b-a4b-it-qat"), now),
        )
        conn.execute(
            "INSERT INTO system_configs (config_key, config_value, value_type, config_group, updated_at) VALUES (?, ?, 'bool', 'runtime', ?)",
            ("mock_mode", "true", now),
        )
        conn.execute(
            "INSERT INTO system_configs (config_key, config_value, value_type, config_group, updated_at) VALUES (?, ?, 'string', 'ui', ?)",
            ("chatbot_title", json.dumps("BDUChat"), now),
        )
        conn.execute(
            "INSERT INTO prompt_templates (prompt_key, version_no, content, change_note, is_active, updated_by, created_at) VALUES ('rag_system_prompt', 1, ?, 'v1 cũ', 1, NULL, ?)",
            ("Bạn là BDUChat — Trợ lý sinh viên Trường Đại học Bình Dương. Quy tắc cũ.", now),
        )
        conn.execute(
            "INSERT INTO prompt_templates (prompt_key, version_no, content, change_note, is_active, updated_by, created_at) VALUES ('dialogue_planner', 1, ?, 'v1 cũ', 1, NULL, ?)",
            ("Bạn là BDUChat — Trợ lý sinh viên Trường Đại học Bình Dương, lập kế hoạch.", now),
        )
        conn.execute(
            "INSERT INTO chat_sessions (session_id, user_id, guest_id, title, is_pinned, default_campus_scope, created_at, updated_at) VALUES ('sess-legacy-1234', NULL, 'guest-1', 'Phiên cũ', 0, '', ?, ?)",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO chat_turns (
                turn_id, session_id, request_id, turn_index, question, answer, status,
                action, method, new_topic, retrieval_mode, model_name, duration_sec, raw_turn_json, created_at
            ) VALUES ('turn-old-1', 'sess-legacy-1234', 'req-old-1', 1, 'Bạn là ai?', 'Mình là ChatBDU.', 'identity',
                      'identity', 'Giới thiệu', 1, 'hybrid', 'gpt-oss:20b', 0.2, '{}', ?)
            """,
            (now,),
        )
        conn.commit()

    monkeypatch.delenv("BDU_MODEL", raising=False)
    app = create_app()
    with TestClient(app) as client:
        backups = list((db_path.parent / "backups").glob("auto_pre_migration_*.sqlite3"))
        assert len(backups) == 1

        pub = client.get("/api/v1/config").json()
        assert pub["model"] == "qwen3.8:27b"
        assert pub["chatbot_title"] == "ChatBDU"

        admin_tok = _login(client, "admin")
        cfg_data = client.get("/api/v1/admin/config", headers={"Authorization": f"Bearer {admin_tok}"}).json()
        assert "ChatBDU" in cfg_data["active_prompts"]["rag_system_prompt"]
        assert "BDUChat" not in cfg_data["active_prompts"]["rag_system_prompt"]
        assert "evidence_ids" in cfg_data["active_prompts"]["rag_system_prompt"]

        # Admin chủ động chọn gemma4:26b-a4b-it-qat
        upd = client.put(
            "/api/v1/admin/config",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"model": "gemma4:26b-a4b-it-qat"},
        )
        assert upd.status_code == 200
        assert upd.json()["config"]["model"] == "gemma4:26b-a4b-it-qat"

    # Mô phỏng restart ứng dụng -> migration KHÔNG được đặt lại Qwen
    run_migrations()
    with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
        conn.row_factory = sqlite3.Row
        model_val = json.loads(
            conn.execute("SELECT config_value FROM system_configs WHERE config_key = 'model'").fetchone()["config_value"]
        )
        assert model_val == "gemma4:26b-a4b-it-qat"

        old_turn = conn.execute("SELECT model_name FROM chat_turns WHERE turn_id = 'turn-old-1'").fetchone()
        assert old_turn["model_name"] == "gpt-oss:20b"  # Không sửa lịch sử cũ


def test_real_mode_migration_keeps_running_gemma_when_qwen_not_pulled(isolated_env, monkeypatch):
    """Khi chạy thật mà Qwen chưa cài nhưng gemma4:26b-a4b-it-qat đang chạy tốt -> giữ tạm Gemma và cảnh báo rõ."""
    from backend.database.migrations import DDL_PATH, get_pending_model_migration_notice, run_migrations
    from backend.database.repositories import admin_repository
    from backend.services.rag_engine_adapter import RagEngineAdapter

    db_path: Path = isolated_env["db_path"]
    ddl = DDL_PATH.read_text(encoding="utf-8")
    now = "2026-12-13T10:00:00+00:00"
    with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
        conn.executescript(ddl)
        conn.execute(
            "INSERT INTO system_configs (config_key, config_value, value_type, config_group, updated_at) VALUES ('mock_mode', 'false', 'bool', 'runtime', ?)",
            (now,),
        )
        conn.execute(
            "INSERT INTO system_configs (config_key, config_value, value_type, config_group, updated_at) VALUES ('model', ?, 'string', 'llm', ?)",
            (json.dumps("gemma4:26b-a4b-it-qat"), now),
        )
        conn.execute(
            "INSERT INTO system_configs (config_key, config_value, value_type, config_group, updated_at) VALUES ('chatbot_title', ?, 'string', 'ui', ?)",
            (json.dumps("Tên Riêng Đã Tùy Chỉnh"), now),
        )
        conn.commit()

    monkeypatch.setenv("BDU_MOCK_MODE", "0")
    monkeypatch.delenv("BDU_MODEL", raising=False)
    monkeypatch.setattr(
        RagEngineAdapter,
        "check_ollama",
        staticmethod(lambda url: {"available": True, "models": ["gemma4:26b-a4b-it-qat"]}),
    )

    run_migrations()
    cfg = admin_repository.get_all_configs()
    assert cfg["model"] == "gemma4:26b-a4b-it-qat"
    assert cfg["chatbot_title"] == "Tên Riêng Đã Tùy Chỉnh"
    notice = get_pending_model_migration_notice(cfg, {"available": True, "models": ["gemma4:26b-a4b-it-qat"]})
    assert notice is not None and "ollama pull qwen3.8:27b" in notice


def test_ollama_payload_think_false_and_no_reviewer(monkeypatch):
    """
    - Xác nhận payload `/api/chat` cho cả `qwen3.8:27b` và `gemma4:26b-a4b-it-qat` luôn gửi `think=False`.
    - `ollama_think_option(...)` không còn trả `"low"`.
    - Q24 (`partial` với `evidence_ids=[]`) vẫn bị `call_ollama` từ chối an toàn.
    """
    from rag_engine import dialogue_planner, model_compat, rag_pipeline

    assert model_compat.ollama_think_option("gpt-oss:20b") is False

    sent_payloads: List[Dict[str, Any]] = []
    next_responses: List[Dict[str, Any]] = []

    def fake_urlopen(req, timeout=90):
        sent_payloads.append(json.loads(req.data.decode("utf-8")))
        return _FakeHttpResp(next_responses.pop(0))

    monkeypatch.setattr(dialogue_planner, "urlopen", fake_urlopen)
    monkeypatch.setattr(rag_pipeline.urllib.request, "urlopen", fake_urlopen)

    chunks = [
        {
            "n": 1,
            "chunk_id": "c1",
            "title": "Thông báo học phí BDU",
            "year": "2026",
            "campus": "Cơ sở chính Bình Dương",
            "source_url": "https://bdu.edu.vn/hp",
            "text": "Học phí ngành CNTT năm 2026 là 15 triệu đồng mỗi học kỳ.",
        }
    ]

    for model_tag in ("qwen3.8:27b", "gemma4:26b-a4b-it-qat"):
        sent_payloads.clear()
        next_responses[:] = [
            {
                "done_reason": "stop",
                "message": {"content": json.dumps({"action": "direct", "text": "Học phí CNTT 2026?"})},
            },
            {
                "done_reason": "stop",
                "message": {"content": "Mình là ChatBDU, mình có thể giải thích khái niệm này."},
            },
            {"done_reason": "length", "message": {"content": "{"}},
            {
                "done_reason": "stop",
                "eval_count": 42,
                "prompt_eval_count": 200,
                "eval_duration": 1_000_000_000,
                "message": {
                    "content": json.dumps(
                        {
                            "status": "answer",
                            "evidence_ids": ["1.1"],
                            "answer": "Học phí ngành CNTT năm 2026 là 15 triệu đồng mỗi học kỳ.",
                        }
                    ),
                },
            },
        ]

        dec = dialogue_planner.ollama_plan("Học phí CNTT?", [], model_tag)
        assert dec.method == "LLM diễn giải"

        ans_general, _ = dialogue_planner.chat_answer("general", "Giải thích tín chỉ là gì?", [], model_tag)
        assert "ChatBDU" in ans_general

        reply, metrics = rag_pipeline.call_ollama("Học phí CNTT 2026?", chunks, model=model_tag)
        assert reply["status"] == "answer"
        assert metrics["generation_retries"] == 1
        assert metrics["quality_review_calls"] == 0
        assert metrics["rag_generation_calls"] == 2
        assert all(p["model"] == model_tag and p["think"] is False for p in sent_payloads)

    next_responses[:] = [
        {
            "done_reason": "stop",
            "message": {
                "content": json.dumps({"status": "partial", "evidence_ids": [], "answer": "Đoán không dẫn nguồn."})
            },
        },
        {
            "done_reason": "stop",
            "message": {
                "content": json.dumps({"status": "partial", "evidence_ids": [], "answer": "Đoán không dẫn nguồn."})
            },
        },
    ]
    reply_bad, m_bad = rag_pipeline.call_ollama("Câu hỏi Q24", chunks, model="qwen3.8:27b")
    assert reply_bad["status"] == "refuse" and m_bad["recovery_failed"] is True


def test_busy_gpu_model_switch_is_turn_boundary_safe(app_client: TestClient, monkeypatch):
    """Đổi model trong lúc lượt A đang chạy -> pending_apply; A dùng Qwen, B dùng Gemma, max_inflight == 1."""
    from backend.services.rag_engine_adapter import engine_adapter

    admin_tok = _login(app_client, "admin")
    sv_tok = _login(app_client, "sinhvien")
    sid = app_client.post("/api/v1/sessions", headers={"Authorization": f"Bearer {sv_tok}"}).json()["session_id"]

    lock = threading.Lock()
    inflight = 0
    max_inflight = 0
    a_entered = threading.Event()
    a_release = threading.Event()
    observed: Dict[str, str] = {}
    orig_exec = engine_adapter.execute_turn

    def spy_exec(question, history, snapshot, **kwargs):
        nonlocal inflight, max_inflight
        with lock:
            inflight += 1
            max_inflight = max(max_inflight, inflight)
        try:
            observed[question] = str(snapshot.get("model"))
            if question == "TURN_A":
                a_entered.set()
                a_release.wait(timeout=5.0)
            return orig_exec(question, history, snapshot, **kwargs)
        finally:
            with lock:
                inflight -= 1

    monkeypatch.setattr(engine_adapter, "execute_turn", spy_exec)

    res_a: Dict[str, Any] = {}
    t_a = threading.Thread(
        target=lambda: res_a.update(
            res=app_client.post(
                "/api/v1/chat",
                headers={"Authorization": f"Bearer {sv_tok}"},
                json={"session_id": sid, "request_id": "req-model-sw-a1", "message": "TURN_A"},
            )
        )
    )
    t_a.start()
    assert a_entered.wait(timeout=3.0)

    upd = app_client.put(
        "/api/v1/admin/config",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"model": "gemma4:26b-a4b-it-qat"},
    )
    assert upd.status_code == 200
    assert upd.json()["apply_status"] == "pending_apply"

    a_release.set()
    t_a.join(timeout=5.0)
    assert res_a["res"].status_code == 200

    res_b = app_client.post(
        "/api/v1/chat",
        headers={"Authorization": f"Bearer {sv_tok}"},
        json={"session_id": sid, "request_id": "req-model-sw-b1", "message": "TURN_B"},
    )
    assert res_b.status_code == 200

    assert observed["TURN_A"] == "qwen3.8:27b"
    assert observed["TURN_B"] == "gemma4:26b-a4b-it-qat"
    assert max_inflight == 1


def test_smoke_each_model_and_brand_consistency(app_client: TestClient):
    """
    Smoke test trên cả 2 model chính thức (trong Mock Mode):
    - Chọn từng model, kiểm tra /api/v1/config khớp lựa chọn và chatbot_title == 'ChatBDU'.
    - Chạy 1 câu hỏi có nguồn, 1 câu nối tiếp và 1 câu chào/tự giới thiệu.
    """
    admin_tok = _login(app_client, "admin")
    sv_tok = _login(app_client, "sinhvien")

    for idx, model_tag in enumerate(("qwen3.8:27b", "gemma4:26b-a4b-it-qat"), 1):
        r_upd = app_client.put(
            "/api/v1/admin/config",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"model": model_tag},
        )
        assert r_upd.status_code == 200
        pub = app_client.get("/api/v1/config").json()
        assert pub["model"] == model_tag
        assert pub["chatbot_title"] == "ChatBDU"

        sid = app_client.post("/api/v1/sessions", headers={"Authorization": f"Bearer {sv_tok}"}).json()["session_id"]

        r_intro = app_client.post(
            "/api/v1/chat",
            headers={"Authorization": f"Bearer {sv_tok}"},
            json={"session_id": sid, "request_id": f"req-intro-m{idx}-001", "message": "Bạn là ai?"},
        )
        assert r_intro.status_code == 200
        assert "ChatBDU" in r_intro.json()["answer"] and "BDUChat" not in r_intro.json()["answer"]

        r_src = app_client.post(
            "/api/v1/chat",
            headers={"Authorization": f"Bearer {sv_tok}"},
            json={
                "session_id": sid,
                "request_id": f"req-src-m{idx}-002",
                "message": "Chính sách học phí đại học chính quy năm 2026 của BDU?",
            },
        )
        assert r_src.status_code == 200
        assert len(r_src.json()["sources"]) >= 1

        r_follow = app_client.post(
            "/api/v1/chat",
            headers={"Authorization": f"Bearer {sv_tok}"},
            json={
                "session_id": sid,
                "request_id": f"req-fol-m{idx}-003",
                "message": "Còn ở Phân hiệu Cà Mau thì sao?",
            },
        )
        assert r_follow.status_code == 200
        assert r_follow.json()["campus_scope"] == "ca_mau"

        logs = app_client.get("/api/v1/admin/logs?limit=20", headers={"Authorization": f"Bearer {admin_tok}"}).json()["logs"]
        sess_logs = [lg for lg in logs if lg["session_id"] == sid]
        assert len(sess_logs) == 3
        assert all(model_tag in lg["model"] for lg in sess_logs)
