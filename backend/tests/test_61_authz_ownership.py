"""
Kiểm thử mục 1 [6.1]: Phân quyền, quyền sở hữu phiên hội thoại, guest credential & chống IDOR/BOLA.
"""
from __future__ import annotations

import threading
import time

from fastapi.testclient import TestClient


def _login(client: TestClient, username: str, password: str = "") -> tuple[str, dict]:
    res = client.post("/api/v1/auth/login", json={"username": username, "password": password or ("Test-only-Admin-2026!" if username == "admin" else "Test-only-Student-2026!")})
    assert res.status_code == 200, res.text
    data = res.json()
    return data["token"], data["user"]


def _create_student_and_login(client: TestClient, admin_token: str, username: str) -> tuple[str, dict]:
    r = client.post(
        "/api/v1/admin/users",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "username": username,
            "email": f"{username}@student.bdu.edu.vn",
            "display_name": f"SV {username}",
            "password": "Test-only-Student-2026!",
            "role": "student",
        },
    )
    assert r.status_code == 200, r.text
    return _login(client, username)


def test_user_isolation_across_all_chat_and_feedback_endpoints(app_client: TestClient):
    """Tài khoản A tạo phiên + hỏi đáp; tài khoản B, Admin khác và ẩn danh đều bị từ chối ở mọi thao tác."""
    admin_tok, _ = _login(app_client, "admin")
    tok_a, _ = _login(app_client, "sinhvien")
    tok_b, _ = _create_student_and_login(app_client, admin_tok, "sv_isolation_b")

    sess_res = app_client.post("/api/v1/sessions", headers={"Authorization": f"Bearer {tok_a}"})
    assert sess_res.status_code == 200
    sid = sess_res.json()["session_id"]

    # Gửi câu hỏi hợp lệ từ chủ phiên A
    chat_res = app_client.post(
        "/api/v1/chat",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"session_id": sid, "request_id": "req-owner-a-11111", "message": "Học phí CNTT?"},
    )
    assert chat_res.status_code == 200
    turn_id = chat_res.json()["turn_id"]

    # Retry hợp lệ cùng chủ thể A vẫn trả kết quả cũ không chạy lại
    retry_res = app_client.post(
        "/api/v1/chat",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"session_id": sid, "request_id": "req-owner-a-11111", "message": "Học phí CNTT?"},
    )
    assert retry_res.status_code == 200
    assert retry_res.json()["turn_id"] == turn_id

    # Tài khoản B (và Admin không phải chủ phiên) phải bị từ chối 403 trên mọi thao tác
    for bad_tok in (tok_b, admin_tok):
        hdr = {"Authorization": f"Bearer {bad_tok}"}
        assert app_client.get(f"/api/v1/sessions/{sid}/history", headers=hdr).status_code == 403
        assert app_client.patch(f"/api/v1/sessions/{sid}", headers=hdr, json={"title": "Hack"}).status_code == 403
        assert app_client.delete(f"/api/v1/sessions/{sid}/history", headers=hdr).status_code == 403
        assert app_client.delete(f"/api/v1/sessions/{sid}", headers=hdr).status_code == 403
        assert (
            app_client.post(
                "/api/v1/chat",
                headers=hdr,
                json={"session_id": sid, "request_id": "req-owner-a-11111", "message": "Học phí CNTT?"},
            ).status_code
            == 403
        )
        assert (
            app_client.post(
                "/api/v1/chat/stream",
                headers=hdr,
                json={"session_id": sid, "request_id": "req-owner-a-11111", "message": "Học phí CNTT?"},
            ).status_code
            == 403
        )
        assert (
            app_client.post(
                "/api/v1/feedback",
                headers=hdr,
                json={"turn_id": turn_id, "question": "fake", "answer": "fake", "rating": "down"},
            ).status_code
            == 403
        )

    # Ẩn danh phải nhận 401
    assert app_client.get(f"/api/v1/sessions/{sid}/history").status_code == 401
    assert app_client.delete(f"/api/v1/sessions/{sid}").status_code == 401
    assert (
        app_client.post(
            "/api/v1/chat",
            json={"session_id": sid, "request_id": "req-owner-a-11111", "message": "Học phí CNTT?"},
        ).status_code
        == 401
    )
    assert (
        app_client.post(
            "/api/v1/feedback",
            json={"turn_id": turn_id, "question": "fake", "answer": "fake", "rating": "down"},
        ).status_code
        == 401
    )

    # Chủ phiên A gửi feedback gắn turn_id thành công và dùng question/answer xác thực trong DB
    ok_fb = app_client.post(
        "/api/v1/feedback",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"turn_id": turn_id, "question": "Tampered", "answer": "Tampered", "rating": "up"},
    )
    assert ok_fb.status_code == 200
    # Feedback độc lập không có turn_id vẫn hoạt động
    standalone_fb = app_client.post(
        "/api/v1/feedback",
        json={"turn_id": None, "question": "Hỏi chung", "answer": "Đáp chung", "rating": "up"},
    )
    assert standalone_fb.status_code == 200


def test_invalid_or_revoked_tokens_never_downgrade_to_guest(app_client: TestClient, monkeypatch):
    """Token sai/đã thu hồi hoặc guest cookie giả phải nhận HTTP 401 ngay, không gọi engine hay ghi DB."""
    called = False

    def spy_execute(*args, **kwargs):
        nonlocal called
        called = True
        return {}

    from backend.services.rag_engine_adapter import engine_adapter

    monkeypatch.setattr(engine_adapter, "execute_turn", spy_execute)

    res_bad = app_client.post(
        "/api/v1/chat",
        headers={"Authorization": "Bearer wrong-token-12345"},
        json={"message": "Xin chào", "request_id": "req-invalid-11111"},
    )
    assert res_bad.status_code == 401

    res_bad_guest = app_client.post(
        "/api/v1/chat",
        headers={"X-Guest-Token": "forged-guest-cookie"},
        json={"message": "Xin chào", "request_id": "req-invalid-22222"},
    )
    assert res_bad_guest.status_code == 401
    assert called is False

    # Token sau khi logout cũng phải bị từ chối 401
    tok, _ = _login(app_client, "sinhvien")
    assert app_client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {tok}"}).status_code == 200
    assert (
        app_client.post(
            "/api/v1/chat",
            headers={"Authorization": f"Bearer {tok}"},
            json={"message": "Xin chào", "request_id": "req-invalid-33333"},
        ).status_code
        == 401
    )
    assert called is False


def test_guest_credentials_isolation_and_atomic_claim(app_client: TestClient):
    """Hai khách G1 và G2 độc lập qua cookie HttpOnly; G1 claim vào tài khoản và thu hồi credential cũ."""
    app = app_client.app
    with TestClient(app) as g1, TestClient(app) as g2:
        r1 = g1.post("/api/v1/sessions")
        assert r1.status_code == 200
        assert "bdu_guest_token" in r1.cookies
        g1_sid = r1.json()["session_id"]

        c1 = g1.post(
            "/api/v1/chat",
            json={"session_id": g1_sid, "request_id": "req-guest-11111", "message": "Điểm chuẩn?"},
        )
        assert c1.status_code == 200

        # Khách G1 đổi tên & xem lịch sử thành công
        assert g1.patch(f"/api/v1/sessions/{g1_sid}", json={"title": "Phiên của G1"}).status_code == 200
        assert g1.get(f"/api/v1/sessions/{g1_sid}/history").status_code == 200

        # Khách G2 tự tạo phiên riêng, rồi thử truy cập phiên G1 -> bị từ chối 403
        assert g2.post("/api/v1/sessions").status_code == 200
        assert g2.get(f"/api/v1/sessions/{g1_sid}/history").status_code == 403
        assert g2.delete(f"/api/v1/sessions/{g1_sid}").status_code == 403

        # Đăng nhập tài khoản khác để kiểm chứng claim-guest nguyên tử
        admin_tok, _ = _login(app_client, "admin")
        tok_sv, _ = _create_student_and_login(app_client, admin_tok, "sv_claimer")

        claim_res = g1.post(
            "/api/v1/sessions/claim-guest",
            headers={"Authorization": f"Bearer {tok_sv}"},
        )
        assert claim_res.status_code == 200
        assert claim_res.json()["claimed_sessions"] == 1

        # Sau khi claim, tài khoản mới xem được phiên vừa gộp
        assert (
            app_client.get(
                f"/api/v1/sessions/{g1_sid}/history",
                headers={"Authorization": f"Bearer {tok_sv}"},
            ).status_code
            == 200
        )


def test_legacy_unowned_session_rejected_and_delete_race_prevents_recreation(app_client: TestClient, monkeypatch):
    """Phiên cũ không có chủ bị chặn; xóa phiên trong lúc worker đang chạy không làm tái tạo phiên đã xóa."""
    from backend.database.sqlite_connection import db_session, utc_now
    from backend.services.rag_engine_adapter import engine_adapter

    legacy_sid = "legacy-unowned-00001"
    now = utc_now()
    with db_session(write=True) as conn:
        conn.execute(
            "INSERT INTO chat_sessions (session_id, user_id, guest_id, title, created_at, updated_at) VALUES (?, NULL, NULL, 'Old', ?, ?)",
            (legacy_sid, now, now),
        )
    tok, _ = _login(app_client, "sinhvien")
    assert app_client.get(f"/api/v1/sessions/{legacy_sid}/history", headers={"Authorization": f"Bearer {tok}"}).status_code == 403

    # Kiểm thử race delete vs worker đang chạy
    sid = app_client.post("/api/v1/sessions", headers={"Authorization": f"Bearer {tok}"}).json()["session_id"]
    entered = threading.Event()
    release = threading.Event()
    orig_exec = engine_adapter.execute_turn

    def blocking_exec(*args, **kwargs):
        entered.set()
        release.wait(timeout=5.0)
        return orig_exec(*args, **kwargs)

    monkeypatch.setattr(engine_adapter, "execute_turn", blocking_exec)

    chat_result = {}

    def _call_chat():
        chat_result["res"] = app_client.post(
            "/api/v1/chat",
            headers={"Authorization": f"Bearer {tok}"},
            json={"session_id": sid, "request_id": "req-race-del-111", "message": "Xin chào"},
        )

    t = threading.Thread(target=_call_chat)
    t.start()
    assert entered.wait(timeout=3.0)

    # Xóa phiên trong lúc worker đang xử lý
    del_res = app_client.delete(f"/api/v1/sessions/{sid}", headers={"Authorization": f"Bearer {tok}"})
    assert del_res.status_code == 200

    release.set()
    t.join(timeout=5.0)
    assert chat_result["res"].status_code == 404
    # Xác nhận phiên không bị tái tạo trong DB
    assert app_client.get(f"/api/v1/sessions/{sid}/history", headers={"Authorization": f"Bearer {tok}"}).status_code == 404
