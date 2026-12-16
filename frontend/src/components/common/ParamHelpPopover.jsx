/**
 * Tệp: frontend/src/components/common/ParamHelpPopover.jsx
 * Phân hệ: Thành phần dùng chung
 * Mục đích:
 *   Hiển thị nút dấu hỏi `?` nhỏ gọn cạnh các thông số cấu hình trong Trang Quản trị.
 *   Khi Quản trị viên bấm vào sẽ mở hộp thoại chú thích ngắn gọn bằng tiếng Việt
 *   (Ý nghĩa, Tác động, Khuyến nghị), tự động đóng khi bấm ra ngoài hoặc nhấn `Escape`.
 */
import React, { useState, useRef, useEffect } from 'react';
import { HelpCircle, X } from 'lucide-react';

export default function ParamHelpPopover({
  title,
  meaning,
  impact,
  recommended,
  align = 'left',
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const handleOutside = (e) => {
      if (rootRef.current && !rootRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    const handleKey = (e) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', handleOutside);
    document.addEventListener('keydown', handleKey);
    return () => {
      document.removeEventListener('mousedown', handleOutside);
      document.removeEventListener('keydown', handleKey);
    };
  }, [open]);

  return (
    <span ref={rootRef} className="relative inline-flex items-center align-middle">
      <button
        type="button"
        onClick={(e) => {
          e.preventDefault();
          e.stopPropagation();
          setOpen((prev) => !prev);
        }}
        aria-label={`Giải thích thông số ${title || ''}`}
        aria-expanded={open}
        title="Xem giải thích thông số"
        className={`inline-flex h-4 w-4 items-center justify-center rounded-full transition focus:outline-none focus:ring-2 focus:ring-bdu-400 ${
          open
            ? 'bg-bdu-600 text-white dark:bg-bdu-500'
            : 'text-slate-400 hover:bg-bdu-50 hover:text-bdu-600 dark:text-slate-500 dark:hover:bg-slate-800 dark:hover:text-bdu-300'
        }`}
      >
        <HelpCircle className="h-3.5 w-3.5" />
      </button>

      {open && (
        <div
          role="dialog"
          aria-label={title}
          onClick={(e) => e.stopPropagation()}
          className={`absolute top-full z-40 mt-1.5 w-72 max-w-[82vw] rounded-xl border border-slate-200 bg-white p-3 text-[11px] leading-relaxed text-slate-700 shadow-xl ring-1 ring-black/5 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 animate-fade-in ${
            align === 'right' ? 'right-0' : 'left-0'
          }`}
        >
          <div className="flex items-start justify-between gap-2 border-b border-slate-100 pb-1.5 mb-2 dark:border-slate-800">
            <span className="font-bold text-slate-900 dark:text-white">{title}</span>
            <button
              type="button"
              onClick={() => setOpen(false)}
              aria-label="Đóng chú thích"
              className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600 dark:hover:bg-slate-800"
            >
              <X className="h-3 w-3" />
            </button>
          </div>
          <div className="space-y-1.5">
            {meaning && (
              <p>
                <span className="font-semibold text-bdu-700 dark:text-bdu-300">Ý nghĩa: </span>
                {meaning}
              </p>
            )}
            {impact && (
              <p>
                <span className="font-semibold text-amber-700 dark:text-amber-300">Tác động: </span>
                {impact}
              </p>
            )}
            {recommended && (
              <p className="rounded-lg bg-slate-50 px-2 py-1 text-slate-600 dark:bg-slate-800/80 dark:text-slate-300">
                <span className="font-semibold text-emerald-700 dark:text-emerald-400">Khuyến nghị: </span>
                {recommended}
              </p>
            )}
          </div>
        </div>
      )}
    </span>
  );
}
