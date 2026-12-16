"""
Tệp: backend/routers/chat_router.py
Phân hệ: Hội thoại RAG & Quản lý phiên chat (Tích hợp 6.1, 6.4, 6.5)
Mục đích:
    - Mọi endpoint phiên/chat đều xác thực `Principal` + `authorize_session_access` TRƯỚC mọi
      tra cứu duplicate, nạp lịch sử hoặc đẩy vào hàng đợi GPU.
    - Hỗ trợ chat khách thông qua credential HttpOnly do server cấp (`bdu_guest_token`).
    - Điều phối `/api/v1/chat`, `/api/v1/chat/stream` và `/api/v1/chat/cancel` thông qua
      `GpuJobScheduler` thống nhất (chống rò slot GPU khi hủy SSE và chống retry khác payload).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from backend.core.app_settings import get_settings
from backend.core.config_manager import config_manager
from backend.core.exceptions import PayloadConflictError, SessionAccessError
from backend.core.session_authz import (
    GUEST_TTL_DAYS,
    Principal,
    attach_guest_cookie,
    authorize_session_access,
    get_guest_credential_from_request,
    get_request_principal,
    issue_guest_identity,
)
from backend.database.repositories import admin_repository, chat_repository
from backend.schemas.chat_schemas import (
    CancelChatRequest,
    ChatRequest,
    ChatResponse,
    SessionCreateRequest,
    SessionPatchRequest,
)
from backend.services.job_scheduler import (
    ScheduledJob,
    StreamSubscriber,
    compute_request_payload_hash,
)
from backend.services.rag_engine_adapter import engine_adapter

logger = logging.getLogger("bdu_chat_router")
router = APIRouter(prefix="/api/v1", tags=["chat"])

_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{7,79}$")


def _validate_id(value: str, label: str) -> str:
    if not _SAFE_ID.fullmatch(value):
        raise HTTPException(status_code=400, detail=f"{label} không hợp lệ")
    return value


def _sse_event(event_name: str, payload: Dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _format_chat_response(turn: Dict[str, Any], is_admin: bool = False) -> Dict[str, Any]:
    """Chuyển dữ liệu lượt hỏi đáp trong DB sang JSON trả về cho Frontend."""
    retrieval_details = None
    if is_admin:
        retrieval_details = {
            "action": turn.get("action"),
            "method": turn.get("method"),
            "query": turn.get("query"),
            "extra_query": turn.get("extra_query"),
            "prompt_ids": turn.get("prompt_ids", []),
            "retrieval_trace": turn.get("retrieval_trace", {}),
            "context_trace": turn.get("context_trace", {}),
            "config_revision": turn.get("config_revision"),
            "corpus_generation": turn.get("corpus_generation"),
            "prompt_versions": turn.get("prompt_versions", {}),
            "mode": turn.get("mode"),
            "model": turn.get("model"),
        }
    return {
        "session_id": turn["session_id"],
        "turn_id": turn["turn_id"],
        "request_id": turn["request_id"],
        "question": turn["question"],
        "answer": turn["answer"],
        "status": turn["status"],
        "action": turn.get("action"),
        "method": turn.get("method"),
        "new_topic": bool(turn.get("new_topic", False)),
        "campus_scope": turn.get("campus_scope"),
        "detected_topic": turn.get("detected_topic"),
        "detected_major": turn.get("detected_major"),
        "sources": turn.get("sources", []),
        "evidence": turn.get("evidence", []),
        "created_at": turn["created_at"],
        "metrics": {
            "duration_seconds": turn.get("duration", 0.0),
            "timing_seconds": turn.get("timing", {}),
            "generation": turn.get("generation", {}),
        },
        "retrieval_details": retrieval_details,
    }


def _save_knowledge_gap_log(turn: Dict[str, Any]) -> None:
    """Ghi log dự phòng ra tệp JSONL cho các câu trả lời thiếu dữ liệu (`refuse`/`partial`)."""
    if turn.get("status") not in {"refuse", "partial"}:
        return
    try:
        logs_dir = get_settings().logs_dir
        logs_dir.mkdir(parents=True, exist_ok=True)
        record = {
            "timestamp": turn.get("created_at"),
            "status": turn.get("status"),
            "model": turn.get("model"),
            "question": turn.get("question"),
            "query": turn.get("query"),
            "campus_scope": turn.get("campus_scope"),
            "detected_topic": turn.get("detected_topic"),
        }
        with (logs_dir / "knowledge_gaps.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        logger.exception("Không thể ghi tệp knowledge_gaps.jsonl")


# ---------- Quản lý Phiên hội thoại ----------

@router.post("/sessions")
def create_session(
    request: Request,
    response: Response,
    body: Optional[SessionCreateRequest] = None,
    principal: Principal = Depends(get_request_principal),
):
    """Tạo một phiên hội thoại mới do máy chủ cấp UUID và gắn đúng chủ sở hữu."""
    cfg = admin_repository.get_all_configs()
    if principal.kind != "user" and not bool(cfg.get("allow_guest_chat", True)):
        raise HTTPException(
            status_code=401,
            detail="Quản trị viên yêu cầu đăng nhập tài khoản sinh viên để tạo cuộc trò chuyện.",
        )

    effective_principal = principal
    if effective_principal.kind == "anonymous":
        effective_principal = issue_guest_identity(request)
        attach_guest_cookie(response, effective_principal)

    title = (body.title if body else None) or "Cuộc trò chuyện mới"
    scope = (body.default_campus_scope if body else None) or ""
    item = chat_repository.create_session(
        user_id=effective_principal.user_id,
        guest_id=effective_principal.guest_subject_id,
        title=title,
        default_campus_scope=scope,
    )
    return {
        "session_id": item["session_id"],
        "title": item["title"],
        "is_pinned": item["is_pinned"],
        "created_at": item["created_at"],
    }


@router.get("/sessions")
def list_sessions(
    q: str = Query(default="", max_length=100),
    limit: int = Query(default=50, ge=1, le=100),
    principal: Principal = Depends(get_request_principal),
):
    """Liệt kê các cuộc trò chuyện thuộc quyền sở hữu của chủ thể hiện tại (User hoặc Guest)."""
    if principal.kind == "anonymous":
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập để xem lịch sử cuộc trò chuyện.")
    sessions = chat_repository.list_sessions(
        user_id=principal.user_id,
        guest_id=principal.guest_subject_id,
        search_q=q,
        limit=limit,
    )
    return {"sessions": sessions}


@router.get("/sessions/{session_id}/history")
def get_session_history(
    session_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(get_request_principal),
):
    """Tải lịch sử hỏi đáp của một phiên hội thoại (chỉ chủ sở hữu hợp lệ được phép xem)."""
    _validate_id(session_id, "session_id")
    sess = chat_repository.get_session(session_id)
    authorize_session_access(principal, sess)

    history = chat_repository.list_session_history(session_id, limit=limit)
    is_admin = principal.is_admin
    history["turns"] = [_format_chat_response(t, is_admin=is_admin) for t in history["turns"]]
    return history


@router.patch("/sessions/{session_id}")
def patch_session(
    session_id: str,
    payload: SessionPatchRequest,
    principal: Principal = Depends(get_request_principal),
):
    """Đổi tên hoặc ghim/bỏ ghim cuộc trò chuyện (hỗ trợ cả tài khoản và khách sở hữu phiên)."""
    _validate_id(session_id, "session_id")
    sess = chat_repository.get_session(session_id)
    authorize_session_access(principal, sess)

    try:
        updated = chat_repository.update_session(
            session_id,
            expected_user_id=principal.user_id,
            expected_guest_id=principal.guest_subject_id,
            title=payload.title,
            is_pinned=payload.is_pinned,
        )
    except SessionAccessError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    return {"session": updated}


@router.delete("/sessions/{session_id}/history")
def clear_history(
    session_id: str,
    principal: Principal = Depends(get_request_principal),
):
    """Xóa lịch sử tin nhắn bên trong phiên nhưng giữ lại phiên (kiểm tra ownership chặt)."""
    _validate_id(session_id, "session_id")
    sess = chat_repository.get_session(session_id)
    authorize_session_access(principal, sess)

    try:
        deleted_turns = chat_repository.clear_session_history(
            session_id,
            expected_user_id=principal.user_id,
            expected_guest_id=principal.guest_subject_id,
        )
    except SessionAccessError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    return {"session_id": session_id, "deleted_turns": deleted_turns}


@router.delete("/sessions/{session_id}")
def delete_session(
    session_id: str,
    principal: Principal = Depends(get_request_principal),
):
    """Xóa hoàn toàn một phiên hội thoại và đánh dấu tombstone chống tái tạo."""
    _validate_id(session_id, "session_id")
    sess = chat_repository.get_session(session_id)
    authorize_session_access(principal, sess)

    try:
        deleted = chat_repository.delete_session(
            session_id,
            expected_user_id=principal.user_id,
            expected_guest_id=principal.guest_subject_id,
        )
    except SessionAccessError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    if not deleted:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên hội thoại.")
    return {"session_id": session_id, "deleted": True}


@router.post("/sessions/claim-guest")
def claim_guest_sessions_endpoint(
    request: Request,
    response: Response,
    principal: Principal = Depends(get_request_principal),
    x_guest_token: Optional[str] = Header(default=None, alias="X-Guest-Token"),
):
    """
    Chuyển quyền sở hữu các phiên khách hợp lệ sang tài khoản đã đăng nhập (nguyên tử),
    yêu cầu đồng thời Bearer token hợp lệ và guest credential hợp lệ.
    """
    if principal.kind != "user" or principal.user_id is None:
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập tài khoản trước khi gộp phiên khách.")
    guest_identity = get_guest_credential_from_request(request, x_guest_token=x_guest_token)
    if not guest_identity:
        return {"claimed_sessions": 0}

    moved = chat_repository.claim_guest_sessions(guest_identity["guest_id"], principal.user_id)
    response.delete_cookie(key=get_settings().guest_cookie_name, path="/")
    return {"claimed_sessions": moved}


# ---------- Hỏi đáp RAG qua Scheduler thống nhất ----------

def _prepare_chat_context(
    request: Request,
    body: ChatRequest,
    x_request_id: Optional[str],
    principal: Principal,
):
    """
    Xác thực quyền chat khách, độ dài tin nhắn, quyền sở hữu phiên (TRƯỚC lookup duplicate/RAG)
    và cấp phiên mới khi chưa có `session_id`. Tuyệt đối không sửa cấu hình toàn cục tại đây.
    """
    cfg = admin_repository.get_all_configs()
    if not bool(cfg.get("allow_guest_chat", True)) and principal.kind != "user":
        raise HTTPException(
            status_code=401,
            detail="Quản trị viên yêu cầu đăng nhập tài khoản sinh viên trước khi hỏi đáp.",
        )

    message = body.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="Tin nhắn không được để trống.")
    max_chars = int(cfg.get("max_message_chars", 4000))
    if len(message) > max_chars:
        raise HTTPException(status_code=413, detail=f"Tin nhắn vượt giới hạn {max_chars} ký tự.")

    raw_req_id = body.request_id or x_request_id
    request_id = _validate_id(raw_req_id, "request_id") if raw_req_id else str(uuid.uuid4())
    default_scope = body.default_scope if body.default_scope in {"co_so_chinh", "ca_mau", "ca_hai"} else None

    effective_principal = principal
    if body.session_id:
        session_id = _validate_id(body.session_id, "session_id")
        sess = chat_repository.get_session(session_id)
        authorize_session_access(effective_principal, sess)
    else:
        if effective_principal.kind == "anonymous":
            effective_principal = issue_guest_identity(request)
        created = chat_repository.create_session(
            user_id=effective_principal.user_id,
            guest_id=effective_principal.guest_subject_id,
            title=message[:60],
            default_campus_scope=default_scope or "",
        )
        session_id = created["session_id"]

    payload_hash = compute_request_payload_hash(message, body.mode, default_scope)
    return effective_principal, message, session_id, request_id, default_scope, payload_hash


def _execute_scheduled_turn(job: ScheduledJob) -> Dict[str, Any]:
    """Hàm thực thi chạy bên trong worker của `GpuJobScheduler` dưới khóa GPU."""
    # 1. Xác minh lại quyền sở hữu phiên & trạng thái chưa xóa khi vừa nhận slot GPU
    if not chat_repository.is_session_owned_by(
        job.session_id,
        expected_user_id=job.user_id,
        expected_guest_id=job.guest_id,
    ):
        raise SessionAccessError("Phiên hội thoại đã bị xóa hoặc thay đổi quyền sở hữu.", status_code=404)

    # 2. Nếu người dùng đã bấm Hủy trong lúc chờ -> không chạy LLM/RAG
    if job.explicit_cancelled or job.cancel_event.is_set():
        raise SessionAccessError("Yêu cầu đã được hủy.", status_code=499)

    # 3. Kiểm tra lại duplicate lần 2 ngay trước suy luận để ngăn chạy kép
    dup2 = chat_repository.get_turn_by_request_id(job.session_id, job.request_id)
    if dup2 is not None:
        stored_hash = dup2.get("request_payload_hash") or ""
        if stored_hash and stored_hash != job.payload_hash:
            raise PayloadConflictError()
        return _format_chat_response(dup2, is_admin=job.is_admin)

    # 4. Chụp snapshot cấu hình bất biến tại thời điểm bắt đầu job GPU (Chính sách 6.4)
    snapshot = config_manager.build_snapshot()
    job.config_revision = snapshot.revision
    job.corpus_generation = snapshot.corpus_generation

    history = chat_repository.load_recent_turns_for_engine(
        job.session_id,
        limit=int(snapshot.get("max_history_turns", 20)),
    )

    def _on_stage(stage: str, text: str) -> None:
        engine_adapter.scheduler.publish_event(job, "stage", {"stage": stage, "message": text})

    turn = engine_adapter.execute_turn(
        job.message,
        history,
        snapshot,
        mode=job.mode,
        default_scope=job.default_scope,
        on_stage=_on_stage,
    )

    # 5. Nếu người dùng đã chủ động bấm Hủy khi đang chạy -> KHÔNG lưu kết quả ma vào DB
    if job.explicit_cancelled or job.cancel_event.is_set():
        return {"cancelled": True}

    # 6. Lưu kết quả kèm kiểm tra lại sở hữu & xóa mềm trong transaction SQLite
    saved = chat_repository.save_turn(
        job.session_id,
        job.request_id,
        turn,
        expected_user_id=job.user_id,
        expected_guest_id=job.guest_id,
        request_payload_hash=job.payload_hash,
        config_revision=snapshot.revision,
        corpus_generation=snapshot.corpus_generation,
        prompt_versions=snapshot.prompt_versions,
    )
    _save_knowledge_gap_log(saved)
    return _format_chat_response(saved, is_admin=job.is_admin)


@router.post("/chat", response_model=ChatResponse)
async def chat_sync(
    request: Request,
    response: Response,
    body: ChatRequest,
    x_request_id: Optional[str] = Header(default=None, alias="X-Request-ID"),
    principal: Principal = Depends(get_request_principal),
):
    """Endpoint hỏi đáp đồng bộ chuẩn HTTP/JSON dùng chung `GpuJobScheduler` và idempotency nguyên tử."""
    eff_principal, message, session_id, request_id, default_scope, payload_hash = _prepare_chat_context(
        request, body, x_request_id, principal
    )
    attach_guest_cookie(response, eff_principal)

    try:
        dup, job, _, _ = engine_adapter.scheduler.register_or_attach(
            owner_key=eff_principal.owner_key,
            user_id=eff_principal.user_id,
            guest_id=eff_principal.guest_subject_id,
            session_id=session_id,
            request_id=request_id,
            payload_hash=payload_hash,
            message=message,
            mode=body.mode,
            default_scope=default_scope,
            is_admin=eff_principal.is_admin,
            work_fn=_execute_scheduled_turn,
            db_lookup_fn=chat_repository.get_turn_by_request_id,
            sync_waiter=True,
        )
    except PayloadConflictError as exc:
        raise HTTPException(status_code=409, detail=exc.detail)

    if dup is not None:
        return _format_chat_response(dup, is_admin=eff_principal.is_admin)

    assert job is not None
    timeout = engine_adapter.scheduler.default_timeout_sec
    try:
        finished = await run_in_threadpool(job.done_event.wait, timeout)
        if not finished:
            raise HTTPException(status_code=504, detail="Hết thời gian chờ xử lý câu hỏi.")
        if job.explicit_cancelled or job.state == "cancelled":
            raise HTTPException(status_code=409, detail="Yêu cầu đã bị hủy.")
        if job.error is not None:
            if isinstance(job.error, PayloadConflictError):
                raise HTTPException(status_code=409, detail=job.error.detail)
            if isinstance(job.error, SessionAccessError):
                raise HTTPException(status_code=job.error.status_code, detail=job.error.detail)
            raise HTTPException(status_code=500, detail="Không thể xử lý câu hỏi lúc này.")
        assert job.result is not None
        return job.result
    finally:
        engine_adapter.scheduler.unsubscribe(job, sync_done=True)


@router.post("/chat/stream")
async def chat_stream(
    request: Request,
    body: ChatRequest,
    x_request_id: Optional[str] = Header(default=None, alias="X-Request-ID"),
    principal: Principal = Depends(get_request_principal),
):
    """
    Endpoint hỏi đáp phát tiến trình từng bước qua Server-Sent Events (SSE):
    `queued` -> `planning` -> `retrieving` -> `generating` -> `result`.
    """
    eff_principal, message, session_id, request_id, default_scope, payload_hash = _prepare_chat_context(
        request, body, x_request_id, principal
    )

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    subscriber = StreamSubscriber(loop=loop, queue=queue)

    try:
        dup, job, attached, queue_pos = engine_adapter.scheduler.register_or_attach(
            owner_key=eff_principal.owner_key,
            user_id=eff_principal.user_id,
            guest_id=eff_principal.guest_subject_id,
            session_id=session_id,
            request_id=request_id,
            payload_hash=payload_hash,
            message=message,
            mode=body.mode,
            default_scope=default_scope,
            is_admin=eff_principal.is_admin,
            work_fn=_execute_scheduled_turn,
            db_lookup_fn=chat_repository.get_turn_by_request_id,
            subscriber=subscriber,
        )
    except PayloadConflictError as exc:
        raise HTTPException(status_code=409, detail=exc.detail)

    async def event_generator():
        if dup is not None:
            yield _sse_event("result", _format_chat_response(dup, is_admin=eff_principal.is_admin))
            return

        assert job is not None
        try:
            if job.state == "completed" and job.result is not None:
                yield _sse_event("result", job.result)
                return

            if queue_pos > 0 or job.state == "queued":
                queued_cnt = max(1, engine_adapter.scheduler.queued_requests)
                yield _sse_event(
                    "stage",
                    {
                        "stage": "queued",
                        "message": f"Hệ thống đang phục vụ bạn khác (đang chờ: {queued_cnt}), vui lòng đợi giây lát…",
                    },
                )
            elif attached:
                yield _sse_event(
                    "stage",
                    {"stage": "retrieving", "message": "Đang tiếp tục theo dõi lượt xử lý hiện tại…"},
                )

            timeout = engine_adapter.scheduler.default_timeout_sec
            deadline = loop.time() + timeout
            while True:
                remaining = deadline - loop.time()
                if remaining <= 0:
                    yield _sse_event("error", {"message": "Hết thời gian chờ xử lý câu hỏi."})
                    break
                try:
                    event_type, data = await asyncio.wait_for(queue.get(), timeout=min(remaining, 15.0))
                except asyncio.TimeoutError:
                    if job.done_event.is_set():
                        if job.result is not None and not job.explicit_cancelled:
                            yield _sse_event("result", job.result)
                            break
                        if job.error is not None:
                            yield _sse_event("error", {"message": str(job.error)})
                            break
                    continue

                yield _sse_event(event_type, data)
                if event_type in {"result", "error", "cancelled"}:
                    break
        finally:
            engine_adapter.scheduler.unsubscribe(job, subscriber=subscriber)

    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    resp = StreamingResponse(event_generator(), media_type="text/event-stream", headers=headers)
    if eff_principal.issued_guest_raw_token:
        settings = get_settings()
        resp.set_cookie(
            key=settings.guest_cookie_name,
            value=eff_principal.issued_guest_raw_token,
            max_age=GUEST_TTL_DAYS * 24 * 3600,
            httponly=True,
            samesite="lax",
            secure=settings.cookie_secure,
            path="/",
        )
    return resp


@router.post("/chat/cancel")
def cancel_chat(
    payload: CancelChatRequest,
    principal: Principal = Depends(get_request_principal),
):
    """
    Hủy lượt xử lý đang chờ hàng đợi hoặc yêu cầu dừng lưu kết quả với lượt đang chạy GPU.
    Kiểm tra quyền sở hữu phiên trước khi tác động tới scheduler.
    """
    _validate_id(payload.session_id, "session_id")
    _validate_id(payload.request_id, "request_id")
    sess = chat_repository.get_session(payload.session_id)
    authorize_session_access(principal, sess)

    return engine_adapter.scheduler.cancel_job(
        principal.owner_key,
        payload.session_id,
        payload.request_id,
    )
