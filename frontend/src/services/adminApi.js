/**
 * Tệp: frontend/src/services/adminApi.js
 * Phân hệ: Dịch vụ API Quản trị Admin
 * Mục đích:
 *   Tập trung toàn bộ lời gọi API cho 8 tab Quản trị Admin:
 *   Thống kê, Xử lý Phản hồi, Cấu hình Hybrid Retrieval v1.0, Tùy biến UI, Prompt Versioning,
 *   Kho tri thức & Upload PDF/DOCX, Nhật ký truy xuất và Quản lý tài khoản/Audit Logs.
 */
import { apiRequest } from './apiClient';

export const adminApi = {
  // Thống kê & Giám sát
  getDashboard: (token, days = 30) =>
    apiRequest(`/api/v1/admin/dashboard?days=${days}`, { token }),
  getSystemStatus: (token, withHash = false) =>
    apiRequest(`/api/v1/admin/system-status?with_hash=${withHash}`, { token }),
  getLogs: (token, { status = 'all', campus = 'all', topic = 'all', q = '', limit = 80 } = {}) => {
    const params = new URLSearchParams({ status, campus, topic, q, limit: String(limit) });
    return apiRequest(`/api/v1/admin/logs?${params.toString()}`, { token });
  },

  // Xử lý Phản hồi
  getFeedbacks: (token, { rating = 'all', review_status = 'all', limit = 100 } = {}) => {
    const params = new URLSearchParams({ rating, review_status, limit: String(limit) });
    return apiRequest(`/api/v1/admin/feedbacks?${params.toString()}`, { token });
  },
  reviewFeedback: (token, feedbackId, reviewStatus) =>
    apiRequest(`/api/v1/admin/feedbacks/${feedbackId}`, {
      method: 'PATCH',
      token,
      body: { review_status: reviewStatus },
    }),

  // Cấu hình hệ thống & Hybrid Retrieval v1.0
  getConfig: (token) => apiRequest('/api/v1/admin/config', { token }),
  updateConfig: (token, payload) =>
    apiRequest('/api/v1/admin/config', { method: 'PUT', token, body: payload }),
  resetRetrievalDefaults: (token) =>
    apiRequest('/api/v1/admin/config/reset-retrieval', { method: 'POST', token }),
  resetLlmDefaults: (token) =>
    apiRequest('/api/v1/admin/config/reset-llm', { method: 'POST', token }),
  reloadRetriever: (token) =>
    apiRequest('/api/v1/admin/reload-retriever', { method: 'POST', token }),

  // Prompt Studio (Versioning & Rollback)
  listPrompts: (token, promptKey = '') =>
    apiRequest(`/api/v1/admin/prompts${promptKey ? `?prompt_key=${promptKey}` : ''}`, { token }),
  createPromptVersion: (token, payload) =>
    apiRequest('/api/v1/admin/prompts', { method: 'POST', token, body: payload }),
  activatePromptVersion: (token, promptId) =>
    apiRequest(`/api/v1/admin/prompts/${promptId}/activate`, { method: 'POST', token }),
  resetPromptsDefault: (token) =>
    apiRequest('/api/v1/admin/prompts/reset', { method: 'POST', token }),

  // Câu hỏi chủ đề khởi đầu
  replaceStarterPrompts: (token, items) =>
    apiRequest('/api/v1/admin/starter-prompts', { method: 'PUT', token, body: { items } }),
  resetStarterPrompts: (token) =>
    apiRequest('/api/v1/admin/starter-prompts/reset', { method: 'POST', token }),

  // Kho tri thức & Phiên bản dữ liệu
  listVersions: (token) => apiRequest('/api/v1/admin/data/versions', { token }),
  createVersion: (token, payload) =>
    apiRequest('/api/v1/admin/data/versions', { method: 'POST', token, body: payload }),
  activateVersion: (token, versionTag) =>
    apiRequest(`/api/v1/admin/data/versions/${encodeURIComponent(versionTag)}/activate`, {
      method: 'POST',
      token,
    }),
  listDocuments: (token, { version = 'all', campus = 'all', doc_type = 'all', q = '' } = {}) => {
    const params = new URLSearchParams({ version, campus, doc_type, q });
    return apiRequest(`/api/v1/admin/data/documents?${params.toString()}`, { token });
  },
  getDocumentChunks: (token, docId) =>
    apiRequest(`/api/v1/admin/data/documents/${docId}/chunks`, { token }),
  uploadDocument: (token, formData) =>
    apiRequest('/api/v1/admin/data/upload', { method: 'POST', token, body: formData }),
  reindexDocument: (token, docId) =>
    apiRequest(`/api/v1/admin/data/documents/${docId}/reindex`, { method: 'POST', token }),
  reindexCorpus: (token) =>
    apiRequest('/api/v1/admin/data/reindex', { method: 'POST', token }),
  deleteDocument: (token, docId) =>
    apiRequest(`/api/v1/admin/data/documents/${docId}`, { method: 'DELETE', token }),

  // Người dùng, Phiên đăng nhập & Nhật ký tác động
  listUsers: (token, { q = '', role = 'all' } = {}) => {
    const params = new URLSearchParams({ q, role });
    return apiRequest(`/api/v1/admin/users?${params.toString()}`, { token });
  },
  createUser: (token, payload) =>
    apiRequest('/api/v1/admin/users', { method: 'POST', token, body: payload }),
  changeUserRole: (token, userId, role) =>
    apiRequest(`/api/v1/admin/users/${userId}/role`, {
      method: 'PATCH',
      token,
      body: { role },
    }),
  toggleUserActive: (token, userId) =>
    apiRequest(`/api/v1/admin/users/${userId}/toggle`, { method: 'POST', token }),
  resetUserPassword: (token, userId, newPassword) =>
    apiRequest(`/api/v1/admin/users/${userId}/reset-password`, {
      method: 'POST',
      token,
      body: { new_password: newPassword },
    }),
  getUserSessions: (token, userId) =>
    apiRequest(`/api/v1/admin/users/${userId}/sessions`, { token }),
  revokeUserSessions: (token, userId) =>
    apiRequest(`/api/v1/admin/users/${userId}/revoke-sessions`, { method: 'POST', token }),
  getAuditLogs: (token, limit = 100) =>
    apiRequest(`/api/v1/admin/audit-logs?limit=${limit}`, { token }),
};
