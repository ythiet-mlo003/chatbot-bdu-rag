/**
 * Tệp: frontend/src/features/chat/ChatSidebar.jsx
 * Phân hệ: Giao diện hội thoại sinh viên
 * Mục đích:
 *   Thanh bên trái gồm Logo chính thức Trường Đại học Bình Dương (trên nền xanh đậm),
 *   tìm kiếm & quản lý lịch sử hội thoại (ghim, đổi tên, xuất Markdown, xóa),
 *   chọn cơ sở mặc định, liên kết nhanh BDU động (thu gọn mặc định) và khu vực Tài khoản/Giao diện.
 */
import React, { useState, useEffect, useRef } from 'react';
import {
  Plus,
  Moon,
  Sun,
  X,
  PanelLeftClose,
  LogIn,
  Settings,
  MessageSquare,
  Trash2,
  ShieldCheck,
  Pin,
  Pencil,
  Check,
  GripVertical,
  Search,
  Download,
  MoreHorizontal,
} from 'lucide-react';
import UserAvatarBadge from '../../components/common/UserAvatarBadge';
import BotLogoAvatar from '../../components/common/BotLogoAvatar';

export default function ChatSidebar({
  desktopOpen,
  onToggleDesktop,
  openMobile,
  onCloseMobile,
  onNewChat,
  chatbotTitle = 'ChatBDU',
  defaultScope,
  onChangeScope,
  darkMode,
  onToggleDark,
  user,
  conversations,
  activeConvId,
  historySearch,
  onChangeHistorySearch,
  onSelectConversation,
  onDeleteConversation,
  onRenameConversation,
  onTogglePinConversation,
  onExportConversation,
  onOpenAuth,
  onOpenProfile,
  onOpenAdmin,
}) {
  const [editingId, setEditingId] = useState(null);
  const [editTitle, setEditTitle] = useState('');
  const [rowMenu, setRowMenu] = useState(null); // { conv, top, left } cho menu 3 chấm gọn kiểu ChatGPT

  // Đóng menu 3 chấm khi bấm ra ngoài hoặc nhấn Esc
  useEffect(() => {
    if (!rowMenu) return;
    const close = () => setRowMenu(null);
    const onEsc = (e) => {
      if (e.key === 'Escape') setRowMenu(null);
    };
    window.addEventListener('mousedown', close);
    window.addEventListener('keydown', onEsc);
    return () => {
      window.removeEventListener('mousedown', close);
      window.removeEventListener('keydown', onEsc);
    };
  }, [rowMenu]);

  // Thanh kéo thay đổi độ rộng Sidebar trái (kéo sát mép trái < 150px sẽ tự đóng)
  const [sidebarWidth, setSidebarWidth] = useState(288);
  const [resizing, setResizing] = useState(false);
  const [willAutoClose, setWillAutoClose] = useState(false);
  const dragRef = useRef({ active: false, startX: 0, startWidth: 288 });

  useEffect(() => {
    const handleMouseMove = (e) => {
      if (!dragRef.current.active) return;
      const rawWidth = dragRef.current.startWidth + (e.clientX - dragRef.current.startX);
      if (rawWidth < 150) {
        setWillAutoClose(true);
        setSidebarWidth(Math.max(110, rawWidth));
        if (rawWidth < 95) {
          dragRef.current.active = false;
          setResizing(false);
          setWillAutoClose(false);
          document.body.style.cursor = '';
          document.body.style.userSelect = '';
          setSidebarWidth(288);
          onToggleDesktop(false);
        }
        return;
      }
      setWillAutoClose(false);
      setSidebarWidth(Math.min(430, Math.max(220, rawWidth)));
    };

    const handleMouseUp = () => {
      if (!dragRef.current.active) return;
      const shouldClose = willAutoClose;
      dragRef.current.active = false;
      setResizing(false);
      setWillAutoClose(false);
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
      if (shouldClose) {
        setSidebarWidth(288);
        onToggleDesktop(false);
      }
    };

    window.addEventListener('mousemove', handleMouseMove);
    window.addEventListener('mouseup', handleMouseUp);
    return () => {
      window.removeEventListener('mousemove', handleMouseMove);
      window.removeEventListener('mouseup', handleMouseUp);
    };
  }, [onToggleDesktop, willAutoClose]);

  const startResize = (e) => {
    e.preventDefault();
    dragRef.current = { active: true, startX: e.clientX, startWidth: sidebarWidth };
    setResizing(true);
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';
  };

  const commitRename = (convId) => {
    const trimmed = editTitle.trim();
    setEditingId(null);
    if (trimmed) {
      onRenameConversation(convId, trimmed);
    }
  };

  const content = (
    <div className="flex h-full w-full flex-col bg-white/95 dark:bg-slate-900/95 backdrop-blur border-r border-slate-200 dark:border-slate-800">
      {/* Đầu sidebar: Biểu tượng + tên thương hiệu ChatBDU */}
      <div className="flex h-16 shrink-0 items-center justify-between gap-2 px-4 border-b border-slate-200 dark:border-slate-800 safe-top">
        <div className="flex min-w-0 flex-1 items-center gap-2.5">
          <BotLogoAvatar size="md" />
          <span className="truncate text-lg font-extrabold tracking-wide text-slate-900 dark:text-white">
            {chatbotTitle || 'ChatBDU'}
          </span>
        </div>

        <button
          onClick={() => onToggleDesktop(false)}
          aria-label="Thu gọn thanh bên"
          title="Thu gọn thanh bên"
          className="hidden lg:flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white transition"
        >
          <PanelLeftClose className="h-4 w-4" />
        </button>

        <button
          onClick={onCloseMobile}
          aria-label="Đóng thanh bên"
          className="lg:hidden flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white transition"
        >
          <X className="h-5 w-5" />
        </button>
      </div>

      {/* Nút Cuộc trò chuyện mới */}
      <div className="shrink-0 p-3.5 pb-2">
        <button
          onClick={() => {
            onNewChat();
            onCloseMobile();
          }}
          className="flex w-full items-center justify-center gap-2 rounded-xl bdu-gradient bdu-gradient-hover px-3.5 py-2.5 text-sm font-semibold text-white shadow-sm transition active:scale-[0.98]"
        >
          <Plus className="h-4 w-4" />
          Cuộc trò chuyện mới
        </button>
      </div>

      {/* Khối giữa: tiêu đề + tìm kiếm cố định trên, danh sách giãn hết chiều cao tới footer */}
      <div className="flex-1 min-h-0 flex flex-col px-3.5 py-2">
        {/* Lịch sử cuộc trò chuyện (hiển thị cho cả người đã đăng nhập và tối đa 2 cuộc trò chuyện của Khách) */}
        {(user || conversations.length > 0) && (
          <div className="flex-1 min-h-0 flex flex-col gap-2">
            <div className="shrink-0 flex items-center justify-between px-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              <span>Lịch sử hội thoại</span>
              <span className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] dark:bg-slate-800">
                {user ? conversations.length : `${conversations.length}/2`}
              </span>
            </div>

            {/* Ô tìm kiếm nhanh lịch sử (hiển thị khi đã đăng nhập) */}
            {user && (
              <div className="relative shrink-0">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-400" />
                <input
                  type="text"
                  value={historySearch}
                  onChange={(e) => onChangeHistorySearch(e.target.value)}
                  placeholder="Tìm trong lịch sử..."
                  className="w-full rounded-xl border border-slate-200 bg-slate-50 pl-8 pr-7 py-1.5 text-xs text-slate-700 placeholder-slate-400 focus:border-bdu-400 focus:bg-white focus:outline-none dark:border-slate-700 dark:bg-slate-800/70 dark:text-slate-200"
                />
                {historySearch && (
                  <button
                    type="button"
                    onClick={() => onChangeHistorySearch('')}
                    className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            )}

            {conversations.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-200 px-3 py-3 text-xs text-slate-400 dark:border-slate-800 dark:text-slate-500">
                {historySearch ? 'Không tìm thấy cuộc trò chuyện phù hợp.' : 'Chưa có cuộc trò chuyện nào được lưu.'}
              </div>
            ) : (
              <div className="flex-1 min-h-0 overflow-y-auto custom-scrollbar space-y-1 px-1 py-0.5 pr-1.5">
                {conversations.map((conv) => {
                  const sid = conv.session_id;
                  const isActive = sid === activeConvId;
                  const isEditing = editingId === sid;
                  return (
                    <div
                      key={sid}
                      className={`group flex items-center gap-1 rounded-xl px-2.5 py-2 text-xs transition cursor-pointer ${
                        isActive
                          ? 'bg-bdu-50 text-bdu-800 font-semibold ring-1 ring-inset ring-bdu-200 dark:bg-bdu-900/40 dark:text-bdu-200 dark:ring-bdu-800'
                          : 'text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800/70'
                      }`}
                      onClick={() => {
                        if (!isEditing) {
                          onSelectConversation(sid);
                          onCloseMobile();
                        }
                      }}
                    >
                      {conv.is_pinned ? (
                        <Pin className="h-3.5 w-3.5 shrink-0 text-bdu-600 dark:text-bdu-300 fill-current" />
                      ) : (
                        <MessageSquare className="h-3.5 w-3.5 shrink-0 opacity-60" />
                      )}

                      {isEditing ? (
                        <div
                          className="flex flex-1 items-center gap-1 min-w-0"
                          onClick={(e) => e.stopPropagation()}
                        >
                          <input
                            autoFocus
                            type="text"
                            value={editTitle}
                            onChange={(e) => setEditTitle(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter') commitRename(sid);
                              if (e.key === 'Escape') setEditingId(null);
                            }}
                            className="w-full min-w-0 rounded-md border border-bdu-400 bg-white px-1.5 py-0.5 text-xs text-slate-900 focus:outline-none dark:bg-slate-800 dark:text-white"
                          />
                          <button
                            type="button"
                            onClick={() => commitRename(sid)}
                            className="rounded p-0.5 text-emerald-600 hover:bg-emerald-50 dark:hover:bg-emerald-950/50"
                            title="Lưu tên"
                          >
                            <Check className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      ) : (
                        <>
                          <span className="flex-1 truncate">{conv.title}</span>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              const rect = e.currentTarget.getBoundingClientRect();
                              setRowMenu((prev) =>
                                prev?.conv?.session_id === sid
                                  ? null
                                  : {
                                      conv,
                                      top: Math.min(window.innerHeight - 190, rect.bottom + 4),
                                      left: Math.max(8, Math.min(window.innerWidth - 190, rect.right - 176)),
                                    }
                              );
                            }}
                            aria-label="Tùy chọn cuộc trò chuyện"
                            className={`rounded-md p-1 text-slate-400 hover:bg-slate-200/70 hover:text-slate-700 dark:hover:bg-slate-700 dark:hover:text-slate-200 transition ${
                              rowMenu?.conv?.session_id === sid
                                ? 'opacity-100 bg-slate-200/70 dark:bg-slate-700'
                                : 'opacity-0 group-hover:opacity-100'
                            }`}
                          >
                            <MoreHorizontal className="h-3.5 w-3.5" />
                          </button>
                        </>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Chân Sidebar: Tài khoản & Giao diện Sáng/Tối */}
      <div className="shrink-0 border-t border-slate-200 dark:border-slate-800 p-3 space-y-2 safe-bottom">
        {user ? (
          <div className="space-y-1.5">
            {user.role === 'admin' && (
              <button
                onClick={() => {
                  onOpenAdmin();
                  onCloseMobile();
                }}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-slate-900 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800 dark:bdu-gradient transition"
              >
                <ShieldCheck className="h-4 w-4" />
                Mở trang Quản trị Admin
              </button>
            )}
            <button
              onClick={() => {
                onOpenProfile();
                onCloseMobile();
              }}
              className="flex w-full items-center gap-2.5 rounded-xl border border-slate-200 bg-slate-50/80 p-2 text-left hover:border-bdu-300 hover:bg-bdu-50/40 dark:border-slate-700 dark:bg-slate-800/70 dark:hover:border-bdu-700 transition"
            >
              <UserAvatarBadge user={user} size="md" />
              <div className="min-w-0 flex-1">
                <div className="truncate text-xs font-semibold text-slate-900 dark:text-white">
                  {user.display_name}
                </div>
                <div className="truncate text-[11px] text-slate-500 dark:text-slate-400">
                  {user.role === 'admin'
                    ? 'Quản trị viên'
                    : user.email || `${user.username}@student.bdu.edu.vn`}
                </div>
              </div>
              <Settings className="h-4 w-4 shrink-0 text-slate-400" />
            </button>
          </div>
        ) : (
          <button
            onClick={() => {
              onOpenAuth();
              onCloseMobile();
            }}
            className="flex w-full items-center justify-center gap-2 rounded-xl border border-bdu-200 bg-bdu-50 px-3 py-2.5 text-sm font-semibold text-bdu-800 hover:bg-bdu-100 dark:border-bdu-800 dark:bg-bdu-900/40 dark:text-bdu-200 dark:hover:bg-bdu-900/70 transition active:scale-[0.98]"
          >
            <LogIn className="h-4 w-4" />
            Đăng nhập
          </button>
        )}

        <button
          onClick={onToggleDark}
          className="flex w-full items-center justify-center gap-1.5 rounded-xl border border-slate-200 px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800 transition"
        >
          {darkMode ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
          {darkMode ? 'Chuyển sang giao diện sáng' : 'Chuyển sang giao diện tối'}
        </button>
      </div>
    </div>
  );

  return (
    <>
      <aside
        style={{ width: desktopOpen ? `${sidebarWidth}px` : '0px' }}
        className={`relative z-20 hidden lg:block h-full shrink-0 ${
          resizing ? '' : 'transition-[width,opacity] duration-300 ease-out'
        } ${desktopOpen ? 'opacity-100' : 'opacity-0 overflow-hidden'}`}
      >
        <div className={`h-full w-full overflow-hidden ${willAutoClose ? 'opacity-45' : ''}`}>
          {content}
        </div>

        {/* Thanh kéo chiều rộng ẩn mặc định, chỉ hiện khi di chuột vào viền phải Sidebar */}
        {desktopOpen && (
          <div
            onMouseDown={startResize}
            title="Kéo để thay đổi độ rộng (kéo sát mép trái để đóng)"
            className={`group absolute inset-y-0 -right-1.5 z-30 flex w-3.5 cursor-col-resize items-center justify-center transition ${
              resizing ? 'bg-bdu-500/20' : 'hover:bg-bdu-500/15'
            }`}
          >
            <div
              className={`flex h-11 w-3 items-center justify-center rounded-full border transition-opacity duration-150 ${
                resizing
                  ? 'opacity-100 border-bdu-500 bg-bdu-600 text-white'
                  : 'opacity-0 group-hover:opacity-100 border-slate-300 bg-white text-slate-400 shadow-sm dark:border-slate-700 dark:bg-slate-800'
              }`}
            >
              <GripVertical className="h-3.5 w-3.5" />
            </div>
          </div>
        )}
      </aside>

      {openMobile && (
        <div className="fixed inset-0 z-50 lg:hidden flex animate-fade-in">
          <div className="fixed inset-0 bg-slate-900/50 backdrop-blur-[1px]" onClick={onCloseMobile} />
          <div className="relative z-10 w-[82vw] max-w-[310px] h-full shadow-2xl">{content}</div>
        </div>
      )}

      {/* Menu 4 tùy chọn (Ghim, Đặt lại tên, Tải xuống, Xóa) nổi gọn theo vị trí nút 3 chấm */}
      {rowMenu && (
        <div
          onMouseDown={(e) => e.stopPropagation()}
          style={{ top: rowMenu.top, left: rowMenu.left }}
          className="fixed z-[60] w-48 rounded-2xl border border-slate-200/90 bg-white/95 p-1.5 shadow-xl backdrop-blur-xl dark:border-slate-700/90 dark:bg-slate-900/95 animate-scale-pop"
        >
          <button
            type="button"
            onClick={() => {
              const { conv } = rowMenu;
              setRowMenu(null);
              onTogglePinConversation(conv.session_id, !conv.is_pinned);
            }}
            className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800 transition"
          >
            <Pin
              className={`h-3.5 w-3.5 ${
                rowMenu.conv.is_pinned ? 'text-bdu-600 dark:text-bdu-300 fill-current' : ''
              }`}
            />
            <span>{rowMenu.conv.is_pinned ? 'Bỏ ghim' : 'Ghim'}</span>
          </button>

          <button
            type="button"
            onClick={() => {
              const { conv } = rowMenu;
              setRowMenu(null);
              setEditingId(conv.session_id);
              setEditTitle(conv.title);
            }}
            className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800 transition"
          >
            <Pencil className="h-3.5 w-3.5" />
            <span>Đặt lại tên</span>
          </button>

          <button
            type="button"
            onClick={() => {
              const { conv } = rowMenu;
              setRowMenu(null);
              onExportConversation(conv.session_id, conv.title);
            }}
            className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800 transition"
          >
            <Download className="h-3.5 w-3.5" />
            <span>Tải xuống</span>
          </button>

          <div className="my-1 border-t border-slate-100 dark:border-slate-800" />

          <button
            type="button"
            onClick={() => {
              const { conv } = rowMenu;
              setRowMenu(null);
              onDeleteConversation(conv.session_id, conv.title);
            }}
            className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-xs font-medium text-rose-600 hover:bg-rose-50 dark:text-rose-400 dark:hover:bg-rose-950/40 transition"
          >
            <Trash2 className="h-3.5 w-3.5" />
            <span>Xóa</span>
          </button>
        </div>
      )}
    </>
  );
}
