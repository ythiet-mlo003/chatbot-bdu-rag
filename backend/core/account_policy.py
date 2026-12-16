"""
Tệp: backend/core/account_policy.py
Phân hệ: Bảo mật tài khoản & Giới hạn tần suất đăng nhập ChatBDU
Mục đích:
    - Kiểm tra độ dài/độ mạnh mật khẩu (12–128 ký tự), định dạng tên đăng nhập/email/tên hiển thị.
    - Xác thực chặt ảnh đại diện (preset hợp lệ hoặc ảnh JPEG/PNG/WEBP thật đọc qua Pillow).
    - Giới hạn tần suất thử đăng nhập/đăng ký/đổi mật khẩu theo cửa sổ cố định trên SQLite.
"""
import base64
import binascii
import io
import re
import time
from hashlib import sha256
from PIL import Image
from fastapi import HTTPException
from backend.database.sqlite_connection import db_session

MIN_PASSWORD = 12
THEMES = {'bdu','pink','emerald','indigo','violet','sakura','autumn','snow','firefly','rain','aurora'}
AVATARS = {'preset:'+x for x in ('blue','emerald','violet','amber','rose','shield')}


def validate_password(value):
    """Kiểm tra mật khẩu hợp lệ (12–128 ký tự, không toàn khoảng trắng, tránh chuỗi quá dễ đoán)."""
    if not isinstance(value, str) or not MIN_PASSWORD <= len(value) <= 128 or not value.strip():
        raise ValueError('Mật khẩu phải từ 12 đến 128 ký tự, không được chỉ chứa khoảng trắng.')
    if value.casefold() in {'password1234','123456789012','1234567890123456','qwerty123456','admin12345678'}:
        raise ValueError('Mật khẩu quá dễ đoán. Vui lòng chọn mật khẩu khác.')


def validate_identity(username, email, display_name):
    """Chuẩn hóa và kiểm tra hợp lệ tên đăng nhập, email và tên hiển thị."""
    username, email, display_name = username.strip(), email.strip().lower(), display_name.strip()
    if not re.fullmatch(r'[A-Za-z0-9_.-]{6,32}', username):
        raise ValueError('Tên đăng nhập gồm 6–32 ký tự chữ không dấu, số, dấu chấm, gạch dưới hoặc gạch ngang.')
    if not re.fullmatch(r'[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+', email) or len(email)>120:
        raise ValueError('Vui lòng nhập địa chỉ email hợp lệ.')
    if not 1 <= len(display_name) <= 80 or any(ord(c)<32 for c in display_name):
        raise ValueError('Tên hiển thị phải có từ 1 đến 80 ký tự.')
    return username, email, display_name


def validate_avatar(value):
    """Chỉ chấp nhận preset sẵn có hoặc ảnh JPEG/PNG/WEBP thật (<= 380 KB, <= 1024 px)."""
    if value in AVATARS:
        return
    match = re.fullmatch(r'data:image/(jpeg|png|webp);base64,([A-Za-z0-9+/=]+)', value)
    if not match or len(value)>380_000:
        raise ValueError('Ảnh đại diện phải là JPEG, PNG, WEBP đã cắt hoặc mẫu có sẵn.')
    try:
        raw=base64.b64decode(match[2],validate=True)
        with Image.open(io.BytesIO(raw)) as img:
            if img.format.lower()!=match[1] or max(img.size)>1024 or min(img.size)<1 or getattr(img,'is_animated',False):
                raise ValueError('invalid image')
            img.verify()
    except (ValueError, OSError, binascii.Error, Image.DecompressionBombError):
        raise ValueError('Ảnh đại diện không hợp lệ hoặc quá lớn.') from None


def throttle(*limits):
    """
    Bộ đếm giới hạn tần suất lưu bền vững trong bảng SQLite `auth_rate_limits`
    (không lưu định danh thô). Mỗi phần tử là `(scope, identity, maximum, window_seconds)`.
    """
    now=int(time.time())
    with db_session(write=True) as conn:
        conn.execute('DELETE FROM auth_rate_limits WHERE expires_at <= ?', (now,))
        keys=[]
        for scope, identity, maximum, seconds in limits:
            key=sha256((scope+'\0'+identity.casefold()).encode()).hexdigest()
            row=conn.execute('SELECT attempts, expires_at FROM auth_rate_limits WHERE bucket_key=?',(key,)).fetchone()
            if row and row['attempts']>=maximum:
                raise HTTPException(429, 'Bạn thao tác quá nhiều lần. Vui lòng thử lại sau.',headers={'Retry-After':str(max(1,row['expires_at']-now))})
            keys.append((key, now+seconds))
        for key, expires in keys:
            conn.execute('INSERT INTO auth_rate_limits(bucket_key,attempts,expires_at) VALUES (?,1,?) ON CONFLICT(bucket_key) DO UPDATE SET attempts=attempts+1',(key,expires))
