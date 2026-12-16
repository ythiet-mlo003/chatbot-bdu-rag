/**
 * Tệp: frontend/src/components/common/UserAvatarBadge.jsx
 * Phân hệ: Thành phần dùng chung
 * Mục đích:
 *   Hiển thị ảnh đại diện của người dùng (ảnh đã cắt dạng URL/Base64 hoặc huy hiệu màu preset).
 */
import React from 'react';
import { ShieldCheck } from 'lucide-react';
import { AVATAR_PRESETS } from '../../constants/campusAndLabels';

export default function UserAvatarBadge({ user, size = 'md' }) {
  const sizeClass =
    size === 'lg'
      ? 'h-16 w-16 text-xl'
      : size === 'sm'
      ? 'h-7 w-7 text-xs'
      : 'h-9 w-9 text-sm';

  const avatar = user?.avatar || 'preset:blue';
  const name = user?.display_name || user?.username || 'SV';
  const initials = name
    .trim()
    .split(/\s+/)
    .slice(-2)
    .map((w) => w[0]?.toUpperCase() || '')
    .join('');

  if (/^data:image\/(jpeg|png|webp);base64,/.test(avatar)) {
    return (
      <img
        src={avatar}
        alt={name}
        className={`${sizeClass} shrink-0 rounded-full object-cover ring-2 ring-white dark:ring-slate-800 shadow-sm`}
      />
    );
  }

  const preset = AVATAR_PRESETS.find((p) => p.id === avatar) || AVATAR_PRESETS[0];
  return (
    <div
      className={`${sizeClass} shrink-0 flex items-center justify-center rounded-full bg-gradient-to-br ${preset.bg} font-semibold text-white shadow-sm`}
    >
      {user?.role === 'admin' && avatar === 'preset:shield' ? (
        <ShieldCheck className={size === 'lg' ? 'h-8 w-8' : size === 'sm' ? 'h-3.5 w-3.5' : 'h-4 w-4'} />
      ) : (
        initials || 'BD'
      )}
    </div>
  );
}
