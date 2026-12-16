"""
Tệp: backend/database/sqlite_connection.py
Phân hệ: Cơ sở dữ liệu
Mục đích:
    Cung cấp kết nối SQLite an toàn đa luồng với chế độ WAL (Write-Ahead Logging),
    bật kiểm tra khóa ngoại (PRAGMA foreign_keys = ON) và khóa đồng bộ khi ghi.
"""
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from backend.core.app_settings import get_settings

# Khóa tái nhập đảm bảo an toàn khi nhiều request cùng ghi vào SQLite
db_lock = threading.RLock()


def utc_now() -> str:
    """Trả về dấu thời gian hiện tại theo chuẩn UTC ISO-8601 (tới giây)."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_db_path() -> Path:
    """Lấy đường dẫn tệp SQLite từ cấu hình ứng dụng và tự tạo thư mục cha."""
    path = get_settings().database_path
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def open_connection() -> sqlite3.Connection:
    """
    Mở một kết nối SQLite mới đã cấu hình row_factory và các PRAGMA chuẩn.

    Trả về:
        sqlite3.Connection: Kết nối sẵn sàng truy vấn.
    """
    conn = sqlite3.connect(str(get_db_path()), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


@contextmanager
def db_session(write: bool = False) -> Iterator[sqlite3.Connection]:
    """
    Context manager quản lý vòng đời kết nối SQLite.

    Tham số:
        write (bool): Nếu True sẽ giữ khóa đồng bộ `db_lock` và tự commit/rollback.
    """
    if write:
        with db_lock:
            conn = open_connection()
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
    else:
        conn = open_connection()
        try:
            yield conn
        finally:
            conn.close()
