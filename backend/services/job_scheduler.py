"""
Tệp: backend/services/job_scheduler.py
Phân hệ: Bộ lập lịch GPU, Hủy SSE & Idempotency nguyên tử (Biện pháp 6.5)
Mục đích:
    - Tách vòng đời job thực thi RAG khỏi kết nối HTTP/SSE: slot GPU thuộc về job,
      chỉ giải phóng trong khối `finally` khi worker thực sự hoàn tất hoặc lỗi.
    - Cung cấp hàng đợi công bằng và tuần tự theo `session_id` để lịch sử hội thoại
      không bị xáo trộn khi client gửi nhiều câu liên tiếp.
    - Đăng ký idempotency nguyên tử theo `(owner_key, session_id, request_id)` kèm `payload_hash`
      (chặn HTTP 409 khi trùng request_id nhưng khác nội dung câu hỏi/tham số).
    - Hỗ trợ tác vụ bảo trì độc quyền (`run_maintenance`) cho reload/embedding/snapshot
      để không cạnh tranh GPU với các lượt chat.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

from backend.core.exceptions import PayloadConflictError, SessionAccessError

logger = logging.getLogger("bdu_scheduler")


def compute_request_payload_hash(
    message: str,
    mode: Optional[str],
    default_scope: Optional[str],
) -> str:
    """Tính SHA-256 chuẩn hóa để phát hiện trùng `request_id` khác nội dung payload."""
    canonical = json.dumps(
        {
            "message": message.strip(),
            "mode": mode or "",
            "default_scope": default_scope or "",
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(eq=False)
class StreamSubscriber:
    """Kênh nhận tiến trình SSE gắn với một event loop đang sống."""

    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue
    closed: bool = False


@dataclass
class ScheduledJob:
    """Đại diện một lượt xử lý RAG từ lúc xếp hàng cho tới khi worker hoàn tất."""

    job_id: str
    owner_key: str
    user_id: Optional[int]
    guest_id: Optional[str]
    session_id: str
    request_id: str
    payload_hash: str
    message: str
    mode: Optional[str]
    default_scope: Optional[str]
    is_admin: bool
    work_fn: Callable[["ScheduledJob"], Dict[str, Any]]
    cancel_event: threading.Event = field(default_factory=threading.Event)
    done_event: threading.Event = field(default_factory=threading.Event)
    state: str = "queued"  # queued | running | completed | cancelled | failed
    explicit_cancelled: bool = False
    result: Optional[Dict[str, Any]] = None
    error: Optional[BaseException] = None
    config_revision: Optional[int] = None
    corpus_generation: str = ""
    subscribers: List[StreamSubscriber] = field(default_factory=list)
    sync_waiters: int = 0
    created_at: float = field(default_factory=time.monotonic)

    @property
    def job_key(self) -> Tuple[str, str, str]:
        return (self.owner_key, self.session_id, self.request_id)


class GpuJobScheduler:
    """
    Bộ lập lịch tập trung dùng chung cho `/api/v1/chat`, `/api/v1/chat/stream` và bảo trì Kho tri thức.
    Không phụ thuộc vào `asyncio.Semaphore` để tránh rò rỉ slot khi SSE ngắt kết nối.
    """

    def __init__(self, capacity: int = 1, default_timeout_sec: Optional[float] = None) -> None:
        self._cond = threading.Condition(threading.RLock())
        self._capacity = max(1, int(capacity))
        self._pending_capacity: Optional[int] = None
        self._active_count = 0
        self._maintenance_active = False
        self._maintenance_waiters = 0
        self._shutting_down = False

        self._queue: Deque[ScheduledJob] = deque()
        self._active_jobs: Dict[Tuple[str, str, str], ScheduledJob] = {}
        self._active_sessions: set[str] = set()
        self._inflight_idempotency: Dict[Tuple[str, str, str], ScheduledJob] = {}
        self._worker_threads: set[threading.Thread] = set()

        self.default_timeout_sec = (
            float(default_timeout_sec)
            if default_timeout_sec is not None
            else float(os.getenv("BDU_JOB_TIMEOUT_SEC", "360"))
        )

        self._dispatcher = threading.Thread(
            target=self._dispatch_loop,
            name="bdu-gpu-dispatcher",
            daemon=True,
        )
        self._dispatcher.start()

    @property
    def capacity(self) -> int:
        with self._cond:
            return self._capacity

    @property
    def active_requests(self) -> int:
        with self._cond:
            return self._active_count

    @property
    def queued_requests(self) -> int:
        with self._cond:
            return sum(1 for j in self._queue if j.state == "queued")

    def is_busy(self) -> bool:
        with self._cond:
            return self._active_count >= self._capacity or self._maintenance_active or len(self._queue) > 0

    def has_inflight_or_queued(self) -> bool:
        with self._cond:
            return self._active_count > 0 or len(self._queue) > 0 or self._maintenance_active

    def _apply_pending_capacity_if_idle_locked(self) -> bool:
        """Chỉ đổi giới hạn concurrency khi hoàn toàn không còn job đang chạy hay đang chờ."""
        if (
            self._pending_capacity is not None
            and self._active_count == 0
            and len(self._queue) == 0
            and not self._maintenance_active
        ):
            self._capacity = self._pending_capacity
            self._pending_capacity = None
            return True
        return False

    def update_concurrency(self, new_limit: int) -> str:
        """
        Cập nhật giới hạn xử lý đồng thời một cách an toàn:
        - Nếu đang rảnh: áp dụng ngay và trả về `"applied"`.
        - Nếu đang có job chạy/chờ: ghi nhận vào `_pending_capacity` để áp dụng khi rảnh và trả về `"pending_apply"`.
        """
        limit = max(1, int(new_limit))
        with self._cond:
            if limit == self._capacity and self._pending_capacity is None:
                return "applied"
            self._pending_capacity = limit
            applied_now = self._apply_pending_capacity_if_idle_locked()
            self._cond.notify_all()
            return "applied" if applied_now else "pending_apply"

    def register_or_attach(
        self,
        *,
        owner_key: str,
        user_id: Optional[int],
        guest_id: Optional[str],
        session_id: str,
        request_id: str,
        payload_hash: str,
        message: str,
        mode: Optional[str],
        default_scope: Optional[str],
        is_admin: bool,
        work_fn: Callable[[ScheduledJob], Dict[str, Any]],
        db_lookup_fn: Callable[[str, str], Optional[Dict[str, Any]]],
        subscriber: Optional[StreamSubscriber] = None,
        sync_waiter: bool = False,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[ScheduledJob], bool, int]:
        """
        Đăng ký idempotency nguyên tử và đưa job vào hàng đợi nếu chưa có:
        Trả về `(existing_db_turn, scheduled_job, attached_to_existing, queue_position)`.
        """
        key = (owner_key, session_id, request_id)
        with self._cond:
            if self._shutting_down:
                raise RuntimeError("Máy chủ đang tắt, không tiếp nhận thêm yêu cầu.")

            existing_turn = db_lookup_fn(session_id, request_id)
            if existing_turn is not None:
                stored_hash = existing_turn.get("request_payload_hash") or ""
                if stored_hash and stored_hash != payload_hash:
                    raise PayloadConflictError()
                return existing_turn, None, False, 0

            inflight = self._inflight_idempotency.get(key)
            if inflight is not None and inflight.state in {"queued", "running"}:
                if inflight.payload_hash != payload_hash:
                    raise PayloadConflictError()
                if subscriber is not None:
                    inflight.subscribers.append(subscriber)
                if sync_waiter:
                    inflight.sync_waiters += 1
                q_pos = 0
                if inflight.state == "queued":
                    queued_list = [j for j in self._queue if j.state == "queued"]
                    q_pos = queued_list.index(inflight) + 1 if inflight in queued_list else 1
                return None, inflight, True, q_pos

            job = ScheduledJob(
                job_id=str(uuid.uuid4()),
                owner_key=owner_key,
                user_id=user_id,
                guest_id=guest_id,
                session_id=session_id,
                request_id=request_id,
                payload_hash=payload_hash,
                message=message,
                mode=mode,
                default_scope=default_scope,
                is_admin=is_admin,
                work_fn=work_fn,
            )
            if subscriber is not None:
                job.subscribers.append(subscriber)
            if sync_waiter:
                job.sync_waiters += 1

            self._inflight_idempotency[key] = job
            self._queue.append(job)
            queued_ahead = sum(1 for j in self._queue if j.state == "queued")
            queue_pos = queued_ahead if (self._active_count >= self._capacity or self._maintenance_active or session_id in self._active_sessions) else 0
            self._cond.notify_all()
            return None, job, False, queue_pos

    def publish_event(self, job: ScheduledJob, event_type: str, payload: Any) -> None:
        """Phát sự kiện tiến trình tới toàn bộ subscriber SSE còn sống (an toàn với closed loop)."""
        with self._cond:
            subs = [s for s in job.subscribers if not s.closed]
        for sub in subs:
            if sub.loop.is_closed():
                sub.closed = True
                continue
            try:
                sub.loop.call_soon_threadsafe(sub.queue.put_nowait, (event_type, payload))
            except RuntimeError:
                sub.closed = True

    def unsubscribe(
        self,
        job: ScheduledJob,
        subscriber: Optional[StreamSubscriber] = None,
        *,
        sync_done: bool = False,
    ) -> None:
        """
        Gỡ kênh SSE/sync waiter khi client ngắt kết nối.
        - Nếu job vẫn đang xếp hàng (`queued`) và không còn ai đợi: hủy job ngay để giải phóng hàng đợi
          và không gọi mô hình LLM/RAG.
        - Nếu job đang chạy (`running`): KHÔNG giải phóng slot GPU sớm; worker vẫn chạy đến hết.
        """
        cancelled_queued = False
        with self._cond:
            if subscriber is not None:
                subscriber.closed = True
                if subscriber in job.subscribers:
                    job.subscribers.remove(subscriber)
            if sync_done and job.sync_waiters > 0:
                job.sync_waiters -= 1

            remaining_listeners = len(job.subscribers) + job.sync_waiters
            if job.state == "queued" and remaining_listeners == 0:
                job.state = "cancelled"
                job.cancel_event.set()
                try:
                    self._queue.remove(job)
                except ValueError:
                    pass
                if self._inflight_idempotency.get(job.job_key) is job:
                    self._inflight_idempotency.pop(job.job_key, None)
                job.done_event.set()
                cancelled_queued = True
                self._apply_pending_capacity_if_idle_locked()
                self._cond.notify_all()
        if cancelled_queued:
            logger.info("Đã hủy job %s đang chờ hàng đợi vì client ngắt kết nối.", job.request_id)

    def cancel_job(self, owner_key: str, session_id: str, request_id: str) -> Dict[str, Any]:
        """
        Xử lý yêu cầu bấm nút Dừng từ giao diện:
        - Nếu job đang chờ trong hàng đợi -> rút khỏi hàng đợi ngay, không chạy engine.
        - Nếu job đang thực thi -> đánh dấu `explicit_cancelled=True` để không lưu kết quả vào DB,
          đồng thời giữ slot GPU cho đến khi worker hoàn tất nhằm bảo vệ VRAM.
        """
        key = (owner_key, session_id, request_id)
        with self._cond:
            job = self._inflight_idempotency.get(key)
            if not job:
                return {"ok": True, "status": "not_active", "was_running": False}

            job.explicit_cancelled = True
            job.cancel_event.set()

            if job.state == "queued":
                job.state = "cancelled"
                try:
                    self._queue.remove(job)
                except ValueError:
                    pass
                if self._inflight_idempotency.get(key) is job:
                    self._inflight_idempotency.pop(key, None)
                job.error = RuntimeError("Yêu cầu đã được hủy trước khi xử lý.")
                subs = list(job.subscribers)
                job.done_event.set()
                self._apply_pending_capacity_if_idle_locked()
                self._cond.notify_all()
                for sub in subs:
                    if not sub.closed and not sub.loop.is_closed():
                        try:
                            sub.loop.call_soon_threadsafe(
                                sub.queue.put_nowait,
                                ("cancelled", {"message": "Đã hủy yêu cầu khỏi hàng đợi."}),
                            )
                        except RuntimeError:
                            pass
                return {"ok": True, "status": "cancelled_queued", "was_running": False}

            if job.state == "running":
                subs = list(job.subscribers)
                for sub in subs:
                    if not sub.closed and not sub.loop.is_closed():
                        try:
                            sub.loop.call_soon_threadsafe(
                                sub.queue.put_nowait,
                                (
                                    "cancelled",
                                    {
                                        "message": "Đã ngừng nhận phản hồi; máy chủ sẽ hoàn tất và giải phóng GPU.",
                                    },
                                ),
                            )
                        except RuntimeError:
                            pass
                return {"ok": True, "status": "stop_requested_running", "was_running": True}

            return {"ok": True, "status": job.state, "was_running": False}

    def run_maintenance(self, fn: Callable[[], Any], timeout: float = 180.0) -> Any:
        """
        Chạy tác vụ bảo trì nặng (nạp/xây snapshot corpus, BGE-M3 embedding, reload Retriever)
        một cách độc quyền sau khi các job GPU đang chạy hoàn tất, tránh tranh chấp VRAM.
        """
        deadline = time.monotonic() + max(1.0, timeout)
        with self._cond:
            self._maintenance_waiters += 1
            try:
                while self._active_count > 0 or self._maintenance_active:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("Hết thời gian chờ slot bảo trì hệ thống.")
                    self._cond.wait(timeout=remaining)
                self._maintenance_active = True
            finally:
                self._maintenance_waiters -= 1
        try:
            return fn()
        finally:
            with self._cond:
                self._maintenance_active = False
                self._apply_pending_capacity_if_idle_locked()
                self._cond.notify_all()

    def _pick_next_job_locked(self) -> Optional[ScheduledJob]:
        """Chọn job tiếp theo sao cho không có 2 job cùng `session_id` chạy song song."""
        for idx, job in enumerate(self._queue):
            if job.state != "queued":
                continue
            if job.session_id in self._active_sessions:
                continue
            del self._queue[idx]
            return job
        return None

    def _dispatch_loop(self) -> None:
        while True:
            job: Optional[ScheduledJob] = None
            with self._cond:
                while True:
                    if self._shutting_down:
                        return
                    if not self._maintenance_active and self._maintenance_waiters == 0 and self._active_count < self._capacity:
                        job = self._pick_next_job_locked()
                        if job is not None:
                            self._active_count += 1
                            self._active_jobs[job.job_key] = job
                            self._active_sessions.add(job.session_id)
                            job.state = "running"
                            break
                    self._cond.wait(timeout=0.5)

            worker = threading.Thread(
                target=self._run_worker,
                args=(job,),
                name=f"bdu-rag-worker-{job.job_id[:8]}",
                daemon=False,
            )
            with self._cond:
                self._worker_threads.add(worker)
            worker.start()

    def _run_worker(self, job: ScheduledJob) -> None:
        try:
            result = job.work_fn(job)
            with self._cond:
                if job.explicit_cancelled:
                    job.state = "cancelled"
                else:
                    job.result = result
                    job.state = "completed"
            if job.explicit_cancelled:
                self.publish_event(
                    job,
                    "cancelled",
                    {"message": "Yêu cầu đã bị hủy bởi người dùng."},
                )
            else:
                self.publish_event(job, "result", result)
        except SessionAccessError as exc:
            with self._cond:
                job.error = exc
                job.state = "failed"
            self.publish_event(job, "error", {"message": exc.detail, "status_code": exc.status_code})
        except PayloadConflictError as exc:
            with self._cond:
                job.error = exc
                job.state = "failed"
            self.publish_event(job, "error", {"message": exc.detail, "status_code": 409})
        except Exception as exc:
            logger.exception("Lỗi trong worker xử lý chat job %s", job.job_id)
            with self._cond:
                job.error = exc
                job.state = "failed"
            self.publish_event(
                job,
                "error",
                {"message": "Không thể kết nối máy chủ xử lý. Vui lòng thử lại.", "detail": str(exc)},
            )
        finally:
            current_thread = threading.current_thread()
            with self._cond:
                job.done_event.set()
                self._active_count = max(0, self._active_count - 1)
                self._active_jobs.pop(job.job_key, None)
                self._active_sessions.discard(job.session_id)
                if self._inflight_idempotency.get(job.job_key) is job:
                    self._inflight_idempotency.pop(job.job_key, None)
                self._worker_threads.discard(current_thread)
                self._apply_pending_capacity_if_idle_locked()
                self._cond.notify_all()

    def shutdown(self, timeout: float = 10.0) -> None:
        """Dừng scheduler an toàn khi tắt ứng dụng FastAPI, hủy job chờ và đợi worker đang chạy."""
        with self._cond:
            self._shutting_down = True
            while self._queue:
                qjob = self._queue.popleft()
                qjob.state = "cancelled"
                qjob.cancel_event.set()
                qjob.error = RuntimeError("Máy chủ đang tắt.")
                qjob.done_event.set()
                self.publish_event(qjob, "error", {"message": "Máy chủ đang khởi động lại."})
            self._inflight_idempotency = {
                k: v for k, v in self._inflight_idempotency.items() if v.state == "running"
            }
            threads = list(self._worker_threads)
            self._cond.notify_all()

        deadline = time.monotonic() + max(0.5, timeout)
        for t in threads:
            rem = deadline - time.monotonic()
            if rem <= 0:
                break
            t.join(timeout=rem)
