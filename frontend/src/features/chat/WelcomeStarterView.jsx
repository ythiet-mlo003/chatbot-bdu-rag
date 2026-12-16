/**
 * Tệp: frontend/src/features/chat/WelcomeStarterView.jsx
 * Phân hệ: Giao diện hội thoại sinh viên
 * Mục đích:
 *   Hiển thị màn hình chào mừng khi mở cuộc trò chuyện mới với hiệu ứng động nối tiếp
 *   và lưới thẻ câu hỏi chủ đề do Quản trị viên cấu hình.
 */
import React from 'react';
import { Sparkles, ArrowUpRight } from 'lucide-react';
import BotLogoAvatar from '../../components/common/BotLogoAvatar';

export default function WelcomeStarterView({
  onSelectPrompt,
  mockMode,
  user,
  starterPrompts,
  showStarterPrompts = true,
}) {
  const prompts = Array.isArray(starterPrompts) ? starterPrompts.filter((p) => p.is_active !== false) : [];
  const shouldShowPrompts = showStarterPrompts && prompts.length > 0;

  return (
    <div
      className={`mx-auto flex w-full max-w-4xl flex-col items-center px-4 text-center transition-all duration-300 ${
        shouldShowPrompts
          ? 'justify-center py-8 sm:py-14 pb-36'
          : 'h-full justify-end pt-6 pb-[calc(34vh+86px)] sm:pb-[calc(38vh+92px)]'
      }`}
    >
      <BotLogoAvatar size="xl" className="mb-4 drop-shadow-md animate-scale-pop" />

      <h2
        className="text-xl sm:text-2xl font-bold text-slate-900 dark:text-white animate-fade-in-up"
        style={{ animationDelay: '70ms' }}
      >
        {user
          ? `Chào ${user.display_name}! Hôm nay của bạn như thế nào?`
          : 'Chào bạn! Hôm nay của bạn như thế nào?'}
      </h2>

      {mockMode && (
        <div
          className="mt-3.5 inline-flex items-center gap-1.5 rounded-full border border-amber-200 bg-amber-50 px-3.5 py-1 text-xs font-medium text-amber-800 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-300 animate-fade-in-up"
          style={{ animationDelay: '180ms' }}
        >
          <Sparkles className="h-3.5 w-3.5" />
          Đang chạy chế độ xem trước giao diện (Mock Mode)
        </div>
      )}

      {shouldShowPrompts && (
        <div className="mt-8 grid w-full grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 text-left">
          {prompts.map((item, idx) => (
            <button
              key={`${item.title}-${idx}`}
              onClick={() => onSelectPrompt(item.question)}
              style={{ animationDelay: `${200 + idx * 55}ms` }}
              className="animate-fade-in-up group flex flex-col justify-between rounded-2xl border border-slate-200 bg-white/95 backdrop-blur p-4 shadow-sm transition hover:-translate-y-0.5 hover:border-bdu-300 hover:shadow-md hover:bg-bdu-50/40 dark:border-slate-800 dark:bg-slate-900/90 dark:hover:border-bdu-700 dark:hover:bg-slate-800/80 active:scale-[0.99]"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-semibold uppercase tracking-wide text-bdu-600 dark:text-bdu-300">
                  {item.category}
                </span>
                <ArrowUpRight className="h-4 w-4 text-slate-400 transition group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-bdu-600" />
              </div>
              <div className="mt-1.5 text-sm font-semibold text-slate-800 dark:text-slate-100">
                {item.title}
              </div>
              <div className="mt-1 line-clamp-2 text-xs text-slate-500 dark:text-slate-400">
                {item.question}
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
