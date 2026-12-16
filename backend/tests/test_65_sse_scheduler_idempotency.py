"""
Kiểm thử mục 4 [6.5]: Vòng đời job GPU, hủy SSE/disconnect, hàng đợi và Idempotency nguyên tử.
"""
from __future__ import annotations

import json
import threading
import time

from fastapi.testclient import TestClient


def _login_sv(client: TestClient) -> str:
    res = client.post("/api/v1/auth/login", json={"username": "sinhvien", "password": "Test-only-Student-2026!"})
    assert res.status_code == 200
    return res.json()["token"]


def _make_turn(question: str) -> dict:
    return {
        "question": question,
        "answer": f"Trả lời cho: {question}",
        "sources": [("https://bdu.edu.vn/tb", "Thông báo BDU")],
        "evidence": [{"source": 1, "line_id": "1.1", "quote": "Trích dẫn mẫu từ thông báo."}],
        "status": "answer",
        "action": "direct",
        "method": "Mock barrier",
        "query": question,
        "extra_query": None,
        "prompt_ids": [],
        "detected_topic": "tuition",
        "detected_major": None,
        "campus_scope": "co_so_chinh",
        "duration": 0.05,
        "timing": {},
        "generation": {},
        "retrieval_trace": {},
        "context_trace": {},
        "mode": "hybrid",
        "model": "qwen3.8:27b",
        "timestamp": "2026-12-12T00:00:00+00:00",
        "configuration": "test",
        "new_topic": True,
    }


def test_sse_disconnect_does_not_leak_gpu_slot(app_client: TestClient, monkeypatch):
    """
    A đang chạy qua SSE (bị giữ bởi barrier), B đang chờ.
    Client A ngắt kết nối SSE -> B KHÔNG được phép vào engine trước khi worker A hoàn tất.
    Đo trực tiếp `max_actual_inflight == 1`.
    """
    from backend.services.rag_engine_adapter import engine_adapter

    tok = _login_sv(app_client)
    sid1 = app_client.post("/api/v1/sessions", headers={"Authorization": f"Bearer {tok}"}).json()["session_id"]
    sid2 = app_client.post("/api/v1/sessions", headers={"Authorization": f"Bearer {tok}"}).json()["session_id"]

    lock = threading.Lock()
    inflight = 0
    max_inflight = 0
    a_entered = threading.Event()
    a_release = threading.Event()
    b_entered = threading.Event()
    call_log: list[str] = []

    def barrier_exec(question, *args, **kwargs):
        nonlocal inflight, max_inflight
        with lock:
            inflight += 1
            max_inflight = max(max_inflight, inflight)
            call_log.append(f"start:{question}")
        try:
            if "CAU_A" in question:
                a_entered.set()
                a_release.wait(timeout=5.0)
            else:
                b_entered.set()
            return _make_turn(question)
        finally:
            with lock:
                inflight -= 1
                call_log.append(f"end:{question}")

    monkeypatch.setattr(engine_adapter, "execute_turn", barrier_exec)

    # Bắt đầu SSE A và đóng kết nối giữa chừng sau khi A vào engine
    def _run_sse_a_and_abort():
        with app_client.stream(
            "POST",
            "/api/v1/chat/stream",
            headers={"Authorization": f"Bearer {tok}"},
            json={"session_id": sid1, "request_id": "req-sse-a-11111", "message": "CAU_A"},
        ) as resp:
            assert resp.status_code == 200
            a_entered.wait(timeout=3.0)
            # Đóng generator ngay khi A đang giữ GPU!

    t_a = threading.Thread(target=_run_sse_a_and_abort)
    t_a.start()
    assert a_entered.wait(timeout=3.0)

    # Gửi request B vào hàng đợi khi A chưa xong
    b_res_box = {}

    def _run_b():
        b_res_box["res"] = app_client.post(
            "/api/v1/chat",
            headers={"Authorization": f"Bearer {tok}"},
            json={"session_id": sid2, "request_id": "req-sync-b-22222", "message": "CAU_B"},
        )

    t_b = threading.Thread(target=_run_b)
    t_b.start()
    t_a.join(timeout=3.0)  # Kết nối SSE của A đã đóng hoàn toàn

    # Chờ nhẹ 0.25s để xác nhận B KHÔNG lọt vào engine khi A vẫn đang bị block
    assert not b_entered.wait(timeout=0.25), f"B đã chạy trước khi A xong! log={call_log}"

    # Nhả barrier A -> B mới được chạy
    a_release.set()
    t_b.join(timeout=5.0)

    assert b_res_box["res"].status_code == 200
    assert max_inflight == 1
    assert call_log.index("end:CAU_A") < call_log.index("start:CAU_B")
    assert engine_adapter.active_requests == 0
    assert engine_adapter.queued_requests == 0

    # Vì A chỉ bị mất kết nối mạng (chưa bấm nút Hủy /cancel), retry cùng request_id trả lại kết quả A không chạy lại
    prev_len = len(call_log)
    retry_a = app_client.post(
        "/api/v1/chat",
        headers={"Authorization": f"Bearer {tok}"},
        json={"session_id": sid1, "request_id": "req-sse-a-11111", "message": "CAU_A"},
    )
    assert retry_a.status_code == 200
    assert len(call_log) == prev_len


def test_explicit_cancel_queued_and_running_policies(app_client: TestClient, monkeypatch):
    """
    - Hủy job đang chờ hàng đợi -> rút khỏi hàng đợi ngay, không gọi engine.
    - Hủy chủ động job đang chạy (`/chat/cancel`) -> giữ slot đến khi xong và KHÔNG lưu kết quả ma.
    """
    from backend.services.rag_engine_adapter import engine_adapter

    tok = _login_sv(app_client)
    sid1 = app_client.post("/api/v1/sessions", headers={"Authorization": f"Bearer {tok}"}).json()["session_id"]
    sid2 = app_client.post("/api/v1/sessions", headers={"Authorization": f"Bearer {tok}"}).json()["session_id"]

    a_entered = threading.Event()
    a_release = threading.Event()
    calls: list[str] = []

    def slow_exec(question, *args, **kwargs):
        calls.append(question)
        if "RUNNING_A" in question:
            a_entered.set()
            a_release.wait(timeout=5.0)
        return _make_turn(question)

    monkeypatch.setattr(engine_adapter, "execute_turn", slow_exec)

    res_a = {}
    t_a = threading.Thread(
        target=lambda: res_a.update(
            res=app_client.post(
                "/api/v1/chat",
                headers={"Authorization": f"Bearer {tok}"},
                json={"session_id": sid1, "request_id": "req-run-cancel-111", "message": "RUNNING_A"},
            )
        )
    )
    t_a.start()
    assert a_entered.wait(timeout=3.0)

    # B xếp hàng đợi sau A
    res_b = {}
    t_b = threading.Thread(
        target=lambda: res_b.update(
            res=app_client.post(
                "/api/v1/chat",
                headers={"Authorization": f"Bearer {tok}"},
                json={"session_id": sid2, "request_id": "req-queue-cancel-222", "message": "QUEUED_B"},
            )
        )
    )
    t_b.start()
    # Chờ B vào hàng đợi
    for _ in range(40):
        if engine_adapter.queued_requests >= 1:
            break
        time.sleep(0.02)
    assert engine_adapter.queued_requests == 1

    # Hủy B khi B đang queued -> rút ngay khỏi queue và không gọi engine
    c_b = app_client.post(
        "/api/v1/chat/cancel",
        headers={"Authorization": f"Bearer {tok}"},
        json={"session_id": sid2, "request_id": "req-queue-cancel-222"},
    )
    assert c_b.status_code == 200
    assert c_b.json()["status"] == "cancelled_queued"
    t_b.join(timeout=3.0)
    assert res_b["res"].status_code == 409
    assert engine_adapter.queued_requests == 0

    # Hủy chủ động A khi đang chạy -> nhận stop_requested_running, slot giữ đến khi nhả barrier
    c_a = app_client.post(
        "/api/v1/chat/cancel",
        headers={"Authorization": f"Bearer {tok}"},
        json={"session_id": sid1, "request_id": "req-run-cancel-111"},
    )
    assert c_a.status_code == 200
    assert c_a.json()["status"] == "stop_requested_running"
    assert engine_adapter.active_requests == 1

    a_release.set()
    t_a.join(timeout=5.0)
    assert engine_adapter.active_requests == 0
    assert calls == ["RUNNING_A"]

    # Chính sách hủy: job đã bấm Hủy không lưu câu trả lời ma vào lịch sử phiên
    hist = app_client.get(f"/api/v1/sessions/{sid1}/history", headers={"Authorization": f"Bearer {tok}"}).json()
    assert hist["count"] == 0


def test_atomic_idempotency_concurrent_and_payload_conflict(app_client: TestClient, monkeypatch):
    """Gửi trùng request_id đồng thời qua sync + SSE -> chỉ suy luận 1 lần; khác payload -> HTTP 409."""
    from backend.services.rag_engine_adapter import engine_adapter

    tok = _login_sv(app_client)
    sid = app_client.post("/api/v1/sessions", headers={"Authorization": f"Bearer {tok}"}).json()["session_id"]

    entered = threading.Event()
    release = threading.Event()
    exec_count = 0

    def single_exec(question, *args, **kwargs):
        nonlocal exec_count
        exec_count += 1
        entered.set()
        release.wait(timeout=5.0)
        return _make_turn(question)

    monkeypatch.setattr(engine_adapter, "execute_turn", single_exec)

    r_sync = {}
    r_sse = {}

    t1 = threading.Thread(
        target=lambda: r_sync.update(
            res=app_client.post(
                "/api/v1/chat",
                headers={"Authorization": f"Bearer {tok}"},
                json={"session_id": sid, "request_id": "req-idem-same-111", "message": "Cùng một câu"},
            )
        )
    )
    t1.start()
    assert entered.wait(timeout=3.0)

    # Gửi cùng request_id nhưng khác payload trong lúc đang chạy -> 409 Conflict
    conflict = app_client.post(
        "/api/v1/chat",
        headers={"Authorization": f"Bearer {tok}"},
        json={"session_id": sid, "request_id": "req-idem-same-111", "message": "Câu hỏi khác!"},
    )
    assert conflict.status_code == 409

    # Gửi cùng request_id & payload qua SSE khi job sync đang chạy -> ghép vào cùng job
    def _run_sse():
        with app_client.stream(
            "POST",
            "/api/v1/chat/stream",
            headers={"Authorization": f"Bearer {tok}"},
            json={"session_id": sid, "request_id": "req-idem-same-111", "message": "Cùng một câu"},
        ) as resp:
            assert resp.status_code == 200
            r_sse["body"] = "".join(resp.iter_text())

    t2 = threading.Thread(target=_run_sse)
    t2.start()
    time.sleep(0.1)
    release.set()
    t1.join(timeout=5.0)
    t2.join(timeout=5.0)

    assert r_sync["res"].status_code == 200
    assert exec_count == 1
    assert "event: result" in r_sse["body"]
    turn_sync = r_sync["res"].json()["turn_id"]
    # Sau khi hoàn thành, gửi payload khác với cùng request_id vẫn phải bị 409
    conflict_after = app_client.post(
        "/api/v1/chat/stream",
        headers={"Authorization": f"Bearer {tok}"},
        json={"session_id": sid, "request_id": "req-idem-same-111", "message": "Đổi nội dung!"},
    )
    assert conflict_after.status_code == 409
    assert turn_sync


def test_concurrency_change_deferred_when_busy_and_applied_when_idle(app_client: TestClient, monkeypatch):
    """Đổi max_concurrency lúc có job đang chạy trả pending_apply, không tạo pool song song, áp dụng khi rảnh."""
    from backend.services.rag_engine_adapter import engine_adapter

    admin_tok = app_client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test-only-Admin-2026!"}).json()["token"]
    tok = _login_sv(app_client)
    sid = app_client.post("/api/v1/sessions", headers={"Authorization": f"Bearer {tok}"}).json()["session_id"]

    entered = threading.Event()
    release = threading.Event()

    def wait_exec(question, *args, **kwargs):
        entered.set()
        release.wait(timeout=5.0)
        return _make_turn(question)

    monkeypatch.setattr(engine_adapter, "execute_turn", wait_exec)

    t = threading.Thread(
        target=lambda: app_client.post(
            "/api/v1/chat",
            headers={"Authorization": f"Bearer {tok}"},
            json={"session_id": sid, "request_id": "req-conc-11111", "message": "Đang bận"},
        )
    )
    t.start()
    assert entered.wait(timeout=3.0)

    upd = app_client.put(
        "/api/v1/admin/config",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"max_concurrency": 2},
    )
    assert upd.status_code == 200
    assert upd.json()["capacity_status"] == "pending_apply"
    assert engine_adapter.scheduler.capacity == 1

    release.set()
    t.join(timeout=5.0)
    assert engine_adapter.scheduler.capacity == 2
