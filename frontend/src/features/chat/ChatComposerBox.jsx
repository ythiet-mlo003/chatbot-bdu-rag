/**
 * Tệp: frontend/src/features/chat/ChatComposerBox.jsx
 * Phân hệ: Giao diện hội thoại sinh viên
 * Mục đích:
 *   Khung nhập câu hỏi cố định ở đáy màn hình chat: tự động co giãn chiều cao textarea,
 *   nút Gửi căn giữa theo chiều dọc (yêu cầu UI), nút Dừng khi đang tải, khóa nhập liệu nếu Admin
 *   tắt chế độ hỏi đáp dành cho khách chưa đăng nhập, và dòng cảnh báo pháp lý từ cấu hình hệ thống.
 */
import React, { useRef, useEffect } from 'react';
import { Send, StopCircle, Lock } from 'lucide-react';

const DEFAULT_DISCLAIMER =
  'Thông tin tham khảo từ tài liệu công bố của Trường Đại Học Bình Dương. Vui lòng đối chiếu nguồn chính thức và không cung cấp thông tin cá nhân.';

export default function ChatComposerBox({
  value,
  onChange,
  onSend,
  onCancel,
  loading,
  guestLocked,
  onOpenAuth,
  disclaimerText,
  centered = false,
}) {
  const textareaRef = useRef(null);
  const prevLoadingRef = useRef(Boolean(loading));

  // Tự động điều chỉnh chiều cao ô nhập khi người dùng gõ nhiều dòng; luôn khóa tối thiểu 40px khớp nút Gửi/Dừng
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = '40px';
    if (value) {
      el.style.height = `${Math.min(Math.max(el.scrollHeight, 40), 148)}px`;
    }
  }, [value]);

  // Khi phản hồi vừa xong (loading: true -> false), giữ con trỏ tại thanh nhập nếu không có modal đang mở
  useEffect(() => {
    const wasLoading = prevLoadingRef.current;
    prevLoadingRef.current = Boolean(loading);
    if (wasLoading && !loading && !guestLocked) {
      const hasDialog = Boolean(document.querySelector('[role="dialog"]'));
      const activeTag = document.activeElement?.tagName;
      if (!hasDialog && (!activeTag || activeTag === 'BODY')) {
        requestAnimationFrame(() => textareaRef.current?.focus({ preventScroll: true }));
      }
    }
  }, [loading, guestLocked]);

  // Gửi câu hỏi và giữ nguyên con trỏ chuột/focus ngay trong ô nhập
  const triggerSend = () => {
    if (loading || !value.trim() || guestLocked) return;
    onSend();
    requestAnimationFrame(() => textareaRef.current?.focus({ preventScroll: true }));
  };

  const handleKeyDown = (e) => {
    // Enter để gửi, Shift+Enter để xuống dòng; bỏ qua nếu đang gõ bộ gõ tiếng Việt (isComposing)
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      triggerSend();
    }
  };

  return (
    <div
      className={`pointer-events-none absolute inset-x-0 bottom-0 z-20 px-3 pb-3 sm:px-6 safe-bottom transition-all duration-500 ease-[cubic-bezier(0.22,1,0.36,1)] ${
        centered
          ? '-translate-y-[34vh] sm:-translate-y-[38vh] pt-4 bg-transparent'
          : 'translate-y-0 pt-10 bg-gradient-to-t from-slate-50/95 via-slate-50/75 to-transparent dark:from-slate-950/95 dark:via-slate-950/75 dark:to-transparent'
      }`}
    >
      <div className="pointer-events-auto mx-auto max-w-4xl">
        {guestLocked ? (
          /* Khi Admin tắt quyền hỏi đáp cho khách (allow_guest_chat = false) */
          <div className="flex flex-col sm:flex-row items-center justify-between gap-3 rounded-3xl border border-amber-200/90 bg-amber-50/90 backdrop-blur-xl px-4 py-3 text-sm text-amber-900 shadow-lg dark:border-amber-800/80 dark:bg-amber-950/80 dark:text-amber-200">
            <div className="flex items-center gap-2">
              <Lock className="h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
              <span>Quản trị viên yêu cầu đăng nhập tài khoản sinh viên BDU để sử dụng trợ lý.</span>
            </div>
            <button
              type="button"
              onClick={onOpenAuth}
              className="shrink-0 rounded-full bdu-gradient px-4 py-2 text-xs font-semibold text-white shadow-sm hover:opacity-95 transition"
            >
              Đăng nhập ngay
            </button>
          </div>
        ) : (
          /* Khung nhập câu hỏi nổi kính mờ kiểu Gemini */
          <div className="flex items-center gap-2 rounded-[28px] border border-slate-200/80 bg-white/80 backdrop-blur-xl pl-5 pr-2.5 py-2 shadow-[0_8px_30px_rgba(15,23,42,0.08)] transition focus-within:border-bdu-400 focus-within:bg-white/95 focus-within:ring-2 focus-within:ring-bdu-500/20 dark:border-slate-700/80 dark:bg-slate-900/75 dark:shadow-[0_8px_30px_rgba(0,0,0,0.35)] dark:focus-within:border-bdu-500 dark:focus-within:bg-slate-900/95">
            <textarea
              ref={textareaRef}
              rows={1}
              value={value}
              onChange={(e) => onChange(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder={loading ? 'Đang trả lời... Bạn có thể nhập tiếp câu hỏi' : 'Nhập câu hỏi...'}
              className="min-h-[40px] max-h-36 flex-1 resize-none bg-transparent py-2 text-[15px] leading-6 text-slate-900 placeholder:text-slate-400 focus:outline-none dark:text-slate-100 dark:placeholder:text-slate-500"
            />

            {loading ? (
              <button
                type="button"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => {
                  onCancel();
                  requestAnimationFrame(() => textareaRef.current?.focus({ preventScroll: true }));
                }}
                title="Dừng xử lý"
                aria-label="Dừng xử lý"
                className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bdu-gradient text-white shadow-sm hover:opacity-95 transition active:scale-95"
              >
                <StopCircle className="h-5 w-5" />
              </button>
            ) : (
              <button
                type="button"
                onMouseDown={(e) => e.preventDefault()}
                onClick={triggerSend}
                disabled={!value.trim()}
                title="Gửi câu hỏi"
                aria-label="Gửi câu hỏi"
                className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-full transition ${
                  value.trim()
                    ? 'bdu-gradient text-white shadow-sm hover:opacity-95 active:scale-95'
                    : 'bg-slate-200/80 text-slate-400 cursor-not-allowed dark:bg-slate-800 dark:text-slate-500'
                }`}
              >
                <Send className="h-4 w-4" />
              </button>
            )}
          </div>
        )}

        <p
          className={`text-center text-[11px] leading-snug text-slate-500/90 dark:text-slate-400/90 transition-all duration-300 ${
            centered
              ? 'mt-0 max-h-0 opacity-0 overflow-hidden pointer-events-none'
              : 'mt-2 max-h-12 opacity-100'
          }`}
        >
          {disclaimerText || DEFAULT_DISCLAIMER}
        </p>
      </div>
    </div>
  );
}
