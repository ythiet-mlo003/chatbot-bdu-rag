"""
Tệp: backend/schemas/auth_schemas.py
Phân hệ: Xác thực & Hồ sơ người dùng
Mục đích:
    Định nghĩa Pydantic schemas cho đăng nhập thường, đăng nhập Google, đăng ký và cập nhật cài đặt cá nhân.
"""
from typing import Optional
from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    """Dữ liệu đăng nhập bằng Tên đăng nhập hoặc Email."""
    username: str = Field(..., min_length=1, max_length=120)
    password: str = Field(..., min_length=1, max_length=128)
    remember_me: bool = Field(default=False)


class GoogleLoginRequest(BaseModel):
    """Dữ liệu đăng nhập nhanh qua tài khoản Google."""
    email: str = Field(..., min_length=5, max_length=120)
    display_name: str = Field(default="", max_length=80)
    remember_me: bool = Field(default=False)


class RegisterRequest(BaseModel):
    """Dữ liệu đăng ký tài khoản sinh viên mới."""
    username: str = Field(..., min_length=6, max_length=32)
    password: str = Field(..., min_length=12, max_length=128)
    display_name: str = Field(..., min_length=1, max_length=80)
    email: str = Field(..., min_length=5, max_length=120)
    remember_me: bool = False


class ProfileUpdateRequest(BaseModel):
    """Dữ liệu cập nhật trong cửa sổ Cài đặt (không bao gồm username cố định)."""
    display_name: Optional[str] = Field(default=None, max_length=80)
    email: Optional[str] = Field(default=None, max_length=120)
    avatar: Optional[str] = Field(default=None, max_length=380_000)
    theme_preset: Optional[str] = Field(default=None, max_length=32)
    theme_opacity: Optional[int] = Field(default=None, ge=10, le=100)
    old_password: Optional[str] = Field(default=None, max_length=128)
    new_password: Optional[str] = Field(default=None, max_length=128)
