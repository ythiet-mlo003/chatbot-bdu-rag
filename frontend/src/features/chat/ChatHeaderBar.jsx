/**
 * Tệp: frontend/src/features/chat/ChatHeaderBar.jsx
 * Phân hệ: Giao diện hội thoại sinh viên
 * Mục đích:
 *   Thanh điều khiển tối giản phía trên màn hình chào (nút mở Sidebar trên Mobile/Desktop,
 *   nút chuyển nhanh sang Trang Quản trị cho Admin và nút tạo Cuộc trò chuyện mới).
 */
import React from 'react';
import { Menu, Plus, PanelLeftOpen, ShieldCheck } from 'lucide-react';

export default function ChatHeaderBar({
  desktopSidebarOpen,
  onToggleDesktopSidebar,
  onOpenMobileSidebar,
  onNewChat,
  user,
  onOpenAdmin,
}) {
  return (
    <header className="pointer-events-none absolute top-0 inset-x-0 z-20 flex h-14 items-center justify-between px-4 sm:px-6 bg-transparent safe-top">
      {/* Trái: Nút mở thanh bên trên Mobile / Desktop */}
      <div className="pointer-events-auto flex items-center gap-2 shrink-0">
        <button
          onClick={onOpenMobileSidebar}
          aria-label="Mở menu"
          className="lg:hidden flex h-10 w-10 items-center justify-center rounded-xl text-slate-600 hover:bg-slate-200/60 dark:text-slate-300 dark:hover:bg-slate-800/70 transition"
        >
          <Menu className="h-5 w-5" />
        </button>

        {!desktopSidebarOpen && (
          <button
            onClick={() => onToggleDesktopSidebar(true)}
            aria-label="Mở thanh bên"
            title="Mở thanh bên"
            className="hidden lg:flex h-10 w-10 items-center justify-center rounded-xl border border-slate-200/80 bg-white/80 backdrop-blur text-slate-600 hover:bg-slate-100 hover:text-bdu-700 dark:border-slate-700 dark:bg-slate-900/80 dark:text-slate-300 dark:hover:bg-slate-800 transition animate-fade-in"
          >
            <PanelLeftOpen className="h-5 w-5" />
          </button>
        )}
      </div>

      {/* Phải: Nút vào Trang quản trị (Admin) & nút Cuộc trò chuyện mới khi Sidebar ẩn */}
      <div className="pointer-events-auto flex items-center gap-2 shrink-0">
        {user?.role === 'admin' && (
          <button
            onClick={onOpenAdmin}
            className="inline-flex items-center gap-1.5 rounded-full border border-bdu-200 bg-bdu-50/90 backdrop-blur px-3 py-1.5 text-xs font-semibold text-bdu-800 hover:bg-bdu-100 dark:border-bdu-800 dark:bg-bdu-900/60 dark:text-bdu-200 transition"
          >
            <ShieldCheck className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Trang quản trị</span>
          </button>
        )}

        <button
          onClick={onNewChat}
          aria-label="Cuộc trò chuyện mới"
          title="Cuộc trò chuyện mới"
          className={`${
            desktopSidebarOpen ? 'lg:hidden' : 'flex'
          } flex h-9 w-9 items-center justify-center rounded-full bg-bdu-50/90 backdrop-blur text-bdu-700 hover:bg-bdu-100 dark:bg-bdu-900/60 dark:text-bdu-200 transition`}
        >
          <Plus className="h-5 w-5" />
        </button>
      </div>
    </header>
  );
}
