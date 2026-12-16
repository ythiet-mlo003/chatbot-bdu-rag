/**
 * Tệp: frontend/src/utils/formatHelpers.js
 * Phân hệ: Tiện ích định dạng & xuất tệp
 * Mục đích:
 *   Định dạng thời gian xử lý (vd: 12.04s), sinh mã `request_id` chống gửi trùng,
 *   và xuất lịch sử cuộc trò chuyện ra Markdown (.md) hoặc CSV/JSONL cho Admin.
 */

/** Định dạng số giây thành chuỗi '0.00s' (vd: '12.04s'). */
export function formatDuration(seconds) {
  const num = Number(seconds);
  if (!Number.isFinite(num) || num <= 0) return '0.00s';
  return `${num.toFixed(2)}s`;
}

/** Tạo mã định danh duy nhất gửi kèm mọi lượt hỏi để Backend chống xử lý trùng khi retry. */
export function generateRequestId() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `req_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
}

/** Tải xuống một chuỗi nội dung dưới dạng tệp văn bản bất kỳ. */
export function downloadTextFile(filename, content, mime = 'text/plain;charset=utf-8') {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

/**
 * Chuyển một phiên hội thoại thành văn bản Markdown gọn đẹp cho sinh viên lưu về máy.
 */
export function buildConversationMarkdown(title, turns) {
  const lines = [
    `# ${title || 'Cuộc trò chuyện với ChatBDU'}`,
    `> Xuất lúc: ${new Date().toLocaleString('vi-VN')}`,
    '',
  ];
  turns.forEach((turn, idx) => {
    lines.push(`## Câu hỏi ${idx + 1}`);
    lines.push(`**Sinh viên:** ${turn.question}`);
    lines.push('');
    lines.push(`**ChatBDU:**`);
    lines.push(turn.answer || '');
    const sources = turn.sources || [];
    if (sources.length > 0) {
      lines.push('');
      lines.push('**Nguồn tham khảo:**');
      sources.forEach((src) => {
        if (Array.isArray(src)) {
          lines.push(`- [${src[1]}](${src[0]})`);
        } else if (src?.url) {
          lines.push(`- [${src.title || src.url}](${src.url})`);
        }
      });
    }
    lines.push('');
    lines.push('---');
    lines.push('');
  });
  return lines.join('\n');
}
