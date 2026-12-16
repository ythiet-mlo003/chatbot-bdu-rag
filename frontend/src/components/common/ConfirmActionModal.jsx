/**
 * Tệp: frontend/src/components/common/ConfirmActionModal.jsx
 * Phân hệ: Thành phần dùng chung
 * Mục đích:
 *   Hiển thị hộp thoại xác nhận (Xác nhận / Hủy) cho mọi thao tác thay đổi quan trọng
 *   trước khi gọi API lưu dữ liệu hoặc xóa.
 */
import React from 'react';
import { AlertTriangle } from 'lucide-react';

/**
 * Hộp thoại xác nhận thao tác.
 *
 * @param {object} props
 * @param {object|null} props.dialog - Thông tin hộp thoại ({ title, message, confirmText, cancelText, variant }).
 * @param {Function} props.onConfirm - Hàm thực thi khi người dùng bấm Xác nhận.
 * @param {Function} props.onCancel - Hàm đóng và báo trạng thái Đã hủy.
 */
export default function ConfirmActionModal({ dialog, onConfirm, onCancel }) {
  if (!dialog) return null;
  const isDanger = dialog.variant === 'danger';

  return (
    <div className="fixed inset-0 z-[70] flex items-center justify-center p-4 animate-fade-in">
      <div
        className="fixed inset-0 bg-slate-900/55 backdrop-blur-[2px]"
        onClick={onCancel}
      />
      <div className="relative z-10 w-full max-w-sm rounded-3xl border border-slate-200 bg-white p-6 shadow-2xl dark:border-slate-800 dark:bg-slate-900 animate-scale-pop">
        <div className="flex items-start gap-3.5">
          <div
            className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl ${
              isDanger
                ? 'bg-red-50 text-red-600 dark:bg-red-950/60 dark:text-red-400'
                : 'bg-bdu-50 text-bdu-700 dark:bg-bdu-900/50 dark:text-bdu-300'
            }`}
          >
            <AlertTriangle className="h-5 w-5" />
          </div>
          <div className="min-w-0 flex-1">
            <h3 className="text-base font-bold text-slate-900 dark:text-white">
              {dialog.title || 'Xác nhận thao tác'}
            </h3>
            <p className="mt-1 text-xs sm:text-sm leading-relaxed text-slate-600 dark:text-slate-400">
              {dialog.message || 'Bạn có chắc chắn muốn thực hiện thay đổi này không?'}
            </p>
          </div>
        </div>

        <div className="mt-6 flex items-center justify-end gap-2.5">
          <button
            type="button"
            onClick={onCancel}
            className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700 transition"
          >
            {dialog.cancelText || 'Hủy'}
          </button>
          <button
            type="button"
            onClick={onConfirm}
            className={`rounded-xl px-4 py-2 text-xs font-semibold text-white shadow-sm transition active:scale-[0.98] ${
              isDanger
                ? 'bg-red-600 hover:bg-red-700'
                : 'bdu-gradient bdu-gradient-hover'
            }`}
          >
            {dialog.confirmText || 'Xác nhận'}
          </button>
        </div>
      </div>
    </div>
  );
}
