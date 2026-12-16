/**
 * Tệp: frontend/src/components/common/StatusToastBanner.jsx
 * Phân hệ: Thành phần dùng chung
 * Mục đích:
 *   Hiển thị thông báo trạng thái ở giữa phía trên màn hình (Thành công, Đã hủy, Lỗi)
 *   sau khi người dùng xác nhận hoặc hủy một thao tác.
 */
import React from 'react';
import { CheckCircle2, Info, XCircle } from 'lucide-react';

export default function StatusToastBanner({ notice, onClose }) {
  if (!notice) return null;

  const styles = {
    success:
      'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/90 dark:text-emerald-200',
    cancelled:
      'border-slate-200 bg-white text-slate-700 dark:border-slate-700 dark:bg-slate-800/95 dark:text-slate-200',
    error:
      'border-red-200 bg-red-50 text-red-800 dark:border-red-800 dark:bg-red-950/90 dark:text-red-200',
  };

  const Icon =
    notice.type === 'success'
      ? CheckCircle2
      : notice.type === 'error'
      ? XCircle
      : Info;

  return (
    <div className="fixed top-4 left-1/2 -translate-x-1/2 z-[80] w-[calc(100vw-2rem)] max-w-sm flex justify-center pointer-events-none safe-top">
      <div
        onClick={onClose}
        className={`pointer-events-auto animate-fade-in-up flex items-center gap-2.5 rounded-2xl border px-4 py-3 text-xs sm:text-sm font-medium shadow-xl cursor-pointer ${
          styles[notice.type] || styles.cancelled
        }`}
      >
        <Icon className="h-4 w-4 shrink-0" />
        <span>{notice.message}</span>
      </div>
    </div>
  );
}
