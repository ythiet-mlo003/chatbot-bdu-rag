/**
 * Tệp: frontend/src/components/common/BotLogoAvatar.jsx
 * Phân hệ: Thành phần dùng chung
 * Mục đích:
 *   Hiển thị biểu tượng logo / ảnh đại diện nền trong suốt của ChatBDU (mặc định `/bdu-bot-avatar.png`
 *   hoặc ảnh tùy chỉnh do Quản trị viên tải lên qua BotAvatarContext) ở mọi kích thước,
 *   tương thích tự nhiên trên cả Light Mode và Dark Mode.
 */
import React, { createContext, useContext } from 'react';

export const DEFAULT_BOT_AVATAR = '/bdu-bot-avatar.png';

// Context chia sẻ đường dẫn/dataURL logo ChatBDU từ cấu hình công khai
export const BotAvatarContext = createContext(DEFAULT_BOT_AVATAR);

const SIZE_CLASSES = {
  sm: 'h-8 w-8',
  md: 'h-9 w-9',
  lg: 'h-10 w-10',
  xl: 'h-20 w-20',
};

export default function BotLogoAvatar({ size = 'md', className = '', src }) {
  const ctxSrc = useContext(BotAvatarContext);
  const rawSrc = src || ctxSrc || DEFAULT_BOT_AVATAR;
  // Quy đổi đường dẫn ảnh JPG cũ sang bản PNG nền trong suốt mặc định
  const finalSrc = rawSrc === '/bdu-bot-avatar.jpg' ? DEFAULT_BOT_AVATAR : rawSrc;
  const isDefaultCrest = finalSrc === DEFAULT_BOT_AVATAR;
  const sizeCls = SIZE_CLASSES[size] || SIZE_CLASSES.md;

  if (isDefaultCrest) {
    return (
      <div className={`inline-flex items-center justify-center bg-transparent shrink-0 ${sizeCls} ${className}`}>
        <img
          src={finalSrc}
          alt="ChatBDU"
          className="h-full w-full object-contain drop-shadow-sm select-none"
        />
      </div>
    );
  }

  return (
    <div
      className={`overflow-hidden rounded-full bg-transparent ring-1 ring-slate-300/60 dark:ring-slate-600/60 shrink-0 ${sizeCls} ${className}`}
    >
      <img
        src={finalSrc}
        alt="ChatBDU"
        className="h-full w-full object-cover select-none"
      />
    </div>
  );
}
