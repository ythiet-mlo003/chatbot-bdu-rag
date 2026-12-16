"""
Kiểm thử tích hợp cho 6 mục nâng cấp ChatBDU v1.0-stable:
- 6 thông số LLM mới (`temperature_rag`, `temperature_social`, `presence_penalty`, `keep_alive`, `output_repair`, `history_turns`)
- Endpoint `POST /api/v1/admin/config/reset-llm` (khôi phục chuẩn, giữ nguyên `mock_mode`)
- Tác dụng thật xuống `rag_pipeline` (`call_ollama`) và `dialogue_planner` (`recent_context`, `chat_answer`)
- Ảnh đại diện nền trong suốt `/bdu-bot-avatar.png` và migration an toàn từ `/bdu-bot-avatar.jpg`
- Chuỗi tiến trình SSE chi tiết + trường `sources`/`evidence` trong `GET /api/v1/admin/logs` cho tab Mô phỏng luồng RAG.
"""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
from typing import Any, Dict, List

from fastapi.testclient import TestClient


def _login(client: TestClient, username: str) -> str:
    password = "Test-only-Admin-2026!" if username == "admin" else "Test-only-Student-2026!"
    res = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200
    return res.json()["token"]


class _FakeHttpResp(io.BytesIO):
    def __init__(self, payload: Dict[str, Any]):
        super().__init__(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        self.status = 200

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


def test_new_llm_params_defaults_validation_and_env_sync(app_client: TestClient):
    """Kiểm tra mặc định, kiểm soát biên Pydantic và đồng bộ env từ snapshot."""
    from backend.core.config_manager import config_manager

    admin_tok = _login(app_client, "admin")
    cfg = app_client.get("/api/v1/admin/config", headers={"Authorization": f"Bearer {admin_tok}"}).json()["config"]

    assert cfg["temperature_rag"] == 0.0
    assert cfg["temperature_social"] == 0.2
    assert cfg["presence_penalty"] == 0.0
    assert cfg["keep_alive"] == "10m"
    assert cfg["output_repair"] is True
    assert cfg["history_turns"] == 5

    # Từ chối giá trị vượt giới hạn hoặc sai định dạng
    for bad_payload in (
        {"temperature_rag": 1.5},
        {"temperature_social": -0.1},
        {"presence_penalty": 2.5},
        {"keep_alive": "invalid_dur"},
        {"history_turns": 0},
        {"history_turns": 11},
    ):
        r = app_client.put("/api/v1/admin/config", headers={"Authorization": f"Bearer {admin_tok}"}, json=bad_payload)
        assert r.status_code == 422

    # Cập nhật hợp lệ và kiểm tra đồng bộ sang biến môi trường của rag_engine
    upd = app_client.put(
        "/api/v1/admin/config",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={
            "temperature_rag": 0.15,
            "temperature_social": 0.45,
            "presence_penalty": 0.3,
            "keep_alive": "30m",
            "output_repair": False,
            "history_turns": 3,
        },
    )
    assert upd.status_code == 200
    snap = config_manager.build_snapshot()
    config_manager.apply_snapshot_to_process(snap)

    assert os.environ["BDU_RAG_TEMPERATURE"] == "0.15"
    assert os.environ["BDU_SOCIAL_TEMPERATURE"] == "0.45"
    assert os.environ["BDU_PRESENCE_PENALTY"] == "0.3"
    assert os.environ["BDU_RAG_KEEP_ALIVE"] == "30m"
    assert os.environ["BDU_OUTPUT_REPAIR"] == "0"
    assert os.environ["BDU_PLANNER_HISTORY_TURNS"] == "3"


def test_reset_llm_defaults_endpoint_and_mock_mode_preserved(app_client: TestClient, monkeypatch):
    """Kiểm tra `POST /api/v1/admin/config/reset-llm` khôi phục chuẩn nhưng không tắt `mock_mode`."""
    from backend.services.rag_engine_adapter import engine_adapter

    admin_tok = _login(app_client, "admin")
    sv_tok = _login(app_client, "sinhvien")

    assert app_client.post("/api/v1/admin/config/reset-llm", headers={"Authorization": f"Bearer {sv_tok}"}).status_code == 403

    # Thay đổi toàn bộ nhóm LLM/Model sang giá trị khác
    r_upd = app_client.put(
        "/api/v1/admin/config",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={
            "model": "gemma4:26b-a4b-it-qat",
            "ollama_url": "http://127.0.0.1:11435",
            "retrieval_mode": "bm25",
            "max_concurrency": 3,
            "num_ctx": 4096,
            "num_predict": 800,
            "num_predict_max": 1200,
            "max_context_chars": 6000,
            "embed_device": "cuda",
            "rerank_device": "cpu",
            "temperature_rag": 0.4,
            "temperature_social": 0.6,
            "presence_penalty": 0.5,
            "keep_alive": "5m",
            "output_repair": False,
            "history_turns": 8,
            "mock_mode": True,
        },
    )
    assert r_upd.status_code == 200

    r_reset = app_client.post("/api/v1/admin/config/reset-llm", headers={"Authorization": f"Bearer {admin_tok}"})
    assert r_reset.status_code == 200
    cfg = r_reset.json()["config"]

    assert cfg["mock_mode"] is True  # Không được tự tắt mock_mode
    assert cfg["model"] == "qwen3.8:27b"
    assert cfg["ollama_url"] == "http://127.0.0.1:11434"
    assert cfg["retrieval_mode"] == "hybrid"
    assert cfg["max_concurrency"] == 1
    assert cfg["num_ctx"] == 8192
    assert cfg["num_predict"] == 1500
    assert cfg["num_predict_max"] == 2400
    assert cfg["max_context_chars"] == 10000
    assert cfg["embed_device"] == "cpu"
    assert cfg["rerank_device"] == "cuda"
    assert cfg["temperature_rag"] == 0.0
    assert cfg["temperature_social"] == 0.2
    assert cfg["presence_penalty"] == 0.0
    assert cfg["keep_alive"] == "10m"
    assert cfg["output_repair"] is True
    assert cfg["history_turns"] == 5

    # Khi đang chạy thật (mock_mode=False) mà Ollama thiếu qwen3.8:27b -> báo 400 rõ ràng
    monkeypatch.setattr(
        engine_adapter,
        "check_ollama",
        staticmethod(lambda url: {"available": True, "models": ["gemma4:26b-a4b-it-qat"]}),
    )
    assert (
        app_client.put(
            "/api/v1/admin/config",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"mock_mode": False, "model": "gemma4:26b-a4b-it-qat"},
        ).status_code
        == 200
    )
    r_real_reset = app_client.post("/api/v1/admin/config/reset-llm", headers={"Authorization": f"Bearer {admin_tok}"})
    assert r_real_reset.status_code == 400
    assert "ollama pull qwen3.8:27b" in r_real_reset.json()["detail"]


def test_rag_engine_honors_llm_params_and_output_repair(monkeypatch):
    """Khẳng định 6 thông số mới tác động trực tiếp vào payload Ollama và `recent_context`."""
    from rag_engine import dialogue_planner, rag_pipeline

    captured: List[Dict[str, Any]] = []

    def _fake_urlopen(req, timeout=0):
        body = json.loads(req.data.decode("utf-8"))
        captured.append(body)
        # Trả JSON sai định dạng cố tình để kiểm tra nhánh output_repair
        return _FakeHttpResp(
            {
                "done_reason": "stop",
                "prompt_eval_count": 100,
                "eval_count": 20,
                "message": {"content": "{not-valid-json"},
            }
        )

    monkeypatch.setattr(rag_pipeline.urllib.request, "urlopen", _fake_urlopen)
    chunks = [
        {
            "n": 1,
            "title": "Học phí 2026",
            "file": "bdu/hp.txt",
            "chunk_idx": 0,
            "chunk_id": "bdu/hp.txt#0",
            "year": "2026",
            "source_url": "https://bdu.edu.vn/hp",
            "text": "Học phí năm học 2026 là 11.272.000 đồng mỗi học kỳ.",
        }
    ]

    # 1) output_repair=0 -> chỉ gọi LLM 1 lần duy nhất
    monkeypatch.setenv("BDU_RAG_TEMPERATURE", "0.35")
    monkeypatch.setenv("BDU_PRESENCE_PENALTY", "0.6")
    monkeypatch.setenv("BDU_RAG_KEEP_ALIVE", "30m")
    monkeypatch.setenv("BDU_OUTPUT_REPAIR", "0")

    captured.clear()
    selected, metrics = rag_pipeline.call_ollama("Học phí 2026 là bao nhiêu?", chunks, model="qwen3.8:27b")
    assert len(captured) == 1
    assert captured[0]["keep_alive"] == "30m"
    assert captured[0]["options"]["temperature"] == 0.35
    assert captured[0]["options"]["presence_penalty"] == 0.6
    assert metrics["rag_generation_calls"] == 1
    assert metrics["generation_retries"] == 0
    assert metrics["output_repair_enabled"] is False
    assert metrics["quality_review_calls"] == 0

    # 2) output_repair=1 -> chạy tối đa 2 lần (1 chính + 1 repair)
    monkeypatch.setenv("BDU_OUTPUT_REPAIR", "1")
    captured.clear()
    _, metrics2 = rag_pipeline.call_ollama("Học phí 2026 là bao nhiêu?", chunks, model="qwen3.8:27b")
    assert len(captured) == 2
    assert metrics2["rag_generation_calls"] == 2
    assert metrics2["generation_retries"] == 1
    assert metrics2["output_repair_enabled"] is True
    assert metrics2["quality_review_calls"] == 0

    # 3) recent_context tôn trọng BDU_PLANNER_HISTORY_TURNS
    monkeypatch.setenv("BDU_PLANNER_HISTORY_TURNS", "2")
    turns = [
        {"question": f"Câu {i}", "answer": f"Đáp {i}", "status": "answer", "new_topic": False}
        for i in range(6)
    ]
    hist = dialogue_planner.recent_context(turns)
    assert len(hist) == 2
    assert [h["user"] for h in hist] == ["Câu 4", "Câu 5"]

    # 4) chat_answer đọc temperature_social, presence_penalty và keep_alive
    monkeypatch.setenv("BDU_SOCIAL_TEMPERATURE", "0.55")
    monkeypatch.setenv("BDU_PRESENCE_PENALTY", "0.4")
    monkeypatch.setenv("BDU_RAG_KEEP_ALIVE", "5m")
    social_captured: List[Dict[str, Any]] = []

    def _fake_social_urlopen(req, timeout=0):
        body = json.loads(req.data.decode("utf-8"))
        social_captured.append(body)
        return _FakeHttpResp({"done_reason": "stop", "message": {"content": "Chào bạn!"}})

    monkeypatch.setattr(dialogue_planner, "urlopen", _fake_social_urlopen)
    dialogue_planner.chat_answer("general", "Viết giúp mình một đoạn ngắn", [], model="qwen3.8:27b")
    assert social_captured[0]["keep_alive"] == "5m"
    assert social_captured[0]["options"]["temperature"] == 0.55
    assert social_captured[0]["options"]["presence_penalty"] == 0.4


def test_avatar_png_default_and_legacy_jpg_migration(app_client: TestClient):
    """Đảm bảo avatar mặc định chuyển sang PNG nền trong suốt mà không đụng ảnh tùy chỉnh."""
    from backend.database.migrations import run_migrations
    from backend.database.sqlite_connection import db_session

    public_cfg = app_client.get("/api/v1/config").json()
    assert public_cfg["bot_avatar_url"] == "/bdu-bot-avatar.png"

    png_asset = Path(__file__).resolve().parents[2] / "frontend" / "public" / "bdu-bot-avatar.png"
    assert png_asset.is_file()
    assert png_asset.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

    # Giả lập DB cũ vẫn lưu /bdu-bot-avatar.jpg -> run_migrations() phải nâng cấp sang .png
    with db_session(write=True) as conn:
        conn.execute(
            "UPDATE system_configs SET config_value = ? WHERE config_key = 'bot_avatar_url'",
            (json.dumps("/bdu-bot-avatar.jpg"),),
        )
    run_migrations()
    assert app_client.get("/api/v1/config").json()["bot_avatar_url"] == "/bdu-bot-avatar.png"

    # Nếu Admin đã upload avatar PNG riêng (`data:image/png;base64,...`) -> KHÔNG bị ghi đè
    custom_data_url = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    admin_tok = _login(app_client, "admin")
    assert (
        app_client.put(
            "/api/v1/admin/config",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"bot_avatar_url": custom_data_url},
        ).status_code
        == 200
    )
    run_migrations()
    assert app_client.get("/api/v1/config").json()["bot_avatar_url"] == custom_data_url


def test_simulator_sse_stages_and_admin_logs_include_sources(app_client: TestClient):
    """Luồng SSE phát đủ chặng mô phỏng và GET /admin/logs trả kèm sources/evidence cho Replay."""
    admin_tok = _login(app_client, "admin")

    events: List[tuple[str, Dict[str, Any]]] = []
    with app_client.stream(
        "POST",
        "/api/v1/chat/stream",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"message": "Tân sinh viên K28 cần đóng những khoản học phí nào?", "request_id": "sim-e2e-req-001"},
    ) as resp:
        assert resp.status_code == 200
        cur_evt = ""
        for raw_line in resp.iter_lines():
            line = raw_line.decode("utf-8") if isinstance(raw_line, bytes) else raw_line
            if line.startswith("event:"):
                cur_evt = line[6:].strip()
            elif line.startswith("data:"):
                events.append((cur_evt, json.loads(line[5:].strip())))

    stages = [data.get("stage") for ev, data in events if ev == "stage"]
    for expected_stage in ("planning", "analyzing", "retrieving", "packing", "generating", "verifying"):
        assert expected_stage in stages

    result_ev = [data for ev, data in events if ev == "result"][-1]
    r_trace = result_ev["retrieval_details"]["retrieval_trace"]
    assert "rankings" in r_trace and "llm_params" in r_trace

    logs_res = app_client.get("/api/v1/admin/logs?limit=10", headers={"Authorization": f"Bearer {admin_tok}"})
    assert logs_res.status_code == 200
    logs = logs_res.json()["logs"]
    assert len(logs) >= 1
    first = logs[0]
    assert isinstance(first.get("sources"), list) and len(first["sources"]) >= 1
    assert isinstance(first.get("evidence"), list) and len(first["evidence"]) >= 1
