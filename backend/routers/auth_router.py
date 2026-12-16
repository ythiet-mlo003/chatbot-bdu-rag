"""
Tệp: backend/routers/auth_router.py
Phân hệ: Xác thực & Hồ sơ cá nhân
Mục đích:
    Cung cấp API đăng nhập thường, đăng nhập Google, đăng ký sinh viên,
    đăng xuất (thu hồi token), lấy thông tin tài khoản và cập nhật cài đặt cá nhân.
"""
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from backend.core.security_auth import extract_bearer_token, require_user, hash_token
from backend.core.account_policy import throttle
from backend.database.repositories import admin_repository, user_repository
from backend.schemas.auth_schemas import (
    GoogleLoginRequest,
    LoginRequest,
    ProfileUpdateRequest,
    RegisterRequest,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post("/login")
def login(payload: LoginRequest, request: Request):
    """Đăng nhập bằng Tên đăng nhập hoặc Email + Mật khẩu."""
    ua = request.headers.get("user-agent", "")
    ip = request.client.host if request.client else ""
    throttle(("login-ip", ip, 60, 900), ("login-id", payload.username.strip(), 12, 900))
    result = user_repository.authenticate_local(
        payload.username,
        payload.password,
        remember_me=payload.remember_me,
        user_agent=ua,
        ip_address=ip,
    )
    if not result:
        raise HTTPException(status_code=401, detail="Sai tên đăng nhập/email hoặc mật khẩu.")
    return result


@router.post("/google")
def login_google(payload: GoogleLoginRequest, request: Request):
    """Fail closed until verified Google Identity integration is installed."""
    raise HTTPException(status_code=503, detail="Đăng nhập Google chưa được kích hoạt an toàn.")


@router.post("/register")
def register(payload: RegisterRequest, request: Request):
    """Đăng ký tài khoản sinh viên mới (kiểm tra công tắc `allow_registration`)."""
    cfg = admin_repository.get_all_configs()
    if not bool(cfg.get("allow_registration", True)):
        raise HTTPException(status_code=403, detail="Chức năng đăng ký tài khoản mới hiện đang tạm đóng.")
    ua = request.headers.get("user-agent", "")
    ip = request.client.host if request.client else ""
    throttle(("register-ip", ip, 8, 3600))
    try:
        return user_repository.register_student(
            payload.username,
            payload.password,
            payload.display_name,
            payload.email,
            remember_me=payload.remember_me,
            user_agent=ua,
            ip_address=ip,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/logout")
def logout(authorization: Optional[str] = Header(default=None)):
    """Thu hồi token phiên đăng nhập hiện tại."""
    token = extract_bearer_token(authorization)
    if token:
        user_repository.revoke_token(token)
    return {"ok": True}


@router.get("/me")
def get_me(user: Dict[str, Any] = Depends(require_user)):
    """Trả về thông tin tài khoản hiện đang đăng nhập."""
    return {"user": user}


@router.put("/profile")
def update_profile(payload: ProfileUpdateRequest, user: Dict[str, Any] = Depends(require_user), authorization: Optional[str] = Header(default=None)):
    """Cập nhật tên hiển thị, email, ảnh đại diện, chủ đề màu, độ rõ hiệu ứng và mật khẩu."""
    if payload.new_password is not None:
        throttle(("password-change", str(user["id"]), 8, 900))
    try:
        updated = user_repository.update_profile(
            user["id"],
            display_name=payload.display_name,
            email=payload.email,
            avatar=payload.avatar,
            theme_preset=payload.theme_preset,
            theme_opacity=payload.theme_opacity,
            old_password=payload.old_password,
            new_password=payload.new_password,
            current_token=extract_bearer_token(authorization),
        )
        return {"user": updated}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/sessions")
def own_sessions(user: Dict[str, Any] = Depends(require_user), authorization: Optional[str] = Header(default=None)):
    current_prefix = hash_token(extract_bearer_token(authorization))[:12]
    sessions = user_repository.list_user_active_sessions(user["id"])
    for session in sessions:
        session["is_current"] = session["session_prefix"] == current_prefix
    return {"sessions": sessions}


@router.post("/sessions/revoke-others")
def revoke_others(user: Dict[str, Any] = Depends(require_user), authorization: Optional[str] = Header(default=None)):
    return {"ok": True, "revoked_count": user_repository.revoke_other_sessions(user["id"], extract_bearer_token(authorization))}


@router.delete("/sessions/{session_prefix}")
def revoke_session(session_prefix: str, user: Dict[str, Any] = Depends(require_user), authorization: Optional[str] = Header(default=None)):
    if not user_repository.revoke_own_session(user["id"], session_prefix, extract_bearer_token(authorization)):
        raise HTTPException(404, "Không tìm thấy phiên khác thuộc tài khoản của bạn.")
    return {"ok": True}
