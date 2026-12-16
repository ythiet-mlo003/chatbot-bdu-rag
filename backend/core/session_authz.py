"""
Tệp: backend/core/session_authz.py
Phân hệ: Bảo mật & Phân quyền Phiên hội thoại (Biện pháp 6.1)
Mục đích:
    Cung cấp mô hình chủ thể thống nhất (`Principal`), phát hành & xác thực credential
    riêng cho khách vãng lai (cookie HttpOnly + bản băm SHA-256 trong SQLite),
    và kiểm tra quyền sở hữu phiên hội thoại trước mọi thao tác đọc/hỏi đáp/ghi/xóa.
"""
from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

from fastapi import Header, HTTPException, Request, Response

from backend.core.app_settings import get_settings
from backend.core.security_auth import get_optional_user, hash_token
from backend.database.sqlite_connection import db_session, utc_now

GUEST_TTL_DAYS = 7


@dataclass
class Principal:
    """Chủ thể thực hiện yêu cầu HTTP (`user`, `guest`, hoặc `anonymous`)."""

    kind: str  # "user" | "guest" | "anonymous"
    user: Optional[Dict[str, Any]] = None
    guest_subject_id: Optional[str] = None
    guest_token_hash: Optional[str] = None
    issued_guest_raw_token: Optional[str] = None

    @property
    def user_id(self) -> Optional[int]:
        return int(self.user["id"]) if self.user else None

    @property
    def is_admin(self) -> bool:
        return bool(self.user and self.user.get("role") == "admin")

    @property
    def owner_key(self) -> str:
        """Khóa chủ thể duy nhất dùng cho hàng đợi GPU & idempotency."""
        if self.kind == "user" and self.user_id is not None:
            return f"u:{self.user_id}"
        if self.kind == "guest" and self.guest_subject_id:
            return f"g:{self.guest_subject_id}"
        return "anon"


def _clear_cookie_headers(cookie_name: str) -> Dict[str, str]:
    """Tạo header xóa cookie khách nếu cookie trình duyệt gửi lên không còn hợp lệ."""
    return {"Set-Cookie": f"{cookie_name}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"}


def _check_cookie_csrf(request: Request) -> None:
    """
    Bảo vệ CSRF cơ bản cho các phương thức thay đổi trạng thái dùng cookie khách:
    nếu trình duyệt gửi header `Origin` khác host hiện tại và không nằm trong `cors_origins` thì từ chối.
    """
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return
    origin = (request.headers.get("origin") or "").strip().rstrip("/")
    if not origin:
        return
    parsed = urlsplit(origin)
    origin_norm = f"{parsed.scheme}://{parsed.netloc}".lower()
    host = (request.headers.get("host") or "").strip().lower()
    expected_same_origin = f"{request.url.scheme}://{host}".lower() if host else ""
    if expected_same_origin and origin_norm == expected_same_origin:
        return
    # Cho phép cùng netloc bất kể http/https phía sau reverse proxy nếu host khớp
    if host and parsed.netloc.lower() == host:
        return
    allowed = {o.lower() for o in get_settings().cors_origins if o != "*"}
    if origin_norm in allowed:
        return
    raise HTTPException(status_code=403, detail="Origin không hợp lệ cho yêu cầu dùng cookie phiên khách.")


def _lookup_guest_identity(raw_token: str) -> Optional[Dict[str, Any]]:
    """Tra cứu bản ghi `guest_identities` từ raw guest token (qua SHA-256)."""
    if not raw_token:
        return None
    digest = hash_token(raw_token)
    now = utc_now()
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT * FROM guest_identities
            WHERE token_hash = ?
              AND revoked_at IS NULL
              AND expires_at > ?
            """,
            (digest, now),
        ).fetchone()
        return dict(row) if row else None


def get_request_principal(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    x_guest_token: Optional[str] = Header(default=None, alias="X-Guest-Token"),
) -> Principal:
    """
    Xác định chủ thể yêu cầu:
    1. Nếu có header `Authorization` -> xác thực chặt (sai/hết hạn -> HTTP 401).
    2. Nếu không có `Authorization`, kiểm tra `X-Guest-Token` hoặc cookie HttpOnly `bdu_guest_token`
       (có gửi nhưng sai/hết hạn/đã thu hồi -> HTTP 401).
    3. Không có cả hai -> trả `Principal(kind='anonymous')`.
    """
    if authorization is not None:
        user = get_optional_user(authorization)
        return Principal(kind="user", user=user)

    settings = get_settings()
    header_raw = (x_guest_token or "").strip()
    cookie_raw = (request.cookies.get(settings.guest_cookie_name) or "").strip()
    raw_guest = header_raw or cookie_raw
    used_cookie_only = bool(cookie_raw and not header_raw)

    if not raw_guest:
        return Principal(kind="anonymous")

    if used_cookie_only:
        _check_cookie_csrf(request)

    identity = _lookup_guest_identity(raw_guest)
    if not identity:
        headers = _clear_cookie_headers(settings.guest_cookie_name) if used_cookie_only else None
        raise HTTPException(
            status_code=401,
            detail="Credential phiên khách không hợp lệ hoặc đã hết hạn.",
            headers=headers,
        )

    return Principal(
        kind="guest",
        guest_subject_id=identity["guest_id"],
        guest_token_hash=identity["token_hash"],
    )


def get_guest_credential_from_request(
    request: Request,
    x_guest_token: Optional[str] = Header(default=None, alias="X-Guest-Token"),
) -> Optional[Dict[str, Any]]:
    """Lấy bản ghi khách hợp lệ từ cookie/header khi cần gộp lịch sử khách vào tài khoản vừa đăng nhập."""
    settings = get_settings()
    raw_guest = (x_guest_token or "").strip() or (request.cookies.get(settings.guest_cookie_name) or "").strip()
    if not raw_guest:
        return None
    return _lookup_guest_identity(raw_guest)


def issue_guest_identity(request: Request) -> Principal:
    """
    Cấp mới định danh khách vãng lai do máy chủ sinh, lưu dạng SHA-256 trong bảng `guest_identities`
    và trả về `Principal` kèm `issued_guest_raw_token` để gắn vào cookie HttpOnly.
    """
    guest_id = str(uuid.uuid4())
    raw_token = secrets.token_urlsafe(32)
    digest = hash_token(raw_token)
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat(timespec="seconds")
    expires_iso = (now_dt + timedelta(days=GUEST_TTL_DAYS)).isoformat(timespec="seconds")
    ua = (request.headers.get("user-agent") or "")[:250]
    ip = (request.client.host if request.client else "")[:45]

    with db_session(write=True) as conn:
        conn.execute(
            """
            INSERT INTO guest_identities (
                guest_id, token_hash, user_agent, ip_address, expires_at, created_at, last_seen_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (guest_id, digest, ua, ip, expires_iso, now_iso, now_iso),
        )

    return Principal(
        kind="guest",
        guest_subject_id=guest_id,
        guest_token_hash=digest,
        issued_guest_raw_token=raw_token,
    )


def attach_guest_cookie(response: Response, principal: Principal) -> None:
    """Gắn cookie HttpOnly `bdu_guest_token` nếu phiên làm việc vừa cấp định danh khách mới."""
    if not principal.issued_guest_raw_token:
        return
    settings = get_settings()
    response.set_cookie(
        key=settings.guest_cookie_name,
        value=principal.issued_guest_raw_token,
        max_age=GUEST_TTL_DAYS * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


def authorize_session_access(
    principal: Principal,
    session_row: Optional[Dict[str, Any]],
    *,
    require_non_deleted: bool = True,
) -> None:
    """
    Kiểm tra quyền sở hữu phiên hội thoại theo chính sách chặt chẽ:
      - Chủ thể ẩn danh (`anonymous`): luôn từ chối HTTP 401.
      - Phiên không tồn tại hoặc đã xóa mềm: HTTP 404.
      - Phiên khách cũ không có `user_id` lẫn `guest_id`: từ chối HTTP 403 (không tự trao quyền theo UUID).
      - Tài khoản đã đăng nhập (kể cả Admin tại API chat thường): chỉ truy cập phiên của chính mình (`user_id` khớp).
      - Khách: chỉ truy cập phiên của chính mình (`user_id IS NULL` và `guest_id` khớp).
    """
    if principal.kind == "anonymous":
        raise HTTPException(
            status_code=401,
            detail="Vui lòng đăng nhập hoặc sử dụng phiên khách hợp lệ để truy cập hội thoại.",
        )

    if not session_row or (require_non_deleted and session_row.get("deleted_at") is not None):
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên hội thoại.")

    sess_uid = session_row.get("user_id")
    sess_gid = session_row.get("guest_id")

    # Phiên cũ trước khi có guest_id -> từ chối truy cập trực tiếp để chặn BOLA theo UUID
    if sess_uid is None and not sess_gid:
        raise HTTPException(
            status_code=403,
            detail="Phiên hội thoại chưa được gắn chủ sở hữu hợp lệ.",
        )

    if principal.kind == "user":
        if sess_uid is not None and int(sess_uid) == principal.user_id:
            return
        raise HTTPException(status_code=403, detail="Bạn không có quyền truy cập phiên hội thoại này.")

    if principal.kind == "guest":
        if sess_uid is None and sess_gid == principal.guest_subject_id:
            return
        raise HTTPException(status_code=403, detail="Bạn không có quyền truy cập phiên hội thoại này.")

    raise HTTPException(status_code=403, detail="Không có quyền truy cập phiên hội thoại.")
