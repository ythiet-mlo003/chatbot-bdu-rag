/**
 * Tệp: frontend/src/features/admin/AdminShellLayout.jsx
 * Phân hệ: Quản trị Admin
 * Mục đích:
 *   Khung vỏ giao diện Trang Quản trị Hệ thống BDU gồm thanh tiêu đề cố định phía trên,
 *   thanh điều hướng 8 phân hệ chức năng (Dashboard, Phản hồi, Tùy biến UI, LLM & Hybrid Retrieval v1.0,
 *   Prompt Versioning, Kho tri thức & PDF/DOCX, Nhật ký truy xuất, Người dùng & Audit)
 *   và nút quay về giao diện Chat sinh viên bất kỳ lúc nào.
 */
import React, { useState } from 'react';
import {
  BarChart3,
  ThumbsDown,
  Palette,
  Sliders,
  FileCode2,
  Database,
  SearchCode,
  Users,
  GitBranch,
  ArrowLeft,
  Moon,
  Sun,
  LogOut,
} from 'lucide-react';
import BotLogoAvatar from '../../components/common/BotLogoAvatar';
import AnalyticsOverviewTab from './tabs/AnalyticsOverviewTab';
import FeedbackReviewTab from './tabs/FeedbackReviewTab';
import UiCustomizationTab from './tabs/UiCustomizationTab';
import RagTuningConfigTab from './tabs/RagTuningConfigTab';
import PromptVersioningTab from './tabs/PromptVersioningTab';
import KnowledgeBaseManagerTab from './tabs/KnowledgeBaseManagerTab';
import RetrievalLogsTab from './tabs/RetrievalLogsTab';
import RagFlowSimulatorTab from './tabs/RagFlowSimulatorTab';
import UserAndAuditTab from './tabs/UserAndAuditTab';

const ADMIN_TABS = [
  { id: 'overview', label: 'Dashboard', icon: BarChart3 },
  { id: 'feedback', label: 'Phản hồi', icon: ThumbsDown },
  { id: 'ui', label: 'Tùy biến UI & Chủ đề', icon: Palette },
  { id: 'rag', label: 'LLM & Hybrid Retrieval', icon: Sliders },
  { id: 'prompts', label: 'Prompt & Phiên bản', icon: FileCode2 },
  { id: 'knowledge', label: 'Kho tri thức & PDF/DOCX', icon: Database },
  { id: 'logs', label: 'Nhật ký truy xuất', icon: SearchCode },
  { id: 'simulator', label: 'Mô phỏng luồng RAG', icon: GitBranch },
  { id: 'users', label: 'Người dùng & Audit', icon: Users },
];

const ROLE_DISPLAY = {
  admin: 'Quản trị viên',
  content_editor: 'Biên tập nội dung',
};

export default function AdminShellLayout({
  user,
  token,
  darkMode,
  onToggleDark,
  onBackToChat,
  onLogout,
  onPublicConfigChanged,
  askConfirm,
  showNotice,
}) {
  const [activeTab, setActiveTab] = useState('overview');
  const [selectedSimLog, setSelectedSimLog] = useState(null);

  return (
    <div className="h-dvh overflow-y-auto custom-scrollbar flex flex-col bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      {/* Thanh Header cố định của Trang Quản trị */}
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur dark:border-slate-800 dark:bg-slate-900/95 safe-top">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 h-16 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <BotLogoAvatar size="lg" />
            <div className="min-w-0">
              <h1 className="truncate text-sm sm:text-base font-extrabold tracking-wide text-slate-900 dark:text-white">
                QUẢN TRỊ ChatBDU
              </h1>
              <div className="flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
                <span className="truncate font-medium">{user?.display_name}</span>
                <span className="rounded-md bg-bdu-50 px-1.5 py-0.5 text-[10px] font-bold text-bdu-700 dark:bg-bdu-950/60 dark:text-bdu-300">
                  {ROLE_DISPLAY[user?.role] || user?.role}
                </span>
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={onToggleDark}
              title={darkMode ? 'Chế độ sáng' : 'Chế độ tối'}
              className="flex h-9 w-9 items-center justify-center rounded-xl border border-slate-200 text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800 transition"
            >
              {darkMode ? <Sun className="h-4 w-4 text-amber-400" /> : <Moon className="h-4 w-4" />}
            </button>

            <button
              type="button"
              onClick={onBackToChat}
              className="inline-flex items-center gap-1.5 rounded-xl border border-bdu-200 bg-bdu-50 px-3 py-2 text-xs font-semibold text-bdu-700 hover:bg-bdu-100 dark:border-bdu-800 dark:bg-bdu-950/50 dark:text-bdu-300 transition"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Quay lại giao diện Chat</span>
              <span className="sm:hidden">Chat</span>
            </button>

            <button
              type="button"
              onClick={onLogout}
              title="Đăng xuất"
              className="inline-flex items-center gap-1.5 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-100 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300 transition"
            >
              <LogOut className="h-3.5 w-3.5" />
              <span className="hidden md:inline">Đăng xuất</span>
            </button>
          </div>
        </div>

        {/* Thanh điều hướng 9 Tab một hàng, giãn đều hết bề ngang */}
        <nav className="mx-auto w-full px-3 flex flex-nowrap items-center justify-between gap-1 pb-2.5 pt-1">
          {ADMIN_TABS.map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                className={`inline-flex shrink-0 items-center gap-1.5 rounded-xl px-1.5 py-2 text-[11px] min-[1500px]:px-2.5 min-[1500px]:text-xs font-semibold whitespace-nowrap transition ${
                  active
                    ? 'bdu-gradient text-white shadow-sm'
                    : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white'
                }`}
              >
                <Icon className="hidden h-3.5 w-3.5 min-[1400px]:block" />
                {tab.label}
              </button>
            );
          })}
        </nav>
      </header>

      {/* Vùng hiển thị nội dung Tab đang chọn */}
      <main className="mx-auto w-full max-w-7xl flex-1 px-4 sm:px-6 py-6 animate-fade-in">
        {activeTab === 'overview' && (
          <AnalyticsOverviewTab
            token={token}
            showNotice={showNotice}
            onNavigateTab={setActiveTab}
          />
        )}
        {activeTab === 'feedback' && (
          <FeedbackReviewTab
            token={token}
            askConfirm={askConfirm}
            showNotice={showNotice}
            onNavigateTab={setActiveTab}
          />
        )}
        {activeTab === 'ui' && (
          <UiCustomizationTab
            token={token}
            askConfirm={askConfirm}
            showNotice={showNotice}
            onPublicConfigChanged={onPublicConfigChanged}
          />
        )}
        {activeTab === 'rag' && (
          <RagTuningConfigTab
            token={token}
            askConfirm={askConfirm}
            showNotice={showNotice}
            onPublicConfigChanged={onPublicConfigChanged}
          />
        )}
        {activeTab === 'prompts' && (
          <PromptVersioningTab
            token={token}
            askConfirm={askConfirm}
            showNotice={showNotice}
          />
        )}
        {activeTab === 'knowledge' && (
          <KnowledgeBaseManagerTab
            token={token}
            askConfirm={askConfirm}
            showNotice={showNotice}
            onPublicConfigChanged={onPublicConfigChanged}
          />
        )}
        {activeTab === 'logs' && (
          <RetrievalLogsTab
            token={token}
            showNotice={showNotice}
            onSimulateLog={(logItem) => {
              setSelectedSimLog(logItem);
              setActiveTab('simulator');
            }}
          />
        )}
        {activeTab === 'simulator' && (
          <RagFlowSimulatorTab
            token={token}
            showNotice={showNotice}
            initialRecord={selectedSimLog}
          />
        )}
        {activeTab === 'users' && (
          <UserAndAuditTab
            token={token}
            currentUser={user}
            askConfirm={askConfirm}
            showNotice={showNotice}
          />
        )}
      </main>
    </div>
  );
}
