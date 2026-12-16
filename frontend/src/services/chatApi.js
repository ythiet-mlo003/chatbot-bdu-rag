/**
 * Tệp: frontend/src/services/chatApi.js
 * Phân hệ: Dịch vụ API Hội thoại & Phản hồi
 * Mục đích:
 *   Gọi API cấu hình công khai, quản lý phiên hội thoại (tạo, tìm kiếm, đổi tên, ghim, xóa),
 *   gửi câu hỏi qua SSE stream (hỗ trợ AbortController hủy ngang & request_id idempotent) và gửi Feedback.
 */
import { apiRequest, buildAuthHeaders } from './apiClient';

export const chatApi = {
  getPublicConfig: () => apiRequest('/api/v1/config'),

  createSession: (token, title = 'Cuộc trò chuyện mới', defaultCampusScope = '') =>
    apiRequest('/api/v1/sessions', {
      method: 'POST',
      token,
      body: { title, default_campus_scope: defaultCampusScope },
    }),

  listSessions: (token, searchQuery = '') => {
    const qs = searchQuery.trim() ? `?q=${encodeURIComponent(searchQuery.trim())}` : '';
    return apiRequest(`/api/v1/sessions${qs}`, { token });
  },

  getSessionHistory: (token, sessionId) =>
    apiRequest(`/api/v1/sessions/${encodeURIComponent(sessionId)}/history`, { token }),

  patchSession: (token, sessionId, payload) =>
    apiRequest(`/api/v1/sessions/${encodeURIComponent(sessionId)}`, {
      method: 'PATCH',
      token,
      body: payload,
    }),

  deleteSession: (token, sessionId) =>
    apiRequest(`/api/v1/sessions/${encodeURIComponent(sessionId)}`, {
      method: 'DELETE',
      token,
    }),

  claimGuestSessions: (token) =>
    apiRequest('/api/v1/sessions/claim-guest', {
      method: 'POST',
      token,
    }),

  cancelChat: (token, { sessionId, requestId }) =>
    apiRequest('/api/v1/chat/cancel', {
      method: 'POST',
      token,
      body: { session_id: sessionId, request_id: requestId },
    }),

  submitFeedback: (token, payload) =>
    apiRequest('/api/v1/feedback', { method: 'POST', token, body: payload }),

  /**
   * Gửi câu hỏi tới `/api/v1/chat/stream` và đọc từng sự kiện tiến trình SSE.
   *
   * @param {object} params - Gồm token, message, sessionId, requestId, defaultScope, signal, onStage.
   * @returns {Promise<object>} Kết quả JSON đầy đủ của lượt trả lời.
   */
  async streamChat({ token, message, sessionId, requestId, defaultScope, signal, onStage }) {
    const response = await fetch('/api/v1/chat/stream', {
      method: 'POST',
      credentials: 'same-origin',
      headers: buildAuthHeaders(token, true),
      signal,
      body: JSON.stringify({
        message,
        session_id: sessionId || null,
        request_id: requestId,
        default_scope: defaultScope || null,
      }),
    });

    if (!response.ok || !response.body) {
      const errData = await response.json().catch(() => ({}));
      const msg =
        (typeof errData?.detail === 'string' && errData.detail) ||
        `Lỗi kết nối máy chủ (HTTP ${response.status})`;
      throw new Error(msg);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';
    let finalResult = null;

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const blocks = buffer.split('\n\n');
      buffer = blocks.pop() || '';

      for (const block of blocks) {
        if (!block.trim()) continue;
        let eventType = 'message';
        let dataLine = '';
        for (const line of block.split('\n')) {
          if (line.startsWith('event:')) eventType = line.slice(6).trim();
          else if (line.startsWith('data:')) dataLine += line.slice(5).trim();
        }
        if (!dataLine) continue;
        const payload = JSON.parse(dataLine);

        if (eventType === 'stage' && onStage) {
          onStage(payload);
        } else if (eventType === 'result') {
          finalResult = payload;
        } else if (eventType === 'cancelled') {
          const cancelErr = new Error(payload.message || 'Đã dừng xử lý yêu cầu.');
          cancelErr.name = 'AbortError';
          throw cancelErr;
        } else if (eventType === 'error') {
          throw new Error(payload.message || 'Hệ thống không thể xử lý câu hỏi này.');
        }
      }
    }

    if (!finalResult) {
      throw new Error('Luồng phản hồi bị ngắt trước khi nhận kết quả.');
    }
    return finalResult;
  },
};
