/**
 * Tệp: frontend/src/features/chat/ConversationTitleMenu.jsx
 * Phân hệ: Giao diện hội thoại sinh viên
 * Mục đích:
 *   Hiển thị nút tiêu đề cuộc trò chuyện kiểu ChatGPT ở góc trên bên trái khung chat
 *   với menu thả xuống gồm đúng 4 tùy chọn: Ghim, Đặt lại tên (Sửa), Tải xuống và Xóa.
 */
import React, { useState, useEffect, useRef } from 'react';
import { ChevronDown, Pin, Pencil, Download, Trash2, Check, X } from 'lucide-react';

export default function ConversationTitleMenu({
  title,
  isPinned,
  onRename,
  onTogglePin,
  onExport,
  onDelete,
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const [draftTitle, setDraftTitle] = useState(title || '');
  const wrapperRef = useRef(null);

  useEffect(() => {
    setDraftTitle(title || '');
  }, [title]);

  // Tự động đóng menu khi bấm ra ngoài hoặc nhấn phím Esc
  useEffect(() => {
    if (!menuOpen) return;
    const handleClickOutside = (e) => {
      if (wrapperRef.current && !wrapperRef.current.contains(e.target)) {
        setMenuOpen(false);
      }
    };
    const handleEsc = (e) => {
      if (e.key === 'Escape') setMenuOpen(false);
    };
    window.addEventListener('mousedown', handleClickOutside);
    window.addEventListener('keydown', handleEsc);
    return () => {
      window.removeEventListener('mousedown', handleClickOutside);
      window.removeEventListener('keydown', handleEsc);
    };
  }, [menuOpen]);

  const commitRename = () => {
    const trimmed = draftTitle.trim();
    setEditing(false);
    if (trimmed && trimmed !== title) {
      onRename(trimmed);
    } else {
      setDraftTitle(title || '');
    }
  };

  if (editing) {
    return (
      <div className="flex items-center gap-1 rounded-xl border border-bdu-300 bg-white/95 px-2.5 py-1.5 shadow-md backdrop-blur-md dark:border-bdu-700 dark:bg-slate-900/95 animate-fade-in">
        <input
          autoFocus
          type="text"
          value={draftTitle}
          onChange={(e) => setDraftTitle(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') commitRename();
            if (e.key === 'Escape') {
              setDraftTitle(title || '');
              setEditing(false);
            }
          }}
          className="w-36 sm:w-48 bg-transparent text-xs sm:text-[13px] font-semibold text-slate-900 focus:outline-none dark:text-white"
          placeholder="Tên cuộc trò chuyện..."
        />
        <button
          type="button"
          onClick={commitRename}
          title="Lưu tên"
          className="rounded-lg p-1 text-emerald-600 hover:bg-emerald-50 dark:hover:bg-emerald-950/50"
        >
          <Check className="h-4 w-4" />
        </button>
        <button
          type="button"
          onClick={() => {
            setDraftTitle(title || '');
            setEditing(false);
          }}
          title="Hủy"
          className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
        >
          <X className="h-4 w-4" />
        </button>
      </div>
    );
  }

  return (
    <div ref={wrapperRef} className="relative inline-block text-left">
      <button
        type="button"
        onClick={() => setMenuOpen((v) => !v)}
        className={`inline-flex items-center gap-1 rounded-xl px-2.5 py-1.5 text-xs sm:text-[13px] font-semibold transition-all duration-150 ${
          menuOpen
            ? 'bg-white/65 text-slate-900 shadow-sm backdrop-blur-md dark:bg-slate-800/65 dark:text-white'
            : 'bg-transparent text-slate-800/85 hover:bg-white/55 hover:text-slate-900 hover:backdrop-blur-md hover:shadow-sm dark:text-slate-100/85 dark:hover:bg-slate-800/55 dark:hover:text-white'
        }`}
      >
        {isPinned && <Pin className="h-3 w-3 shrink-0 text-bdu-600 dark:text-bdu-300 fill-current" />}
        <span className="max-w-[130px] sm:max-w-[180px] truncate">
          {title || 'Cuộc trò chuyện'}
        </span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 opacity-70 transition-transform duration-150 ${
            menuOpen ? 'rotate-180 opacity-100' : ''
          }`}
        />
      </button>

      {menuOpen && (
        <div className="absolute left-0 mt-2 w-56 origin-top-left rounded-2xl border border-slate-200/90 bg-white/95 p-1.5 shadow-xl backdrop-blur-xl dark:border-slate-700/90 dark:bg-slate-900/95 animate-scale-pop z-40">
          <button
            type="button"
            onClick={() => {
              setMenuOpen(false);
              onTogglePin();
            }}
            className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-xs sm:text-sm font-medium text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800 transition"
          >
            <Pin className={`h-4 w-4 ${isPinned ? 'text-bdu-600 dark:text-bdu-300 fill-current' : ''}`} />
            <span>{isPinned ? 'Bỏ ghim' : 'Ghim'}</span>
          </button>

          <button
            type="button"
            onClick={() => {
              setMenuOpen(false);
              setDraftTitle(title || '');
              setEditing(true);
            }}
            className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-xs sm:text-sm font-medium text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800 transition"
          >
            <Pencil className="h-4 w-4" />
            <span>Đặt lại tên</span>
          </button>

          <button
            type="button"
            onClick={() => {
              setMenuOpen(false);
              onExport();
            }}
            className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-xs sm:text-sm font-medium text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800 transition"
          >
            <Download className="h-4 w-4" />
            <span>Tải xuống</span>
          </button>

          <div className="my-1 border-t border-slate-100 dark:border-slate-800" />

          <button
            type="button"
            onClick={() => {
              setMenuOpen(false);
              onDelete();
            }}
            className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-xs sm:text-sm font-medium text-rose-600 hover:bg-rose-50 dark:text-rose-400 dark:hover:bg-rose-950/40 transition"
          >
            <Trash2 className="h-4 w-4" />
            <span>Xóa</span>
          </button>
        </div>
      )}
    </div>
  );
}
