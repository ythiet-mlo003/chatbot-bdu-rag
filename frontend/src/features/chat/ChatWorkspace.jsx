/**
 * Tệp: frontend/src/features/chat/ChatWorkspace.jsx
 * Phân hệ: Giao diện hội thoại sinh viên
 * Mục đích:
 *   Không gian làm việc chính của Chatbot BDU: kết nối Sidebar trái, Header, dải thông báo
 *   toàn trường (Announcement Banner), cảnh nền chủ đề động (AnimatedSceneBackdrop),
 *   luồng tin nhắn + cuộn tự động thông minh, thẻ tiến trình truy xuất, khung nhập câu hỏi
 *   và ngăn kéo Trích dẫn/Chi tiết truy xuất kèm hai tay kéo mở nhanh ở hai mép màn hình.
 */
import React, { useRef, useEffect, useState } from 'react';
import { PanelLeftOpen, PanelRightOpen, Megaphone, X, Menu } from 'lucide-react';
import AnimatedSceneBackdrop from '../../components/common/AnimatedSceneBackdrop';
import ChatSidebar from './ChatSidebar';
import ChatHeaderBar from './ChatHeaderBar';
import WelcomeStarterView from './WelcomeStarterView';
import ChatMessageItem from './ChatMessageItem';
import RetrievalProgressCard from './RetrievalProgressCard';
import ChatComposerBox from './ChatComposerBox';
import CitationAndTraceDrawer from './CitationAndTraceDrawer';
import ConversationTitleMenu from './ConversationTitleMenu';
import UserAvatarBadge from '../../components/common/UserAvatarBadge';

export default function ChatWorkspace({
  user,
  health,
  publicConfig,
  darkMode,
  onToggleDark,
  activeThemeId,
  themeOpacity,
  // Trạng thái thanh bên & phiên hội thoại
  desktopSidebarOpen,
  onToggleDesktopSidebar,
  mobileSidebarOpen,
  onSetMobileSidebarOpen,
  conversations,
  activeConvId,
  historySearch,
  onChangeHistorySearch,
  defaultScope,
  onChangeScope,
  onNewChat,
  onSelectConversation,
  onRenameConversation,
  onTogglePinConversation,
  onDeleteConversation,
  onExportConversation,
  // Trạng thái luồng tin nhắn
  turns,
  chatKey,
  loading,
  pendingQuestion = '',
  restoringConv = false,
  stage,
  input,
  onChangeInput,
  onSendMessage,
  onCancelStream,
  onRetryTurn,
  onFeedbackTurn,
  // Ngăn kéo trích dẫn & điều hướng modal
  panelState,
  onOpenPanel,
  onClosePanel,
  onOpenAuth,
  onOpenSettings,
  onOpenAdmin,
}) {
  const scrollContainerRef = useRef(null);
  const bottomAnchorRef = useRef(null);
  const [bannerDismissed, setBannerDismissed] = useState(false);

  // Tự động cuộn trực tiếp container tới hết padding đáy để tin nhắn không bị tụt sau khung nhập nổi
  const scrollToBottom = (smooth = true) => {
    const container = scrollContainerRef.current;
    if (!container) return;
    container.scrollTo({
      top: container.scrollHeight,
      behavior: smooth ? 'smooth' : 'auto',
    });
  };

  useEffect(() => {
    const rafId = requestAnimationFrame(() => scrollToBottom(true));
    return () => cancelAnimationFrame(rafId);
  }, [turns.length, loading, pendingQuestion, stage?.stage]);

  // Kiểm tra quyền hỏi đáp khi khách chưa đăng nhập
  const allowGuestChat = publicConfig?.allow_guest_chat !== false;
  const guestLocked = !user && !allowGuestChat;

  // Lấy cấu hình thông báo toàn trường & câu hỏi chủ đề từ Backend
  const announcementText = publicConfig?.announcement_banner || '';
  const showAnnouncement = Boolean(
    publicConfig?.announcement_enabled && announcementText && !bannerDismissed
  );
  const starterPrompts = publicConfig?.starter_prompts || [];
  const showStarterPrompts = publicConfig?.show_starter_prompts !== false;
  const hasVisibleStarters =
    showStarterPrompts && starterPrompts.some((item) => item?.is_active !== false);

  const isAdmin = user?.role === 'admin';
  const hasStartedChat = turns.length > 0 || loading || restoringConv;
  // Khi ở trang chủ và không hiển thị thẻ chủ đề, căn khung nhập ra giữa màn hình như Gemini
  const composerCentered = !hasStartedChat && !hasVisibleStarters;
  const activeConv = conversations.find((c) => c.session_id === activeConvId) || null;
  const activeTitle =
    activeConv?.title || turns[0]?.question?.slice(0, 60) || 'Cuộc trò chuyện';
  const defaultCitationTurn =
    panelState.turn ||
    [...turns].reverse().find((t) => Array.isArray(t.evidence) && t.evidence.length > 0) ||
    turns[turns.length - 1] ||
    null;

  return (
    <div className="relative flex h-dvh w-full overflow-hidden bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      {/* Thanh bên trái: Lịch sử trò chuyện, cơ sở mặc định, liên kết nhanh, tài khoản */}
      <ChatSidebar
        desktopOpen={desktopSidebarOpen}
        onToggleDesktop={onToggleDesktopSidebar}
        openMobile={mobileSidebarOpen}
        onCloseMobile={() => onSetMobileSidebarOpen(false)}
        onNewChat={onNewChat}
        chatbotTitle={health?.chatbot_title || 'ChatBDU'}
        defaultScope={defaultScope}
        onChangeScope={onChangeScope}
        darkMode={darkMode}
        onToggleDark={onToggleDark}
        user={user}
        conversations={conversations}
        activeConvId={activeConvId}
        historySearch={historySearch}
        onChangeHistorySearch={onChangeHistorySearch}
        onSelectConversation={onSelectConversation}
        onDeleteConversation={onDeleteConversation}
        onRenameConversation={onRenameConversation}
        onTogglePinConversation={onTogglePinConversation}
        onExportConversation={onExportConversation}
        onOpenAuth={onOpenAuth}
        onOpenProfile={onOpenSettings}
        onOpenAdmin={onOpenAdmin}
      />

      {/* Cột chính chứa Header + Khung nội dung chat (cùng nền hiệu ứng động) + Thanh nhập liệu */}
      <div className="relative flex min-w-0 flex-1 flex-col overflow-hidden">
        {/* Nút kéo mở thanh bên trái khi bị thu gọn — xuất hiện rõ khi rê chuột sát mép trái */}
        {!desktopSidebarOpen && (
          <div className="hidden lg:flex fixed left-0 top-1/2 -translate-y-1/2 z-30 group pl-0.5 py-6 pr-3">
            <button
              type="button"
              onClick={() => onToggleDesktopSidebar(true)}
              title="Mở lại thanh bên trái"
              className="flex h-12 w-6 items-center justify-center rounded-r-xl border border-l-0 border-slate-200 bg-white/95 text-slate-500 shadow-md opacity-40 group-hover:opacity-100 group-hover:w-8 group-hover:text-bdu-600 transition-all dark:border-slate-700 dark:bg-slate-800/95 dark:text-slate-300"
            >
              <PanelLeftOpen className="h-4 w-4" />
            </button>
          </div>
        )}

        {/* Dải thông báo toàn trường (tùy chỉnh trong Admin UI) */}
        {showAnnouncement && (
          <div className="relative z-20 flex items-start sm:items-center justify-between gap-3 px-4 py-2.5 text-[13px] font-semibold leading-snug text-white bg-gradient-to-r from-bdu-600 via-bdu-500 to-sky-500 border-b border-white/20 shadow-sm dark:from-bdu-700 dark:via-bdu-600 dark:to-sky-600 dark:border-white/15">
            <div className="flex items-start sm:items-center gap-2 min-w-0 mx-auto">
              <Megaphone className="h-4 w-4 shrink-0 mt-0.5 sm:mt-0 text-white/95" />
              <span className="whitespace-normal break-words">{announcementText}</span>
            </div>
            <button
              type="button"
              onClick={() => setBannerDismissed(true)}
              aria-label="Ẩn thông báo"
              className="shrink-0 rounded-md p-1 text-white/90 hover:bg-white/20 hover:text-white transition"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        {/* Vùng cuộn tin nhắn + cảnh nền chủ đề động (tràn kín từ mép trên cùng) */}
        <div className="relative flex-1 overflow-hidden">
          <AnimatedSceneBackdrop themeId={activeThemeId} opacity={themeOpacity} />

          {/* Thanh điều khiển nổi trên cùng của trang chào (trong suốt để hòa làm 1 với nền động) */}
          {!hasStartedChat ? (
            <ChatHeaderBar
              desktopSidebarOpen={desktopSidebarOpen}
              onToggleDesktopSidebar={onToggleDesktopSidebar}
              onOpenMobileSidebar={() => onSetMobileSidebarOpen(true)}
              onNewChat={onNewChat}
              health={health}
              user={user}
              onOpenAdmin={onOpenAdmin}
            />
          ) : (
            <button
              type="button"
              onClick={() => onSetMobileSidebarOpen(true)}
              aria-label="Mở menu"
              className="lg:hidden fixed top-3 left-3 z-30 flex h-10 w-10 items-center justify-center rounded-full border border-slate-200/80 bg-white/80 text-slate-700 shadow-md backdrop-blur-md hover:bg-white dark:border-slate-700/80 dark:bg-slate-900/80 dark:text-slate-200 transition"
            >
              <Menu className="h-5 w-5" />
            </button>
          )}

          {/* Thanh tiêu đề thả xuống kiểu ChatGPT (hiển thị khi đã bắt đầu chat cho cả Khách và Sinh viên) */}
          {hasStartedChat && activeConvId && (
            <div className="absolute top-3 left-16 lg:left-4 z-30">
              <ConversationTitleMenu
                title={activeTitle}
                isPinned={Boolean(activeConv?.is_pinned)}
                onRename={(newTitle) => onRenameConversation(activeConvId, newTitle)}
                onTogglePin={() => onTogglePinConversation(activeConvId, !activeConv?.is_pinned)}
                onExport={() => onExportConversation(activeConvId, activeTitle)}
                onDelete={() => onDeleteConversation(activeConvId, activeTitle)}
              />
            </div>
          )}

          <div
            ref={scrollContainerRef}
            key={chatKey}
            className={`relative z-[1] h-full px-3 sm:px-6 ${
              hasStartedChat
                ? 'overflow-y-auto custom-scrollbar pt-16 pb-40 sm:pb-44'
                : composerCentered
                  ? 'overflow-hidden pt-0 pb-0'
                  : 'overflow-y-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden pt-12 pb-40 sm:pb-44'
            }`}
          >
            {restoringConv && turns.length === 0 ? (
              <div className="flex h-full min-h-[240px] items-center justify-center text-xs font-medium text-slate-400">
                Đang khôi phục cuộc trò chuyện...
              </div>
            ) : turns.length === 0 && !loading ? (
              <WelcomeStarterView
                onSelectPrompt={(q) => onSendMessage(q)}
                mockMode={health?.mock_mode}
                user={user}
                starterPrompts={starterPrompts}
                showStarterPrompts={showStarterPrompts}
              />
            ) : (
              /* Khi chưa mở Trích dẫn gốc, khung nội dung tự dãn đều 2 bên (max-w-4xl) cho cân đối */
              <div
                className={`mx-auto space-y-6 transition-all duration-200 ${
                  panelState.open ? 'max-w-3xl' : 'max-w-4xl'
                }`}
              >
                {turns.map((turn, idx) => (
                  <ChatMessageItem
                    key={turn.turn_id || turn.id || `${chatKey}-${idx}`}
                    turn={turn}
                    isLatest={idx === turns.length - 1}
                    isAdmin={isAdmin}
                    user={user}
                    onOpenPanel={onOpenPanel}
                    onRetry={(q) => onSendMessage(q)}
                    onFeedback={(payload) => onFeedbackTurn(turn, payload)}
                    onTypingTick={() => scrollToBottom(false)}
                  />
                ))}

                {loading && (
                  <div className="space-y-4 animate-fade-in-up">
                    {pendingQuestion && (
                      <div className="flex items-start justify-end gap-2.5">
                        <div className="max-w-[86%] sm:max-w-[78%] rounded-2xl rounded-tr-sm bdu-gradient px-4 py-2.5 text-[15px] leading-relaxed text-white shadow-sm whitespace-pre-wrap break-words">
                          {pendingQuestion}
                        </div>
                        {user && (
                          <div className="mt-0.5 hidden sm:block">
                            <UserAvatarBadge user={user} size="sm" />
                          </div>
                        )}
                      </div>
                    )}
                    <RetrievalProgressCard stage={stage} onCancel={onCancelStream} />
                  </div>
                )}
                <div ref={bottomAnchorRef} className="h-2" />
              </div>
            )}
          </div>

          {/* Nút mở nhanh ngăn Trích dẫn gốc bên phải: tự ẩn, chỉ trượt hiện ra khi rê chuột sát mép phải */}
          {!panelState.open && defaultCitationTurn && (
            <div className="hidden lg:flex fixed right-0 top-1/2 -translate-y-1/2 z-30 group pr-0 py-10 pl-5">
              <button
                type="button"
                onClick={() => onOpenPanel(defaultCitationTurn, panelState.tab || 'evidence')}
                title="Mở Trích dẫn gốc"
                className="flex h-12 w-8 items-center justify-center rounded-l-xl border border-r-0 border-slate-200 bg-white/95 text-bdu-600 shadow-md opacity-0 translate-x-2 group-hover:opacity-100 group-hover:translate-x-0 transition-all duration-200 dark:border-slate-700 dark:bg-slate-800/95 dark:text-bdu-300"
              >
                <PanelRightOpen className="h-4 w-4" />
              </button>
            </div>
          )}

          {/* Khung nhập câu hỏi nổi kính mờ kiểu Gemini: tự căn giữa trang chủ khi tắt chủ đề và trượt mượt xuống đáy khi chat */}
          <ChatComposerBox
            value={input}
            onChange={onChangeInput}
            onSend={() => onSendMessage(input)}
            onCancel={onCancelStream}
            loading={loading}
            guestLocked={guestLocked}
            onOpenAuth={onOpenAuth}
            disclaimerText={publicConfig?.welcome_notice}
            centered={composerCentered}
          />
        </div>
      </div>

      {/* Ngăn kéo Trích dẫn gốc & Chi tiết truy xuất */}
      <CitationAndTraceDrawer
        open={panelState.open}
        activeTab={panelState.tab}
        onChangeTab={(tab) => onOpenPanel(panelState.turn, tab)}
        turn={panelState.turn}
        isAdmin={isAdmin}
        onClose={onClosePanel}
      />
    </div>
  );
}
