"""
Tệp: backend/routers/admin_users_router.py
Phân hệ: Quản trị Admin — Quản lý người dùng, Phiên đăng nhập & Audit Logs
Mục đích:
    Cung cấp API tìm kiếm/lọc tài khoản, tạo user mới, đổi vai trò, khóa/mở khóa,
    đặt lại mật khẩu, xem/thu hồi phiên đăng nhập và tra cứu nhật ký tác động quản trị.
"""
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from backend.core.security_auth import require_admin
from backend.database.repositories import admin_repository, user_repository
from backend.schemas.admin_schemas import (
    AdminResetPasswordRequest,
    AdminUserCreateRequest,
    AdminUserRoleRequest,
)

router = APIRouter(prefix="/api/v1/admin", tags=["admin-users"])


@router.get("/users")
def list_users(
    q: str = Query(default=""),
    role: str = Query(default="all"),
    _: Dict[str, Any] = Depends(require_admin),
):
    """Liệt kê tài khoản người dùng kèm thống kê số phiên chat, lượt hỏi và phiên đăng nhập."""
    return {"users": user_repository.list_users_for_admin(search_q=q, role_filter=role)}


@router.post("/users")
def create_user(
    payload: AdminUserCreateRequest,
    request: Request,
    admin_user: Dict[str, Any] = Depends(require_admin),
):
    """Tạo tài khoản mới trực tiếp từ giao diện Quản trị."""
    try:
        created = user_repository.create_user_by_admin(
            username=payload.username,
            email=payload.email,
            display_name=payload.display_name,
            password=payload.password,
            role=payload.role,
            student_id=payload.student_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    admin_repository.log_admin_action(
        admin_user["id"],
        "create_user",
        "users",
        str(created["id"]),
        {"username": created["username"], "role": created["role"]},
        request.client.host if request.client else "",
    )
    return {"user": created}


@router.patch("/users/{user_id}/role")
def change_role(
    user_id: int,
    payload: AdminUserRoleRequest,
    request: Request,
    admin_user: Dict[str, Any] = Depends(require_admin),
):
    """Thay đổi vai trò của tài khoản ('student', 'content_editor', 'admin')."""
    try:
        updated = user_repository.update_user_role(user_id, payload.role)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    admin_repository.log_admin_action(
        admin_user["id"],
        "change_user_role",
        "users",
        str(user_id),
        {"role": payload.role},
        request.client.host if request.client else "",
    )
    return {"user": updated}


@router.post("/users/{user_id}/toggle")
def toggle_user(
    user_id: int,
    request: Request,
    admin_user: Dict[str, Any] = Depends(require_admin),
):
    """Khóa hoặc mở khóa tài khoản người dùng."""
    try:
        updated = user_repository.toggle_user_active(user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    admin_repository.log_admin_action(
        admin_user["id"],
        "toggle_user_active",
        "users",
        str(user_id),
        {"is_active": updated["is_active"]},
        request.client.host if request.client else "",
    )
    return {"user": updated}


@router.post("/users/{user_id}/reset-password")
def reset_password(
    user_id: int,
    payload: AdminResetPasswordRequest,
    request: Request,
    admin_user: Dict[str, Any] = Depends(require_admin),
):
    """Đặt lại mật khẩu mới cho tài khoản."""
    if user_id == admin_user["id"]:
        raise HTTPException(400, "Vui lòng đổi mật khẩu của chính bạn trong mục Bảo mật.")
    try:
        user_repository.reset_user_password(user_id, payload.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    admin_repository.log_admin_action(
        admin_user["id"],
        "reset_password",
        "users",
        str(user_id),
        {},
        request.client.host if request.client else "",
    )
    return {"ok": True}


@router.get("/users/{user_id}/sessions")
def get_user_sessions(user_id: int, _: Dict[str, Any] = Depends(require_admin)):
    """Liệt kê các phiên đăng nhập đang hoạt động của tài khoản."""
    return {"sessions": user_repository.list_user_active_sessions(user_id)}


@router.post("/users/{user_id}/revoke-sessions")
def revoke_user_sessions(
    user_id: int,
    request: Request,
    admin_user: Dict[str, Any] = Depends(require_admin),
):
    """Thu hồi toàn bộ phiên đăng nhập của tài khoản (buộc đăng nhập lại)."""
    count = user_repository.revoke_all_user_sessions(user_id)
    admin_repository.log_admin_action(
        admin_user["id"],
        "revoke_user_sessions",
        "user_sessions",
        str(user_id),
        {"revoked_count": count},
        request.client.host if request.client else "",
    )
    return {"ok": True, "revoked_count": count}


@router.get("/audit-logs")
def get_audit_logs(
    limit: int = Query(default=80, ge=1, le=200),
    _: Dict[str, Any] = Depends(require_admin),
):
    """Lấy nhật ký tác động quản trị (`admin_audit_logs`)."""
    return {"audit_logs": admin_repository.list_admin_audit_logs(limit=limit)}
