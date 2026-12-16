/**
 * Tệp: frontend/src/services/authApi.js
 * Phân hệ: Dịch vụ API Tài khoản
 * Mục đích:
 *   Đóng gói toàn bộ lời gọi xác thực: đăng nhập thường, đăng nhập Google, đăng ký,
 *   đăng xuất, lấy hồ sơ hiện tại và lưu cài đặt cá nhân hóa.
 */
import { apiRequest } from './apiClient';

export const authApi = {
  login: (payload) => apiRequest('/api/v1/auth/login', { method: 'POST', body: payload }),
  register: (payload) => apiRequest('/api/v1/auth/register', { method: 'POST', body: payload }),
  logout: (token) => apiRequest('/api/v1/auth/logout', { method: 'POST', token }),
  getMe: (token) => apiRequest('/api/v1/auth/me', { token }),
  listSessions: (token) => apiRequest('/api/v1/auth/sessions', { token }),
  revokeSession: (token, prefix) => apiRequest(`/api/v1/auth/sessions/${encodeURIComponent(prefix)}`, { method: 'DELETE', token }),
  revokeOthers: (token) => apiRequest('/api/v1/auth/sessions/revoke-others', { method: 'POST', token }),
  updateProfile: (token, payload) =>
    apiRequest('/api/v1/auth/profile', { method: 'PUT', token, body: payload }),
};
