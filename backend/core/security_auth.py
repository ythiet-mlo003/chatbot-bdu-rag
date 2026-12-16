"""
Tệp: backend/core/security_auth.py
Phân hệ: Bảo mật & Xác thực
Mục đích:
    Cung cấp hàm băm mật khẩu (PBKDF2-SHA256), băm token phiên đăng nhập (SHA-256),
    và các FastAPI Dependencies kiểm tra quyền truy cập (Khách, Sinh viên, Admin).
    Phân biệt rạch ròi giữa:
      - Không gửi Authorization -> khách (trả None)
      - Có gửi Authorization nhưng token sai/hết hạn/revoked -> lỗi 401 ngay (không fallback về khách).
"""
import hashlib
import secrets
from typing import Any, Dict, Optional

from fastapi import Depends, Header, HTTPException


PASSWORD_ITERATIONS = 600_000


def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), PASSWORD_ITERATIONS).hex()
    return f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt}${digest}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        parts = stored_hash.split("$")
        if len(parts) == 2:
            salt, expected = parts
            iterations = 120_000
        else:
            algorithm, raw_iterations, salt, expected = parts
            if algorithm != "pbkdf2_sha256":
                return False
            iterations = int(raw_iterations)
            if not 120_000 <= iterations <= 1_000_000:
                return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations).hex()
        return secrets.compare_digest(digest, expected)
    except (TypeError, ValueError, AttributeError):
        return False


def hash_token(raw_token: str) -> str:
    """Băm Bearer token hoặc guest credential bằng SHA-256 trước khi tra cứu/lưu vào SQLite."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def extract_bearer_token(authorization: Optional[str]) -> Optional[str]:
    """Tách chuỗi token từ HTTP Header `Authorization: Bearer <token>`."""
    if not authorization:
        return None
    if authorization.lower().startswith("bearer "):
        return authorization[7:].strip() or None
    return authorization.strip() or None


def get_optional_user(authorization: Optional[str] = Header(default=None)) -> Optional[Dict[str, Any]]:
    """
    Lấy thông tin người dùng nếu có header `Authorization`.
    - Nếu không truyền `Authorization`: trả None (cho phép xử lý ở luồng khách).
    - Nếu có truyền `Authorization` nhưng rỗng, sai, hết hạn, đã thu hồi hoặc tài khoản bị khóa:
      trả ngay HTTP 401 (tuyệt đối không hạ cấp âm thầm xuống quyền khách).
    """
    if authorization is None:
        return None

    from backend.database.repositories.user_repository import get_user_by_token

    token = extract_bearer_token(authorization)
    if not token:
        raise HTTPException(status_code=401, detail="Token xác thực không hợp lệ.")
    user = get_user_by_token(token)
    if not user:
        raise HTTPException(status_code=401, detail="Phiên đăng nhập không hợp lệ hoặc đã hết hạn.")
    return user


def require_user(user: Optional[Dict[str, Any]] = Depends(get_optional_user)) -> Dict[str, Any]:
    """Dependency bắt buộc người dùng phải đăng nhập hợp lệ."""
    if not user:
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập để tiếp tục.")
    return user


def require_admin(user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    """Dependency bắt buộc tài khoản phải có vai trò Quản trị viên ('admin')."""
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Chức năng này chỉ dành cho Quản trị viên.")
    return user
