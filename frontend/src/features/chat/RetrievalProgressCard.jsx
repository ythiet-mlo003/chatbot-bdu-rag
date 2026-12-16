/**
 * Tệp: frontend/src/features/chat/RetrievalProgressCard.jsx
 * Phân hệ: Giao diện hội thoại sinh viên
 * Mục đích:
 *   Hiển thị trạng thái chờ tinh gọn bên cạnh biểu tượng ChatBDU với dòng chữ mờ "Đang xử lý..."
 *   (nút Dừng đã nằm gọn ngay trên thanh nhập câu hỏi bên dưới).
 */
import React from 'react';
import { Loader2 } from 'lucide-react';
import BotLogoAvatar from '../../components/common/BotLogoAvatar';

export default function RetrievalProgressCard() {
  return (
    <div className="flex items-center gap-2.5 sm:gap-3 animate-fade-in">
      <BotLogoAvatar size="sm" />
      <div className="flex items-center gap-2 py-1.5 text-sm font-medium text-slate-400 dark:text-slate-500 animate-pulse">
        <Loader2 className="h-4 w-4 animate-spin text-bdu-500/75" />
        <span>Đang xử lý...</span>
      </div>
    </div>
  );
}
