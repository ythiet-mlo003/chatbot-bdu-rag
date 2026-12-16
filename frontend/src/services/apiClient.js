/**
 * Tệp: frontend/src/services/apiClient.js
 * Phân hệ: Giao tiếp API tập trung
 * Mục đích:
 *   Cung cấp hàm gọi HTTP chuẩn REST tới `/api/v1/...`, tự động gắn Bearer Token
 *   và chuẩn hóa thông báo lỗi trả về từ FastAPI.
 */

export function buildAuthHeaders(token, isJson = true) {
  const headers = {};
  if (isJson) headers['Content-Type'] = 'application/json';
  if (token) headers.Authorization = `Bearer ${token}`;
  return headers;
}

/**
 * Gọi API JSON và tự động parse lỗi chi tiết từ server.
 */
export async function apiRequest(url, { method = 'GET', token = '', body = null, signal = null } = {}) {
  const isFormData = typeof FormData !== 'undefined' && body instanceof FormData;
  const res = await fetch(url, {
    method,
    credentials: 'same-origin',
    headers: buildAuthHeaders(token, !isFormData),
    body: body ? (isFormData ? body : JSON.stringify(body)) : undefined,
    signal,
  });

  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const invalidField = Array.isArray(data?.detail) ? data.detail[0]?.loc?.at(-1) : null;
    const fields = {username:'Tên đăng nhập',email:'Email',display_name:'Họ và tên',password:'Mật khẩu',old_password:'Mật khẩu cũ',new_password:'Mật khẩu mới',avatar:'Ảnh đại diện',theme_preset:'Chủ đề',theme_opacity:'Độ rõ hiệu ứng'};
    const validationMessage = invalidField ? `${fields[invalidField] || 'Thông tin nhập'} không hợp lệ hoặc không đúng độ dài yêu cầu.` : '';
    const retryAfter = Number(res.headers.get('Retry-After'));
    const msg =
      (res.status === 429 && retryAfter > 0 ? `Bạn đã thao tác quá nhiều lần. Hãy thử lại sau khoảng ${Math.ceil(retryAfter/60)} phút.` : '') ||
      validationMessage ||
      (typeof data?.detail === 'string' && data.detail) ||
      data?.detail?.message ||
      data?.message ||
      `Lỗi máy chủ (HTTP ${res.status})`;
    const err = new Error(msg);
    err.status = res.status;
    throw err;
  }
  return data;
}
