/**
 * Tệp: frontend/src/features/admin/tabs/UiCustomizationTab.jsx
 * Phân hệ: Quản trị Admin — Tab Tùy biến Giao diện & Câu hỏi chủ đề
 * Mục đích:
 *   Cho phép Quản trị viên toàn quyền tùy chỉnh giao diện người dùng mà không cần sửa code:
 *     1) Quản lý Logo / ảnh đại diện ChatBDU (tải ảnh + cắt khung tròn hoặc khôi phục mặc định)
 *     2) Quản lý danh sách câu hỏi chủ đề khởi đầu (`starter_prompts`: thêm, sửa, bật/tắt, đổi thứ tự, xóa, khôi phục mặc định)
 *     3) Thông báo toàn trường (Announcement Banner) & Cảnh báo dưới khung chat (`welcome_notice`)
 *     4) Tên hiển thị Chatbot, Quyền truy cập khách / Đăng ký / Google Login
 */
import React, { useState, useEffect, useCallback, useRef } from 'react';
import {
  Plus,
  Trash2,
  ArrowUp,
  ArrowDown,
  Save,
  RotateCcw,
  Megaphone,
  Upload,
  Sparkles,
  Shield,
} from 'lucide-react';
import { adminApi } from '../../../services/adminApi';
import BotLogoAvatar, { DEFAULT_BOT_AVATAR } from '../../../components/common/BotLogoAvatar';
import AvatarImageCropper from '../../../components/common/AvatarImageCropper';

export default function UiCustomizationTab({
  token,
  askConfirm,
  showNotice,
  onPublicConfigChanged,
}) {
  const [loading, setLoading] = useState(true);
  const [savingUi, setSavingUi] = useState(false);
  const [savingStarters, setSavingStarters] = useState(false);

  const logoInputRef = useRef(null);
  const [cropRawImage, setCropRawImage] = useState(null);

  // Cấu hình UI tổng thể từ bảng system_configs
  const [uiForm, setUiForm] = useState({
    chatbot_title: 'ChatBDU',
    bot_avatar_url: DEFAULT_BOT_AVATAR,
    welcome_notice: '',
    announcement_banner: '',
    announcement_enabled: false,
    allow_guest_chat: true,
    allow_registration: true,
    allow_google_login: false,
    show_starter_prompts: true,
    max_message_chars: 4000,
    max_history_turns: 20,
  });

  // Danh sách câu hỏi chủ đề khởi đầu (bảng starter_prompts)
  const [starters, setStarters] = useState([]);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const res = await adminApi.getConfig(token);
      const cfg = res.config || {};
      setUiForm({
        chatbot_title: cfg.chatbot_title ?? 'ChatBDU',
        bot_avatar_url:
          !cfg.bot_avatar_url || cfg.bot_avatar_url === '/bdu-bot-avatar.jpg'
            ? DEFAULT_BOT_AVATAR
            : cfg.bot_avatar_url,
        welcome_notice: cfg.welcome_notice ?? '',
        announcement_banner: cfg.announcement_banner ?? '',
        announcement_enabled: Boolean(cfg.announcement_enabled),
        allow_guest_chat: cfg.allow_guest_chat !== false,
        allow_registration: cfg.allow_registration !== false,
        allow_google_login: false,
        show_starter_prompts: cfg.show_starter_prompts !== false,
        max_message_chars: Number(cfg.max_message_chars || 4000),
        max_history_turns: Number(cfg.max_history_turns || 20),
      });
      setStarters(Array.isArray(res.starter_prompts) ? res.starter_prompts : []);
    } catch (err) {
      showNotice?.('error', err.message || 'Không tải được cấu hình giao diện.');
    } finally {
      setLoading(false);
    }
  }, [token, showNotice]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  // Bật / tắt nhanh hiển thị thẻ câu hỏi chủ đề trên màn hình chào trang chủ
  const handleToggleShowStarters = () => {
    const nextVal = !uiForm.show_starter_prompts;
    askConfirm({
      title: nextVal ? 'Bật hiển thị câu hỏi chủ đề' : 'Tắt hiển thị câu hỏi chủ đề',
      message: nextVal
        ? 'Các thẻ câu hỏi chủ đề sẽ hiển thị lại trên màn hình chào và khung nhập câu hỏi nằm ở phía dưới.'
        : 'Các thẻ câu hỏi chủ đề sẽ ẩn khỏi trang chủ, đồng thời khung nhập câu hỏi sẽ được đưa ra chính giữa màn hình.',
      confirmLabel: nextVal ? 'Bật hiển thị' : 'Tắt hiển thị',
      tone: nextVal ? 'primary' : 'warning',
      onConfirm: async () => {
        setSavingStarters(true);
        try {
          await adminApi.updateConfig(token, { show_starter_prompts: nextVal });
          setUiForm((prev) => ({ ...prev, show_starter_prompts: nextVal }));
          onPublicConfigChanged?.();
          showNotice(
            'success',
            nextVal
              ? 'Đã bật hiển thị câu hỏi chủ đề trên trang chủ!'
              : 'Câu hỏi chủ đề đang được tắt hiển thị trên trang chủ.',
          );
        } catch (err) {
          showNotice('error', err.message || 'Cập nhật trạng thái hiển thị thất bại.');
        } finally {
          setSavingStarters(false);
        }
      },
    });
  };

  // --- Thao tác Starter Prompts ---
  const addStarter = () => {
    setStarters((prev) => [
      ...prev,
      { category: 'Chủ đề mới', title: 'Câu hỏi gợi ý mới', question: '', is_active: true },
    ]);
  };

  const updateStarter = (idx, field, val) => {
    setStarters((prev) => prev.map((item, i) => (i === idx ? { ...item, [field]: val } : item)));
  };

  const moveStarter = (idx, dir) => {
    const target = idx + dir;
    if (target < 0 || target >= starters.length) return;
    setStarters((prev) => {
      const copy = [...prev];
      const [moved] = copy.splice(idx, 1);
      copy.splice(target, 0, moved);
      return copy;
    });
  };

  const removeStarter = (idx) => {
    setStarters((prev) => prev.filter((_, i) => i !== idx));
  };

  const handleSaveStarters = () => {
    const valid = starters.filter((s) => s.title.trim() && s.question.trim());
    askConfirm({
      title: 'Lưu câu hỏi chủ đề khởi đầu',
      message: `Cập nhật ${valid.length} thẻ câu hỏi chủ đề hiển thị trên màn hình chào của sinh viên?`,
      confirmLabel: 'Lưu danh sách',
      onConfirm: async () => {
        setSavingStarters(true);
        try {
          const payload = valid.map((s) => ({
            category: s.category.trim() || 'Chung',
            title: s.title.trim(),
            question: s.question.trim(),
            is_active: s.is_active !== false,
          }));
          const res = await adminApi.replaceStarterPrompts(token, payload);
          setStarters(res.starter_prompts || []);
          onPublicConfigChanged?.();
          showNotice('success', 'Đã cập nhật danh sách câu hỏi chủ đề!');
        } catch (err) {
          showNotice('error', err.message || 'Lưu câu hỏi chủ đề thất bại.');
        } finally {
          setSavingStarters(false);
        }
      },
    });
  };

  const handleResetStarters = () => {
    askConfirm({
      title: 'Khôi phục câu hỏi chủ đề mặc định',
      message: 'Thao tác này sẽ thay thế danh sách hiện tại bằng 6 chủ đề BDU gốc. Tiếp tục?',
      confirmLabel: 'Khôi phục',
      tone: 'warning',
      onConfirm: async () => {
        setSavingStarters(true);
        try {
          const res = await adminApi.resetStarterPrompts(token);
          setStarters(res.starter_prompts || []);
          onPublicConfigChanged?.();
          showNotice('success', 'Đã khôi phục 6 câu hỏi chủ đề mặc định.');
        } catch (err) {
          showNotice('error', err.message || 'Khôi phục thất bại.');
        } finally {
          setSavingStarters(false);
        }
      },
    });
  };

  // --- Xử lý chọn & cắt Logo / Avatar ChatBDU ---
  const handleSelectLogoFile = (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    if (!file.type.startsWith('image/')) {
      showNotice('error', 'Vui lòng chọn tệp hình ảnh (PNG, JPG, WEBP...).');
      return;
    }
    const reader = new FileReader();
    reader.onload = () => setCropRawImage(reader.result);
    reader.readAsDataURL(file);
  };

  // --- Lưu toàn bộ Cấu hình UI ---
  const handleSaveUiConfig = () => {
    askConfirm({
      title: 'Xác nhận lưu cấu hình giao diện',
      message: 'Lưu logo, tên hiển thị ChatBDU, thông báo toàn trường và quyền truy cập?',
      confirmLabel: 'Lưu cấu hình',
      onConfirm: async () => {
        setSavingUi(true);
        try {
          await adminApi.updateConfig(token, uiForm);
          onPublicConfigChanged?.();
          showNotice('success', 'Đã lưu cấu hình giao diện & áp dụng ngay!');
        } catch (err) {
          showNotice('error', err.message || 'Không thể lưu cấu hình giao diện.');
        } finally {
          setSavingUi(false);
        }
      },
    });
  };

  if (loading) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500 dark:border-slate-800 dark:bg-slate-900">
        Đang tải cấu hình giao diện...
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* 1. Logo ChatBDU, Thông báo toàn trường, Tiêu đề & Quyền truy cập */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
            <Megaphone className="h-4 w-4 text-bdu-600" />
            Logo, Tên hiển thị ChatBDU &amp; Quyền truy cập
          </h3>
          <button
            type="button"
            disabled={savingUi}
            onClick={handleSaveUiConfig}
            className="inline-flex items-center gap-1.5 rounded-xl bdu-gradient px-4 py-2 text-xs font-semibold text-white shadow-sm hover:opacity-95 disabled:opacity-60 transition"
          >
            <Save className="h-3.5 w-3.5" />
            Lưu cấu hình giao diện
          </button>
        </div>

        {/* Đổi Logo / Ảnh đại diện của ChatBDU */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-800/40">
          <div className="flex items-center gap-4">
            <BotLogoAvatar src={uiForm.bot_avatar_url} size="xl" />
            <div className="text-xs space-y-1">
              <div className="font-bold text-slate-800 dark:text-slate-100">
                Logo / Ảnh đại diện ChatBDU
              </div>
              <p className="text-slate-500 dark:text-slate-400">
                Hiển thị ở biểu tượng ứng dụng, thanh tiêu đề, avatar trả lời và tab trình duyệt.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <input
              ref={logoInputRef}
              type="file"
              accept="image/*"
              onChange={handleSelectLogoFile}
              className="hidden"
            />
            <button
              type="button"
              onClick={() => logoInputRef.current?.click()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-bdu-300 bg-white px-3.5 py-2 text-xs font-semibold text-bdu-700 hover:bg-bdu-50 dark:border-bdu-700 dark:bg-slate-900 dark:text-bdu-300 transition"
            >
              <Upload className="h-3.5 w-3.5" />
              Tải logo &amp; căn khung
            </button>
            {uiForm.bot_avatar_url !== DEFAULT_BOT_AVATAR && (
              <button
                type="button"
                onClick={() => setUiForm({ ...uiForm, bot_avatar_url: DEFAULT_BOT_AVATAR })}
                className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300 transition"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                Mặc định
              </button>
            )}
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
          <div>
            <label className="block font-semibold text-slate-700 dark:text-slate-300 mb-1">
              Tên hiển thị trên thanh Header
            </label>
            <input
              type="text"
              value={uiForm.chatbot_title}
              onChange={(e) => setUiForm({ ...uiForm, chatbot_title: e.target.value })}
              className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block font-semibold text-slate-700 dark:text-slate-300 mb-1">
                Giới hạn ký tự câu hỏi
              </label>
              <input
                type="number"
                min={200}
                max={12000}
                value={uiForm.max_message_chars}
                onChange={(e) => setUiForm({ ...uiForm, max_message_chars: Number(e.target.value) })}
                className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-700 dark:text-slate-300 mb-1">
                Số lượt nhớ ngữ cảnh
              </label>
              <input
                type="number"
                min={4}
                max={100}
                value={uiForm.max_history_turns}
                onChange={(e) => setUiForm({ ...uiForm, max_history_turns: Number(e.target.value) })}
                className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
              />
            </div>
          </div>
        </div>

        <div className="text-xs">
          <label className="block font-semibold text-slate-700 dark:text-slate-300 mb-1">
            Dòng lưu ý dưới khung nhập câu hỏi
          </label>
          <input
            type="text"
            value={uiForm.welcome_notice}
            onChange={(e) => setUiForm({ ...uiForm, welcome_notice: e.target.value })}
            className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
          />
        </div>

        {/* Dải thông báo khẩn / nhắc lịch */}
        <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 space-y-2.5 dark:border-slate-800 dark:bg-slate-800/50 text-xs">
          <label className="flex items-center gap-2 font-semibold text-slate-800 dark:text-slate-200 cursor-pointer">
            <input
              type="checkbox"
              checked={uiForm.announcement_enabled}
              onChange={(e) => setUiForm({ ...uiForm, announcement_enabled: e.target.checked })}
              className="rounded border-slate-300 text-bdu-600 focus:ring-bdu-500"
            />
            Bật dải thông báo toàn trường phía trên khung chat (Banner)
          </label>
          <input
            type="text"
            value={uiForm.announcement_banner}
            onChange={(e) => setUiForm({ ...uiForm, announcement_banner: e.target.value })}
            placeholder="Ví dụ: Thông báo hạn đóng học phí HK2 năm học 2025-2026 đến hết ngày 30/05..."
            className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900"
          />
        </div>

        {/* Công tắc bật/tắt quyền truy cập */}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs pt-1">
          <ToggleOption
            icon={<Shield className="h-3.5 w-3.5 text-bdu-600" />}
            label="Cho phép khách hỏi chưa đăng nhập"
            checked={uiForm.allow_guest_chat}
            onChange={(v) => setUiForm({ ...uiForm, allow_guest_chat: v })}
          />
          <ToggleOption
            icon={<Shield className="h-3.5 w-3.5 text-bdu-600" />}
            label="Cho phép sinh viên tự đăng ký"
            checked={uiForm.allow_registration}
            onChange={(v) => setUiForm({ ...uiForm, allow_registration: v })}
          />
          <div className="rounded-xl border border-slate-200 p-3 text-xs text-slate-500 dark:border-slate-800">
            <span className="font-semibold">Google Login: chưa kích hoạt</span><p className="mt-1">Cần cấu hình Google Identity và kiểm tra token tại Backend trước khi mở.</p>
          </div>
        </div>
      </section>

      {/* 2. Quản lý Câu hỏi chủ đề khởi đầu (Starter Prompts) */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
              <Sparkles className="h-4 w-4 text-bdu-600" />
              Câu hỏi chủ đề khởi đầu ({starters.length})
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">
              Các thẻ gợi ý hiển thị ngay khi sinh viên mở cuộc trò chuyện mới.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Nút công tắc bật/tắt hiển thị thẻ chủ đề trên trang chủ */}
            <button
              type="button"
              role="switch"
              aria-checked={uiForm.show_starter_prompts}
              disabled={savingStarters}
              onClick={handleToggleShowStarters}
              title="Bật hoặc tắt hiển thị thẻ câu hỏi chủ đề ngoài trang chủ"
              className={`inline-flex items-center gap-2 rounded-xl border px-3 py-1.5 text-xs font-semibold transition ${
                uiForm.show_starter_prompts
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-100 dark:border-emerald-800/70 dark:bg-emerald-950/40 dark:text-emerald-300'
                  : 'border-slate-300 bg-slate-100 text-slate-600 hover:bg-slate-200 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300'
              }`}
            >
              <span>{uiForm.show_starter_prompts ? 'Đang bật hiển thị' : 'Đang tắt hiển thị'}</span>
              <span
                className={`relative inline-flex h-4 w-7 shrink-0 items-center rounded-full transition-colors ${
                  uiForm.show_starter_prompts ? 'bg-emerald-500' : 'bg-slate-400 dark:bg-slate-600'
                }`}
              >
                <span
                  className={`inline-block h-3 w-3 transform rounded-full bg-white shadow transition-transform ${
                    uiForm.show_starter_prompts ? 'translate-x-3.5' : 'translate-x-0.5'
                  }`}
                />
              </span>
            </button>
            <button
              type="button"
              onClick={addStarter}
              className="inline-flex items-center gap-1 rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 transition"
            >
              <Plus className="h-3.5 w-3.5" />
              Thêm chủ đề
            </button>
            <button
              type="button"
              onClick={handleResetStarters}
              className="inline-flex items-center gap-1 rounded-xl border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-800 hover:bg-amber-100 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300 transition"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Mặc định BDU
            </button>
            <button
              type="button"
              disabled={savingStarters}
              onClick={handleSaveStarters}
              className="inline-flex items-center gap-1.5 rounded-xl bdu-gradient px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:opacity-95 transition"
            >
              <Save className="h-3.5 w-3.5" />
              Lưu chủ đề
            </button>
          </div>
        </div>

        {!uiForm.show_starter_prompts && (
          <div className="rounded-xl border border-amber-200/90 bg-amber-50/80 px-3.5 py-2.5 text-xs text-amber-800 dark:border-amber-800/70 dark:bg-amber-950/40 dark:text-amber-200">
            Câu hỏi chủ đề đang được <strong>tắt hiển thị</strong> trên trang chủ.
          </div>
        )}

        <div className={`space-y-2.5 transition-opacity ${uiForm.show_starter_prompts ? '' : 'opacity-60'}`}>
          {starters.map((item, idx) => (
            <div
              key={idx}
              className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-800/40 space-y-2"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="rounded bg-slate-200 px-1.5 py-0.5 font-mono text-[11px] font-bold text-slate-600 dark:bg-slate-700 dark:text-slate-300">
                    #{idx + 1}
                  </span>
                  <label className="flex items-center gap-1.5 text-xs font-medium text-slate-700 dark:text-slate-300 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={item.is_active !== false}
                      onChange={(e) => updateStarter(idx, 'is_active', e.target.checked)}
                      className="rounded border-slate-300 text-bdu-600"
                    />
                    Hiển thị
                  </label>
                </div>

                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => moveStarter(idx, -1)}
                    disabled={idx === 0}
                    className="rounded-lg p-1 text-slate-500 hover:bg-slate-200 disabled:opacity-30 dark:hover:bg-slate-700"
                    title="Đưa lên"
                  >
                    <ArrowUp className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={() => moveStarter(idx, 1)}
                    disabled={idx === starters.length - 1}
                    className="rounded-lg p-1 text-slate-500 hover:bg-slate-200 disabled:opacity-30 dark:hover:bg-slate-700"
                    title="Đưa xuống"
                  >
                    <ArrowDown className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={() => removeStarter(idx)}
                    className="rounded-lg p-1 text-rose-500 hover:bg-rose-50 dark:hover:bg-rose-950/40"
                    title="Xóa thẻ"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-4 gap-2 text-xs">
                <input
                  type="text"
                  value={item.category}
                  onChange={(e) => updateStarter(idx, 'category', e.target.value)}
                  placeholder="Nhóm (vd: Học phí)"
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
                />
                <input
                  type="text"
                  value={item.title}
                  onChange={(e) => updateStarter(idx, 'title', e.target.value)}
                  placeholder="Tiêu đề ngắn hiển thị trên thẻ"
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
                />
                <input
                  type="text"
                  value={item.question}
                  onChange={(e) => updateStarter(idx, 'question', e.target.value)}
                  placeholder="Câu hỏi đầy đủ sẽ gửi vào chat khi bấm"
                  className="md:col-span-2 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
                />
              </div>
            </div>
          ))}
        </div>
      </section>

      {cropRawImage && (
        <AvatarImageCropper
          imageSrc={cropRawImage}
          outputFormat="auto"
          onCancel={() => setCropRawImage(null)}
          onApply={(croppedDataUrl) => {
            setUiForm((prev) => ({ ...prev, bot_avatar_url: croppedDataUrl }));
            setCropRawImage(null);
            showNotice('success', 'Đã cắt logo mới — hãy bấm "Lưu cấu hình giao diện" để áp dụng toàn hệ thống.');
          }}
        />
      )}
    </div>
  );
}

function ToggleOption({ icon, label, checked, onChange }) {
  return (
    <label className="flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2.5 cursor-pointer hover:border-bdu-300 dark:border-slate-800 dark:bg-slate-800/50">
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        className="rounded border-slate-300 text-bdu-600 focus:ring-bdu-500"
      />
      {icon}
      <span className="font-medium text-slate-700 dark:text-slate-200">{label}</span>
    </label>
  );
}
