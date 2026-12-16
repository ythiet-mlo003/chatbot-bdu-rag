/**
 * Tệp: frontend/src/features/settings/UserSettingsModal.jsx
 * Phân hệ: Cài đặt cá nhân hóa người dùng
 * Mục đích:
 *   Cửa sổ Cài đặt mở rộng cân đối (`max-w-3xl`), cố định phần tiêu đề + nút X ở trên
 *   và nút Đăng xuất / Lưu cài đặt ở đáy; thân cuộn gọn đẹp.
 *   Cho phép tải & cắt khung ảnh đại diện, chọn 11 chủ đề màu/nền động, chỉnh độ rõ (15–100%)
 *   và đổi mật khẩu (hỏi mật khẩu cũ nếu tài khoản local, hoặc tạo mới nếu Google).
 */
import React, { useState, useRef, useEffect } from 'react';
import {
  X,
  Upload,
  LogOut,
  KeyRound,
  Palette,
  Sparkles,
  Eye,
  EyeOff,
  Lock,
  SlidersHorizontal,
} from 'lucide-react';
import { AVATAR_PRESETS } from '../../constants/campusAndLabels';
import { THEME_PRESETS, getThemePreset } from '../../constants/themePresets';
import { authApi } from '../../services/authApi';
import UserAvatarBadge from '../../components/common/UserAvatarBadge';
import AvatarImageCropper from '../../components/common/AvatarImageCropper';

export default function UserSettingsModal({
  open,
  user,
  token,
  currentTheme,
  currentOpacity,
  onPreviewTheme,
  onPreviewOpacity,
  onClose,
  onUpdated,
  onLogout,
  askConfirm,
  showNotice,
}) {
  const [tab, setTab] = useState('profile');
  const [sessions, setSessions] = useState([]);
  const [sessionLoading, setSessionLoading] = useState(false);
  const [sessionError, setSessionError] = useState('');
  const [displayName, setDisplayName] = useState(user?.display_name || '');
  const [email, setEmail] = useState(user?.email || '');
  const [avatar, setAvatar] = useState(user?.avatar || 'preset:blue');
  const [themePreset, setThemePreset] = useState(user?.theme_preset || currentTheme || 'bdu');
  const [themeOpacity, setThemeOpacity] = useState(user?.theme_opacity ?? currentOpacity ?? 75);

  const [oldPassword, setOldPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmNewPassword, setConfirmNewPassword] = useState('');
  const [showPwd, setShowPwd] = useState(false);

  const [rawCropImage, setRawCropImage] = useState(null);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState('');
  const fileRef = useRef(null);
  const prevOpenRef = useRef(false);

  // Chỉ đồng bộ giá trị form đúng 1 lần khi mở modal để không ghi đè lựa chọn xem trước
  useEffect(() => {
    if (open && !prevOpenRef.current && user) {
      setTab('profile'); setSessions([]); setSessionError('');
      setShowPwd(false);
      setDisplayName(user.display_name || '');
      setEmail(user.email || '');
      setAvatar(user.avatar || 'preset:blue');
      setThemePreset(user.theme_preset || currentTheme || 'bdu');
      setThemeOpacity(user.theme_opacity ?? currentOpacity ?? 75);
      setOldPassword('');
      setNewPassword('');
      setConfirmNewPassword('');
      setRawCropImage(null);
      setErr('');
    }
    prevOpenRef.current = open;
  }, [open, user, currentTheme, currentOpacity]);

  useEffect(() => {
    if (!open || !token || tab !== 'security') return;
    let live = true;
    setSessionLoading(true); setSessionError('');
    authApi.listSessions(token).then(data => { if (live) setSessions(data.sessions || []); })
      .catch(e => { if (live) setSessionError(e.message); }).finally(() => { if (live) setSessionLoading(false); });
    return () => { live = false; };
  }, [open, token, tab]);

  // Đóng cửa sổ cài đặt khi nhấn phím Escape (tránh đóng nhầm khi đang cắt ảnh hoặc lưu)
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e) => {
      if (e.key === 'Escape' && !saving && !rawCropImage) {
        e.preventDefault();
        if (onPreviewTheme) onPreviewTheme(user?.theme_preset || currentTheme || 'bdu');
        if (onPreviewOpacity) onPreviewOpacity(user?.theme_opacity ?? currentOpacity ?? 75);
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, saving, rawCropImage, user, currentTheme, currentOpacity, onPreviewTheme, onPreviewOpacity, onClose]);

  if (!open || !user) return null;

  const fmtDate = (value) => value ? new Date(value).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh' }) : 'Chưa có';
  const switchTab = (next) => {
    if (saving) return;
    setTab(next); setErr('');
    setOldPassword(''); setNewPassword(''); setConfirmNewPassword(''); setShowPwd(false);
    if (next !== 'appearance') { onPreviewTheme?.(user.theme_preset || 'bdu'); onPreviewOpacity?.(user.theme_opacity ?? 75); }
    else { onPreviewTheme?.(themePreset); onPreviewOpacity?.(themeOpacity); }
  };
  const revokeSession = (prefix) => askConfirm({
    title: prefix ? 'Đăng xuất thiết bị này?' : 'Đăng xuất các thiết bị khác?',
    message: 'Phiên hiện tại được giữ lại. Các phiên đã thu hồi phải đăng nhập lại.',
    confirmText: 'Thu hồi phiên', variant: 'danger',
    onConfirm: async () => {
      setSessionLoading(true); setSessionError('');
      try {
        if (prefix) await authApi.revokeSession(token, prefix); else await authApi.revokeOthers(token);
        const data = await authApi.listSessions(token); setSessions(data.sessions || []);
        showNotice('success', 'Đã thu hồi phiên đăng nhập.');
      } catch (error) { setSessionError(error.message); }
      finally { setSessionLoading(false); }
    }
  });

  const selectedThemeObj = getThemePreset(themePreset);
  const hasAnimatedEffect = selectedThemeObj.effect !== 'none';

  /** Đóng cửa sổ và hoàn tác xem trước nếu người dùng chưa lưu. */
  const handleClose = () => {
    if (saving) return;
    if (onPreviewTheme) onPreviewTheme(user.theme_preset || currentTheme || 'bdu');
    if (onPreviewOpacity) onPreviewOpacity(user.theme_opacity ?? currentOpacity ?? 75);
    onClose();
  };

  const handleAvatarFile = (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    if (!['image/jpeg','image/png','image/webp'].includes(file.type) || file.size > 5*1024*1024) {
      setErr('Vui lòng chọn ảnh PNG, JPG hoặc WEBP tối đa 5 MB.');
      return;
    }
    const reader = new FileReader();
    reader.onerror = () => setErr('Không đọc được tệp ảnh.');
    reader.onload = () => {
      setRawCropImage(reader.result);
      setErr('');
    };
    reader.readAsDataURL(file);
  };

  const handleSelectTheme = (id) => {
    setThemePreset(id);
    if (onPreviewTheme) onPreviewTheme(id);
  };

  const handleChangeOpacity = (val) => {
    const num = Number(val);
    setThemeOpacity(num);
    if (onPreviewOpacity) onPreviewOpacity(num);
  };

  const executeSave = async () => {
    setSaving(true);
    setErr('');
    try {
      const payload = tab === 'profile' ? { display_name: displayName.trim(), avatar }
        : tab === 'appearance' ? { theme_preset: themePreset, theme_opacity: themeOpacity }
        : { old_password: oldPassword, new_password: newPassword };
      const data = await authApi.updateProfile(token, payload);
      onUpdated(data.user);
      if (tab === 'security') {
        setSessions(prev => prev.filter(s => s.is_current));
        authApi.listSessions(token).then(res => setSessions(res.sessions || [])).catch(error => setSessionError(error.message));
      }
      setOldPassword('');
      setNewPassword('');
      setConfirmNewPassword('');
      showNotice('success', tab === 'security' ? 'Đã đổi mật khẩu và thu hồi các phiên khác.' : 'Lưu cài đặt thành công!');
    } catch (error) {
      setErr(error.message);
      showNotice('error', error.message);
    } finally {
      setSaving(false);
    }
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    setErr('');

    if (tab === 'profile' && !displayName.trim()) { setErr('Vui lòng nhập tên hiển thị.'); return; }
    if (tab === 'security') {
      if (newPassword.length < 12) {
        setErr('Mật khẩu mới phải có ít nhất 12 ký tự.');
        return;
      }
      if (newPassword !== confirmNewPassword) {
        setErr('Mật khẩu xác nhận không khớp.');
        return;
      }
      if (user.has_password && !oldPassword) {
        setErr('Vui lòng nhập mật khẩu cũ để xác nhận đổi mật khẩu.');
        return;
      }
    }

    askConfirm({
      title: 'Xác nhận lưu thay đổi',
      message: tab === 'security' ? 'Đổi mật khẩu sẽ đăng xuất tất cả thiết bị khác.' : 'Lưu các thay đổi trong mục hiện tại?',
      confirmText: 'Xác nhận lưu',
      onConfirm: executeSave,
    });
  };

  const handleRequestLogout = () => {
    askConfirm({
      title: 'Xác nhận đăng xuất',
      message: 'Bạn có muốn đăng xuất khỏi tài khoản hiện tại không?',
      confirmText: 'Đăng xuất',
      variant: 'danger',
      onConfirm: async () => {
        await onLogout();
      },
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-5 animate-fade-in">
      <div className="fixed inset-0 bg-slate-900/50 backdrop-blur-[2px]" onClick={handleClose} />

      <form
        onSubmit={handleSubmit}
        role="dialog" aria-modal="true" aria-labelledby="profile-title"
        className="relative z-10 flex w-full max-w-3xl max-h-[88dvh] flex-col overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-2xl dark:border-slate-800 dark:bg-slate-900 animate-scale-pop"
      >
        {/* Header cố định */}
        <div className="flex shrink-0 items-center justify-between border-b border-slate-200 px-6 py-4 dark:border-slate-800">
          <div>
            <h2 id="profile-title" className="text-lg font-bold text-slate-900 dark:text-white">Tài khoản & cài đặt</h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Hồ sơ, ảnh đại diện, chủ đề màu &amp; bảo mật tài khoản
            </p>
          </div>
          <button
            type="button"
            onClick={handleClose}
            aria-label="Đóng"
            className="flex h-9 w-9 items-center justify-center rounded-full text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200 transition"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Nội dung cuộn độc lập */}
        <nav aria-label="Các mục cài đặt" className="flex shrink-0 gap-1 border-b border-slate-200 px-4 py-2 dark:border-slate-800 sm:px-6">
          {[['profile','Hồ sơ'],['appearance','Giao diện'],['security','Bảo mật']].map(([id,label]) => <button type="button" key={id} disabled={saving} aria-pressed={tab===id} onClick={()=>switchTab(id)} className={`flex-1 rounded-lg px-2 py-2 text-xs font-semibold sm:text-sm ${tab===id?'bg-bdu-50 text-bdu-700 dark:bg-bdu-950/50 dark:text-bdu-300':'text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800'}`}>{label}</button>)}
        </nav>
        <div className="flex-1 overflow-y-auto custom-scrollbar px-6 py-5 space-y-5">
          {tab === 'profile' && <>
          {/* Ảnh đại diện & cắt khung */}
          <div className="space-y-3">
            <div className="flex flex-col sm:flex-row items-center gap-4 rounded-2xl border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-800/40">
              <UserAvatarBadge user={{ ...user, display_name: displayName, avatar }} size="lg" />
              <div className="flex-1 text-center sm:text-left space-y-2.5">
                <div className="flex flex-wrap items-center justify-center sm:justify-start gap-2">
                  <input
                    ref={fileRef}
                    type="file"
                    accept="image/jpeg,image/png,image/webp"
                    onChange={handleAvatarFile}
                    className="hidden"
                  />
                  <button
                    type="button"
                    onClick={() => fileRef.current?.click()}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-white border border-slate-300 px-3.5 py-1.5 text-xs font-semibold text-slate-700 hover:border-bdu-400 hover:text-bdu-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 transition"
                  >
                    <Upload className="h-3.5 w-3.5" />
                    Tải ảnh &amp; căn chỉnh khung
                  </button>
                </div>
                <div className="flex flex-wrap items-center justify-center sm:justify-start gap-2">
                  {AVATAR_PRESETS.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      title={p.label}
                      onClick={() => {
                        setAvatar(p.id);
                        setRawCropImage(null);
                      }}
                      className={`h-7 w-7 rounded-full bg-gradient-to-br ${p.bg} transition ${
                        avatar === p.id
                          ? 'ring-2 ring-offset-2 ring-bdu-600 dark:ring-offset-slate-900 scale-110'
                          : 'opacity-80 hover:opacity-100'
                      }`}
                    />
                  ))}
                </div>
              </div>
            </div>

            {rawCropImage && (
              <AvatarImageCropper
                imageSrc={rawCropImage}
                onApply={(croppedDataUrl) => {
                  setAvatar(croppedDataUrl);
                  setRawCropImage(null);
                }}
                onCancel={() => setRawCropImage(null)}
              />
            )}
          </div>

          {/* Thông tin tài khoản */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3.5">
            <div>
              <label className="mb-1 flex items-center gap-1 text-xs font-medium text-slate-500 dark:text-slate-400">
                <Lock className="h-3 w-3" />
                Tên đăng nhập (không thể sửa)
              </label>
              <input
                type="text"
                disabled
                value={user.username}
                className="w-full cursor-not-allowed rounded-xl border border-slate-200 bg-slate-100 px-3.5 py-2 text-sm text-slate-500 dark:border-slate-800 dark:bg-slate-800/60 dark:text-slate-400"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                Tên hiển thị
              </label>
              <input
                type="text"
                required
                maxLength={80}
                autoComplete="name"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2 text-sm text-slate-900 focus:border-bdu-500 focus:bg-white focus:outline-none dark:border-slate-700 dark:bg-slate-800 dark:text-white"
              />
            </div>

            <div>
              <label className="mb-1 flex items-center gap-1 text-xs font-medium text-slate-500 dark:text-slate-400">
                <Lock className="h-3 w-3" />
                Email đăng nhập
              </label>
              <input
                type="email"
                readOnly
                value={email}
                placeholder="example@bdu.edu.vn"
                className="w-full cursor-not-allowed rounded-xl border border-slate-200 bg-slate-100 px-3.5 py-2 text-sm text-slate-500 focus:outline-none dark:border-slate-800 dark:bg-slate-800/60 dark:text-slate-400"
              />
            </div>
          </div>

          <div className="rounded-2xl border border-slate-200 bg-slate-50/70 p-4 text-xs dark:border-slate-800 dark:bg-slate-800/40">
            <div className="mb-3 font-semibold text-slate-800 dark:text-slate-200">Thông tin tài khoản</div>
            <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2 text-slate-600 dark:text-slate-300">
              <div><dt className="text-slate-500">Vai trò hệ thống</dt><dd className="mt-1 font-medium">{({student:'Người dùng',admin:'Quản trị viên',content_editor:'Biên tập viên'})[user.role] || 'Người dùng'}</dd></div>
              <div><dt className="text-slate-500">Mã sinh viên (nếu đã được cấp)</dt><dd className="mt-1 font-medium">{user.student_id || 'Chưa cung cấp'}</dd></div>
              <div><dt className="text-slate-500">Ngày tạo tài khoản</dt><dd className="mt-1">{fmtDate(user.created_at)}</dd></div>
              <div><dt className="text-slate-500">Lần đăng nhập gần nhất</dt><dd className="mt-1">{fmtDate(user.last_login_at)}</dd></div>
            </dl>
            <p className="mt-3 text-[11px] text-slate-500">Liên hệ quản trị viên nếu cần xác minh hoặc đổi email. Vai trò người dùng không xác nhận tình trạng sinh viên của trường.</p>
          </div>
          </>}
          {tab === 'appearance' && <>
          {/* Chủ đề màu & hiệu ứng động + thanh chỉnh độ rõ */}
          <div className="space-y-3.5 rounded-2xl border border-slate-200 p-4 dark:border-slate-800">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-1.5 text-xs font-bold text-slate-800 dark:text-slate-200">
                <Palette className="h-4 w-4 text-bdu-600" />
                Chủ đề màu &amp; Hiệu ứng nền động
              </div>
              <span className="text-[11px] text-slate-400">Xem trước trực tiếp</span>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2.5">
              {THEME_PRESETS.map((t) => {
                const selected = themePreset === t.id;
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => handleSelectTheme(t.id)}
                    className={`flex flex-col items-start gap-1.5 rounded-xl border p-2.5 text-left transition ${
                      selected
                        ? 'border-bdu-500 bg-bdu-50/70 ring-1 ring-bdu-400 dark:bg-bdu-950/40'
                        : 'border-slate-200 hover:border-slate-300 dark:border-slate-700 dark:hover:border-slate-600'
                    }`}
                  >
                    <div className="flex w-full items-center justify-between">
                      <span className="h-5 w-11 rounded-full shadow-inner" style={{ background: t.swatch }} />
                      {t.effect !== 'none' && <Sparkles className="h-3.5 w-3.5 text-bdu-500" />}
                    </div>
                    <span className="text-[11px] font-semibold text-slate-700 dark:text-slate-200 leading-tight">
                      {t.name}
                    </span>
                  </button>
                );
              })}
            </div>

            <div
              className={`rounded-xl border p-3 transition ${
                hasAnimatedEffect
                  ? 'border-bdu-200 bg-bdu-50/50 dark:border-bdu-800 dark:bg-bdu-950/30'
                  : 'border-slate-200 bg-slate-50/60 opacity-60 dark:border-slate-800 dark:bg-slate-800/40'
              }`}
            >
              <div className="mb-1.5 flex items-center justify-between text-xs">
                <span className="flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-200">
                  <SlidersHorizontal className="h-3.5 w-3.5 text-bdu-600" />
                  Độ rõ hiệu ứng động ({selectedThemeObj.name})
                </span>
                <span className="rounded-md bg-white px-2 py-0.5 font-mono text-[11px] font-bold text-bdu-700 shadow-sm dark:bg-slate-900 dark:text-bdu-300">
                  {themeOpacity}%
                </span>
              </div>
              <div className="flex items-center gap-3">
                <span className="text-[11px] text-slate-400">Mờ nhẹ</span>
                <input
                  type="range"
                  min={10}
                  max={100}
                  step={5}
                  disabled={!hasAnimatedEffect}
                  value={themeOpacity}
                  onChange={(e) => handleChangeOpacity(e.target.value)}
                  className="flex-1 accent-bdu-600 cursor-pointer disabled:cursor-not-allowed"
                />
                <span className="text-[11px] text-slate-400">Rõ nét</span>
              </div>
              {!hasAnimatedEffect && (
                <p className="mt-1 text-[11px] text-slate-400">
                  Chọn chủ đề có biểu tượng ✨ (Hoa anh đào, Mùa thu, Tuyết rơi, Đom đóm, Mưa dịu nhẹ, Cực quang) để chỉnh độ rõ.
                </p>
              )}
            </div>
          </div>

          </>}
          {tab === 'security' && <>
          {/* Đổi mật khẩu */}
          <div className="space-y-3 rounded-2xl border border-slate-200 p-4 dark:border-slate-800">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-1.5 text-xs font-bold text-slate-800 dark:text-slate-200">
                <KeyRound className="h-4 w-4 text-bdu-600" />
                Đổi mật khẩu
              </div>
              <button
                type="button"
                onClick={() => setShowPwd((v) => !v)}
                className="inline-flex items-center gap-1 text-[11px] text-slate-500 hover:text-slate-700 dark:hover:text-slate-300"
              >
                {showPwd ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                {showPwd ? 'Ẩn' : 'Hiện'}
              </button>
            </div>

            <div className={`grid grid-cols-1 ${user.has_password ? 'md:grid-cols-3' : 'md:grid-cols-2'} gap-3`}>
              {user.has_password && (
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                    Mật khẩu cũ
                  </label>
                  <input
                    type={showPwd ? 'text' : 'password'}
                    autoComplete="current-password"
                    maxLength={128}
                    value={oldPassword}
                    onChange={(e) => setOldPassword(e.target.value)}
                    placeholder="Nhập mật khẩu hiện tại"
                    className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2 text-sm text-slate-900 focus:border-bdu-500 focus:bg-white focus:outline-none dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                  />
                </div>
              )}

              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                  Mật khẩu mới
                </label>
                <input
                  type={showPwd ? 'text' : 'password'}
                  autoComplete="new-password"
                  maxLength={128}
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="Ít nhất 12 ký tự"
                  className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2 text-sm text-slate-900 focus:border-bdu-500 focus:bg-white focus:outline-none dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                  Xác nhận mật khẩu mới
                </label>
                <input
                  type={showPwd ? 'text' : 'password'}
                  autoComplete="new-password"
                  maxLength={128}
                  value={confirmNewPassword}
                  onChange={(e) => setConfirmNewPassword(e.target.value)}
                  placeholder="Nhập lại mật khẩu mới"
                  className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2 text-sm text-slate-900 focus:border-bdu-500 focus:bg-white focus:outline-none dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                />
              </div>
            </div>
          </div>

          <p className="text-xs text-slate-500">Mật khẩu mới tối thiểu 12 ký tự. Sau khi đổi, các thiết bị khác sẽ bị đăng xuất.</p>
          <section className="space-y-3 rounded-2xl border border-slate-200 p-4 dark:border-slate-800">
            <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-sm font-bold">Thiết bị đăng nhập</h3><button type="button" disabled={sessionLoading || !sessions.some(s=>!s.is_current)} onClick={()=>revokeSession(null)} className="text-xs font-semibold text-red-600 disabled:opacity-40">Đăng xuất các thiết bị khác</button></div>
            {sessionError && <p role="alert" className="text-xs text-red-600">{sessionError}</p>}
            {sessionLoading && <p role="status" className="text-xs text-slate-500">Đang tải phiên đăng nhập…</p>}
            {!sessionLoading && sessions.length===0 && !sessionError && <p className="text-xs text-slate-500">Không có phiên đang hoạt động.</p>}
            {sessions.map(s => <div key={s.session_prefix} className="flex items-start gap-3 rounded-xl bg-slate-50 p-3 dark:bg-slate-800/60"><div className="min-w-0 flex-1 text-xs"><p className="break-words font-medium">{s.is_current?'Thiết bị hiện tại':(s.user_agent || 'Trình duyệt web')}</p>{s.is_current && <p className="mt-1 break-words text-slate-500">{s.user_agent}</p>}<p className="mt-1 text-slate-500">Đăng nhập: {fmtDate(s.created_at)} · Hết hạn: {fmtDate(s.expires_at)}</p></div>{!s.is_current && <button type="button" disabled={sessionLoading} onClick={()=>revokeSession(s.session_prefix)} className="shrink-0 text-xs font-semibold text-red-600">Thu hồi</button>}</div>)}
          </section>
          </>}
          {err && (
            <div className="rounded-xl bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700 dark:bg-red-950/50 dark:text-red-300">
              {err}
            </div>
          )}
        </div>

        {/* Footer cố định */}
        <div className="flex shrink-0 flex-col-reverse sm:flex-row items-center justify-between gap-2.5 border-t border-slate-200 bg-slate-50/70 px-6 py-3.5 dark:border-slate-800 dark:bg-slate-900/95">
          <button
            type="button"
            onClick={handleRequestLogout}
            disabled={saving || sessionLoading}
            className="w-full sm:w-auto inline-flex items-center justify-center gap-1.5 rounded-xl border border-red-200 bg-white px-4 py-2 text-xs font-semibold text-red-600 hover:bg-red-50 dark:border-red-900/60 dark:bg-slate-900 dark:text-red-400 dark:hover:bg-red-950/40 transition"
          >
            <LogOut className="h-3.5 w-3.5" />
            Đăng xuất
          </button>

          <button
            type="submit"
            disabled={saving || (tab === 'security' && (!user.has_password || !newPassword))}
            className="w-full sm:w-auto rounded-xl bdu-gradient bdu-gradient-hover px-6 py-2.5 text-sm font-semibold text-white shadow-sm disabled:opacity-60 transition"
          >
            {saving ? 'Đang lưu…' : tab==='security' ? 'Đổi mật khẩu' : tab==='profile' ? 'Lưu hồ sơ' : 'Lưu giao diện'}
          </button>
        </div>
      </form>
    </div>
  );
}
