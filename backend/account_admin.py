"""
Tệp: backend/account_admin.py
Phân hệ: Công cụ quản trị ngoại tuyến khôi phục mật khẩu Admin
Mục đích:
    Cho phép người quản trị đặt lại mật khẩu mạnh cho tài khoản `admin` trên CSDL thật
    (khi Backend đang dừng), kèm tự động sao lưu tệp SQLite với quyền 0600 và thu hồi toàn bộ phiên cũ.
"""
import getpass
import sqlite3
from datetime import datetime, timezone
from contextlib import closing
from backend.core.app_settings import get_settings
from backend.core.account_policy import validate_password
from backend.core.security_auth import hash_password
from backend.database.sqlite_connection import db_session, utc_now


def main():
    """Điểm chạy CLI đặt lại mật khẩu tài khoản `admin` một cách an toàn và có sao lưu."""
    path = get_settings().database_path
    if not path.is_file():
        raise SystemExit('DB chưa tồn tại. Khởi tạo bằng BDU_INITIAL_ADMIN_PASSWORD khi chạy Backend lần đầu.')
    with closing(sqlite3.connect(str(path))) as source:
        user = source.execute("SELECT id FROM users WHERE username='admin' COLLATE NOCASE AND role='admin'").fetchone()
        if not user:
            raise SystemExit('Không tìm thấy tài khoản admin. Kiểm tra đúng đường dẫn DB.')
        print(f'Cơ sở dữ liệu: {path}')
        print('Chỉ tiếp tục nếu đã dừng Backend và đây đúng là DB của dự án.')
        if input('Gõ RESET để xác nhận: ') != 'RESET':
            return
        password = getpass.getpass('Mật khẩu quản trị mới: ')
        try:
            validate_password(password)
        except ValueError as exc:
            raise SystemExit(str(exc))
        if password != getpass.getpass('Nhập lại mật khẩu: '):
            raise SystemExit('Mật khẩu xác nhận không khớp.')
        backup = path.parent / 'backups' / ('before_admin_reset_' + datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f') + '.sqlite3')
        backup.parent.mkdir(parents=True, exist_ok=True)
        # Create the backup with restrictive permissions before SQLite opens it.
        backup.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(str(backup))) as dest:
            source.backup(dest)
    with db_session(write=True) as conn:
        conn.execute("UPDATE users SET password_hash=?,has_password=1,auth_provider='local',is_active=1 WHERE id=? AND role='admin'", (hash_password(password), int(user[0])))
        conn.execute("UPDATE user_sessions SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL", (utc_now(), int(user[0])))
    print(f'Đã đổi mật khẩu và thu hồi mọi phiên của admin. Bản sao lưu: {backup}')


if __name__ == '__main__':
    main()
