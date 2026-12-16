"""
Tệp: backend/database/repositories/user_repository.py
Phân hệ: Quản lý người dùng & phiên đăng nhập
Mục đích:
    Thực hiện các thao tác CRUD trên bảng `users` và `user_sessions`:
    đăng nhập (username/email), đăng nhập Google, đăng ký, cập nhật hồ sơ cá nhân,
    quản lý tài khoản từ Admin và thu hồi phiên đăng nhập.
"""
import secrets
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from backend.core.account_policy import THEMES, validate_avatar, validate_identity, validate_password
from backend.core.security_auth import hash_password, hash_token, verify_password
from backend.database.sqlite_connection import db_session, utc_now


def _public_user(row: sqlite3.Row) -> Dict[str, Any]:
    """Chuyển bản ghi SQLite bảng `users` thành dict công khai (loại bỏ password_hash)."""
    return {
        "id": row["id"],
        "username": row["username"],
        "email": row["email"] or "",
        "role": row["role"],
        "display_name": row["display_name"],
        "student_id": row["student_id"] or "",
        "auth_provider": row["auth_provider"] or "local",
        "has_password": bool(row["has_password"]),
        "avatar": row["avatar_url"] or "preset:blue",
        "theme_preset": row["theme_preset"] or "bdu",
        "theme_opacity": int(row["theme_opacity"]) if row["theme_opacity"] is not None else 75,
        "is_active": bool(row["is_active"]),
        "last_login_at": row["last_login_at"],
        "created_at": row["created_at"],
    }


def _issue_session(
    conn: sqlite3.Connection,
    user_id: int,
    remember_me: bool = True,
    user_agent: str = "",
    ip_address: str = "",
) -> str:
    """
    Phát hành Bearer token mới và lưu bản băm SHA-256 vào bảng `user_sessions`.
    Nếu chọn 'Lưu đăng nhập', phiên có hạn 30 ngày; ngược lại hạn 12 giờ.
    """
    raw_token = secrets.token_urlsafe(32)
    now_dt = datetime.now(timezone.utc)
    expires_dt = now_dt + (timedelta(days=30) if remember_me else timedelta(hours=12))
    conn.execute(
        """
        INSERT INTO user_sessions (token_hash, user_id, remember_me, user_agent, ip_address, expires_at, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            hash_token(raw_token),
            user_id,
            1 if remember_me else 0,
            user_agent[:250],
            ip_address[:45],
            expires_dt.isoformat(timespec="seconds"),
            now_dt.isoformat(timespec="seconds"),
        ),
    )
    conn.execute(
        "UPDATE users SET last_login_at = ? WHERE id = ?",
        (now_dt.isoformat(timespec="seconds"), user_id),
    )
    return raw_token


def authenticate_local(
    identifier: str,
    password: str,
    remember_me: bool = True,
    user_agent: str = "",
    ip_address: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Xác thực người dùng bằng Tên đăng nhập hoặc Email + Mật khẩu.

    Trả về:
        dict | None: Gồm `token` và `user` nếu hợp lệ; None nếu sai hoặc tài khoản bị khóa.
    """
    key = identifier.strip()
    field = "email" if "@" in key else "username"
    with db_session() as conn:
        row = conn.execute(f"SELECT * FROM users WHERE {field} = ? COLLATE NOCASE", (key,)).fetchone()
    if not row or not row["is_active"] or not row["has_password"] or row["auth_provider"] != "local":
        # Keep invalid-account timing closer to a normal credential check.
        hash_password(password, salt="invalid-login-dummy-salt")
        return None
    if not verify_password(password, row["password_hash"]):
        return None
    replacement = hash_password(password) if row["password_hash"].count("$") == 1 else None
    with db_session(write=True) as conn:
        latest = conn.execute("SELECT * FROM users WHERE id=?",(row["id"],)).fetchone()
        if not latest or not latest["is_active"] or not latest["has_password"] or latest["auth_provider"] != "local" or latest["password_hash"] != row["password_hash"]:
            return None
        if replacement:
            conn.execute("UPDATE users SET password_hash=? WHERE id=?", (replacement, row["id"]))
        token = _issue_session(conn, row["id"], remember_me, user_agent, ip_address)
        updated = conn.execute("SELECT * FROM users WHERE id=?", (row["id"],)).fetchone()
        return {"token": token, "user": _public_user(updated)}


def authenticate_google(
    email: str,
    display_name: str = "",
    remember_me: bool = True,
    user_agent: str = "",
    ip_address: str = "",
) -> Dict[str, Any]:
    """Legacy unverified email login is intentionally disabled."""
    raise ValueError("Đăng nhập Google chưa được cấu hình xác thực an toàn.")


def register_student(
    username: str,
    password: str,
    display_name: str,
    email: str,
    user_agent: str = "",
    ip_address: str = "",
    remember_me: bool = False,
) -> Dict[str, Any]:
    """Đăng ký tài khoản sinh viên mới và tự động phát hành phiên đăng nhập."""
    clean_user, clean_email, display_name = validate_identity(username, email, display_name)
    validate_password(password)
    with db_session(write=True) as conn:
        if conn.execute("SELECT 1 FROM users WHERE username = ? COLLATE NOCASE", (clean_user,)).fetchone():
            raise ValueError("Tên đăng nhập này đã tồn tại.")
        if conn.execute("SELECT 1 FROM users WHERE email = ? COLLATE NOCASE", (clean_email,)).fetchone():
            raise ValueError("Email này đã được đăng ký cho tài khoản khác.")

        cur = conn.execute(
            """
            INSERT INTO users (
                username, email, password_hash, role, display_name,
                auth_provider, has_password, avatar_url, theme_preset, theme_opacity, created_at
            ) VALUES (?, ?, ?, 'student', ?, 'local', 1, 'preset:blue', 'bdu', 75, ?)
            """,
            (clean_user, clean_email, hash_password(password), display_name.strip() or clean_user, utc_now()),
        )
        user_id = cur.lastrowid
        token = _issue_session(conn, user_id, remember_me, user_agent, ip_address)
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return {"token": token, "user": _public_user(row)}


def get_user_by_token(raw_token: Optional[str]) -> Optional[Dict[str, Any]]:
    """
    Tra cứu người dùng từ Bearer token thô.
    Kiểm tra phiên chưa bị thu hồi (`revoked_at IS NULL`), chưa hết hạn và tài khoản còn hoạt động.
    """
    if not raw_token:
        return None
    token_digest = hash_token(raw_token)
    now = utc_now()
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT u.* FROM users u
            JOIN user_sessions s ON s.user_id = u.id
            WHERE s.token_hash = ?
              AND s.revoked_at IS NULL
              AND s.expires_at > ?
              AND u.is_active = 1
            """,
            (token_digest, now),
        ).fetchone()
        return _public_user(row) if row else None


def revoke_token(raw_token: str) -> None:
    """Thu hồi phiên đăng nhập hiện tại (khi người dùng bấm Đăng xuất)."""
    with db_session(write=True) as conn:
        conn.execute(
            "UPDATE user_sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
            (utc_now(), hash_token(raw_token)),
        )


def update_profile(
    user_id: int,
    display_name: Optional[str] = None,
    email: Optional[str] = None,
    avatar: Optional[str] = None,
    theme_preset: Optional[str] = None,
    theme_opacity: Optional[int] = None,
    old_password: Optional[str] = None,
    new_password: Optional[str] = None,
    current_token: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Cập nhật thông tin cá nhân, ảnh đại diện, chủ đề màu, độ rõ hiệu ứng động và mật khẩu.
    Lưu ý: Tên đăng nhập (`username`) bị khóa cứng, không cho phép chỉnh sửa.
    """
    with db_session(write=True) as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            raise ValueError("Không tìm thấy tài khoản.")

        updates: List[str] = []
        params: List[Any] = []

        if not row["is_active"]:
            raise ValueError("Tài khoản không còn hoạt động.")
        if current_token and not conn.execute("SELECT 1 FROM user_sessions WHERE user_id=? AND token_hash=? AND revoked_at IS NULL AND expires_at>?",(user_id, hash_token(current_token),utc_now())).fetchone():
            raise ValueError("Phiên đăng nhập không còn hợp lệ. Vui lòng đăng nhập lại.")
        if display_name is not None:
            clean_name = display_name.strip()
            if not clean_name or len(clean_name)>80 or any(ord(c)<32 for c in clean_name):
                raise ValueError("Tên hiển thị phải có từ 1 đến 80 ký tự.")
            updates.append("display_name = ?")
            params.append(clean_name)
        # Email is a login identifier; never change it without verified ownership.
        if email is not None and email.strip().lower() != row["email"].lower():
            raise ValueError("Chưa hỗ trợ đổi email tự động. Vui lòng liên hệ quản trị viên để xác minh.")
        if avatar is not None and avatar != row["avatar_url"]:
            validate_avatar(avatar)
            updates.append("avatar_url = ?")
            params.append(avatar)
        if theme_preset is not None:
            if theme_preset not in THEMES:
                raise ValueError("Chủ đề giao diện không hợp lệ.")
            updates.append("theme_preset = ?")
            params.append(theme_preset)
        if theme_opacity is not None:
            updates.append("theme_opacity = ?")
            params.append(min(100, max(10, int(theme_opacity))))

        if new_password is not None:
            validate_password(new_password)
            if not row["has_password"] or row["auth_provider"] != "local":
                raise ValueError("Vui lòng liên hệ quản trị viên để xác minh và khôi phục tài khoản.")
            if not old_password or not verify_password(old_password, row["password_hash"]):
                raise ValueError("Mật khẩu cũ không chính xác.")
            if verify_password(new_password, row["password_hash"]):
                raise ValueError("Mật khẩu mới phải khác mật khẩu hiện tại.")
            updates.extend(["password_hash = ?", "has_password = 1"])
            params.append(hash_password(new_password))
            conn.execute("UPDATE user_sessions SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL AND token_hash != ?",
                         (utc_now(), user_id, hash_token(current_token) if current_token else ""))
        if updates:
            params.append(user_id)
            conn.execute(f"UPDATE users SET {', '.join(updates)} WHERE id = ?", params)

        updated = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _public_user(updated)


# --- Nhóm hàm dành cho Trang Quản trị Users ---

def list_users_for_admin(search_q: str = "", role_filter: str = "all") -> List[Dict[str, Any]]:
    """Liệt kê tài khoản kèm thống kê số phiên chat, số lượt hỏi và số phiên đăng nhập đang hoạt động."""
    now = utc_now()
    with db_session() as conn:
        clauses = []
        params: List[Any] = [now]
        if role_filter and role_filter != "all":
            clauses.append("u.role = ?")
            params.append(role_filter)
        if search_q.strip():
            like = f"%{search_q.strip()}%"
            clauses.append("(u.username LIKE ? OR u.display_name LIKE ? OR u.email LIKE ?)")
            params.extend([like, like, like])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f"""
            SELECT u.*,
                   (SELECT COUNT(*) FROM chat_sessions cs WHERE cs.user_id = u.id AND cs.deleted_at IS NULL) AS conversation_count,
                   (SELECT COUNT(*) FROM chat_turns ct JOIN chat_sessions cs2 ON cs2.session_id = ct.session_id WHERE cs2.user_id = u.id) AS turn_count,
                   (SELECT COUNT(*) FROM user_sessions us WHERE us.user_id = u.id AND us.revoked_at IS NULL AND us.expires_at > ?) AS active_session_count
            FROM users u
            {where_sql}
            ORDER BY CASE u.role WHEN 'admin' THEN 0 WHEN 'content_editor' THEN 1 ELSE 2 END, u.id DESC
            """,
            params,
        ).fetchall()

        out: List[Dict[str, Any]] = []
        for r in rows:
            item = _public_user(r)
            item["conversation_count"] = r["conversation_count"]
            item["turn_count"] = r["turn_count"]
            item["active_session_count"] = r["active_session_count"]
            out.append(item)
        return out


def create_user_by_admin(
    username: str,
    email: str,
    display_name: str,
    password: str,
    role: str = "student",
    student_id: str = "",
) -> Dict[str, Any]:
    """Cho phép Admin tạo trực tiếp tài khoản mới (Sinh viên, Biên tập viên hoặc Admin)."""
    clean_user, clean_email, display_name = validate_identity(username, email, display_name)
    validate_password(password)
    if role not in {"student", "content_editor", "admin"}:
        raise ValueError("Vai trò không hợp lệ.")
    with db_session(write=True) as conn:
        if conn.execute("SELECT 1 FROM users WHERE username = ? COLLATE NOCASE", (clean_user,)).fetchone():
            raise ValueError("Tên đăng nhập đã tồn tại.")
        if conn.execute("SELECT 1 FROM users WHERE email = ? COLLATE NOCASE", (clean_email,)).fetchone():
            raise ValueError("Email đã tồn tại.")
        cur = conn.execute(
            """
            INSERT INTO users (
                username, email, password_hash, role, display_name, student_id,
                auth_provider, has_password, avatar_url, theme_preset, theme_opacity, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'local', 1, ?, 'bdu', 75, ?)
            """,
            (
                clean_user,
                clean_email,
                hash_password(password),
                role,
                display_name.strip() or clean_user,
                student_id.strip(),
                "preset:shield" if role == "admin" else "preset:blue",
                utc_now(),
            ),
        )
        row = conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _public_user(row)


def update_user_role(user_id: int, new_role: str) -> Dict[str, Any]:
    """Thay đổi vai trò của tài khoản (chặn hạ quyền tài khoản 'admin' mặc định)."""
    if new_role not in {"student", "content_editor", "admin"}:
        raise ValueError("Vai trò không hợp lệ.")
    with db_session(write=True) as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            raise ValueError("Không tìm thấy tài khoản.")
        if row["username"].lower() == "admin" and new_role != "admin":
            raise ValueError("Không thể thay đổi vai trò của tài khoản quản trị mặc định.")
        conn.execute("UPDATE users SET role = ? WHERE id = ?", (new_role, user_id))
        updated = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _public_user(updated)


def toggle_user_active(user_id: int) -> Dict[str, Any]:
    """Khóa hoặc mở khóa tài khoản; khi khóa sẽ thu hồi toàn bộ phiên đăng nhập đang mở."""
    with db_session(write=True) as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            raise ValueError("Không tìm thấy tài khoản.")
        if row["username"].lower() == "admin":
            raise ValueError("Không thể khóa tài khoản quản trị mặc định.")
        next_state = 0 if row["is_active"] else 1
        conn.execute("UPDATE users SET is_active = ? WHERE id = ?", (next_state, user_id))
        if next_state == 0:
            conn.execute(
                "UPDATE user_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                (utc_now(), user_id),
            )
        updated = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _public_user(updated)


def reset_user_password(user_id: int, new_password: str) -> None:
    """Admin recovery after manual identity verification; revoke ALL sessions."""
    validate_password(new_password)
    with db_session(write=True) as conn:
        cur = conn.execute("UPDATE users SET password_hash=?, has_password=1, auth_provider='local' WHERE id=?",
                           (hash_password(new_password), user_id))
        if cur.rowcount != 1:
            raise ValueError("Không tìm thấy tài khoản.")
        conn.execute("UPDATE user_sessions SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL", (utc_now(), user_id))


def revoke_other_sessions(user_id: int, token: str) -> int:
    with db_session(write=True) as conn:
        return conn.execute("UPDATE user_sessions SET revoked_at=? WHERE user_id=? AND token_hash!=? AND revoked_at IS NULL",
                            (utc_now(),user_id,hash_token(token))).rowcount


def revoke_own_session(user_id: int, session_prefix: str, token: str) -> bool:
    if not re.fullmatch(r"[0-9a-f]{12}",session_prefix):
        return False
    with db_session(write=True) as conn:
        return conn.execute("UPDATE user_sessions SET revoked_at=? WHERE user_id=? AND substr(token_hash,1,12)=? AND token_hash!=? AND revoked_at IS NULL",
                            (utc_now(), user_id, session_prefix, hash_token(token))).rowcount == 1


def list_user_active_sessions(user_id: int) -> List[Dict[str, Any]]:
    """Xem các phiên đăng nhập đang hoạt động của một tài khoản."""
    now = utc_now()
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT substr(token_hash, 1, 12) AS session_prefix, remember_me, user_agent, ip_address, expires_at, created_at
            FROM user_sessions
            WHERE user_id = ? AND revoked_at IS NULL AND expires_at > ?
            ORDER BY created_at DESC
            """,
            (user_id, now),
        ).fetchall()
        return [
            {
                "session_prefix": r["session_prefix"],
                "remember_me": bool(r["remember_me"]),
                "user_agent": r["user_agent"] or "Trình duyệt web",
                "ip_address": r["ip_address"] or "—",
                "expires_at": r["expires_at"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]


def revoke_all_user_sessions(user_id: int) -> int:
    """Thu hồi toàn bộ phiên đăng nhập đang hoạt động của một tài khoản."""
    with db_session(write=True) as conn:
        cur = conn.execute(
            "UPDATE user_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
            (utc_now(), user_id),
        )
        return cur.rowcount
