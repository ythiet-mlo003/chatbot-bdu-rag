/**
 * Tệp: frontend/src/features/admin/tabs/PromptVersioningTab.jsx
 * Phân hệ: Quản trị Admin — Tab Quản lý Prompt & Lịch sử phiên bản (Rollback)
 * Mục đích:
 *   Cho phép Quản trị viên xem, chỉnh sửa và lưu phiên bản mới cho hai Prompt lõi:
 *     - `rag_system_prompt` (Chiến lược sinh câu trả lời từ chứng cứ)
 *     - `dialogue_planner` (Bộ lập kế hoạch hội thoại & trích xuất chủ đề/ngành/cơ sở)
 *   Kèm ghi chú thay đổi (`change_note`), lịch sử phiên bản để Rollback 1-click và khôi phục bản chuẩn v1.0-stable.
 */
import React, { useState, useEffect, useCallback } from 'react';
import { History, Save, RotateCcw, CheckCircle2, FileCode2 } from 'lucide-react';
import { adminApi } from '../../../services/adminApi';

const PROMPT_TABS = [
  {
    key: 'rag_system_prompt',
    title: 'System Prompt trả lời RAG',
    desc: 'Quy tắc trích dẫn, văn phong, chống bịa đặt và định dạng câu trả lời gửi LLM.',
  },
  {
    key: 'dialogue_planner',
    title: 'Prompt Dialogue Planner',
    desc: 'Hướng dẫn lập kế hoạch hội thoại, nối ngữ cảnh nhiều lượt và phát hiện chuyển chủ đề.',
  },
];

export default function PromptVersioningTab({ token, askConfirm, showNotice }) {
  const [selectedKey, setSelectedKey] = useState('rag_system_prompt');
  const [content, setContent] = useState('');
  const [changeNote, setChangeNote] = useState('');
  const [versions, setVersions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  const loadPrompts = useCallback(async () => {
    setLoading(true);
    try {
      const [cfgRes, listRes] = await Promise.all([
        adminApi.getConfig(token),
        adminApi.listPrompts(token, selectedKey),
      ]);
      const activeMap = cfgRes.active_prompts || {};
      setContent(activeMap[selectedKey] || '');
      setVersions(listRes.prompts || []);
    } catch (err) {
      showNotice?.('error', err.message || 'Không tải được dữ liệu Prompt.');
    } finally {
      setLoading(false);
    }
  }, [token, selectedKey, showNotice]);

  useEffect(() => {
    loadPrompts();
  }, [loadPrompts]);

  const handleSaveNewVersion = () => {
    if (!content.trim() || content.trim().length < 10) {
      showNotice('error', 'Nội dung Prompt phải có ít nhất 10 ký tự.');
      return;
    }
    askConfirm({
      title: 'Lưu phiên bản Prompt mới',
      message: `Tạo phiên bản mới cho "${selectedKey}" và kích hoạt ngay vào hệ thống?`,
      confirmLabel: 'Lưu & Kích hoạt',
      onConfirm: async () => {
        setSaving(true);
        try {
          await adminApi.createPromptVersion(token, {
            prompt_key: selectedKey,
            content,
            change_note: changeNote.trim() || 'Cập nhật qua trang Quản trị',
          });
          setChangeNote('');
          await loadPrompts();
          showNotice('success', 'Đã lưu phiên bản Prompt mới và kích hoạt!');
        } catch (err) {
          showNotice('error', err.message || 'Lưu Prompt thất bại.');
        } finally {
          setSaving(false);
        }
      },
    });
  };

  const handleRollback = (ver) => {
    askConfirm({
      title: `Khôi phục phiên bản v${ver.version_no}`,
      message: `Kích hoạt lại phiên bản v${ver.version_no} (${ver.change_note || 'không ghi chú'}) làm bản đang chạy?`,
      confirmLabel: 'Rollback ngay',
      tone: 'warning',
      onConfirm: async () => {
        try {
          await adminApi.activatePromptVersion(token, ver.id);
          await loadPrompts();
          showNotice('success', `Đã Rollback về phiên bản v${ver.version_no}.`);
        } catch (err) {
          showNotice('error', err.message || 'Rollback thất bại.');
        }
      },
    });
  };

  const handleResetOriginal = () => {
    askConfirm({
      title: 'Khôi phục cả 2 Prompt về nguyên bản v1.0-stable',
      message: 'Hệ thống sẽ tạo phiên bản mới mang nguyên văn bản chuẩn v1.0-stable cho cả System Prompt và Planner Prompt. Tiếp tục?',
      confirmLabel: 'Khôi phục gốc',
      tone: 'warning',
      onConfirm: async () => {
        try {
          await adminApi.resetPromptsDefault(token);
          await loadPrompts();
          showNotice('success', 'Đã khôi phục nguyên bản Prompt chuẩn v1.0-stable.');
        } catch (err) {
          showNotice('error', err.message || 'Khôi phục thất bại.');
        }
      },
    });
  };

  const activeMeta = PROMPT_TABS.find((p) => p.key === selectedKey) || PROMPT_TABS[0];

  return (
    <div className="space-y-5">
      {/* Chọn loại Prompt & nút khôi phục gốc */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white px-4 py-3 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center gap-2">
          {PROMPT_TABS.map((t) => (
            <button
              key={t.key}
              type="button"
              onClick={() => setSelectedKey(t.key)}
              className={`rounded-xl px-3.5 py-2 text-xs font-semibold transition ${
                selectedKey === t.key
                  ? 'bdu-gradient text-white shadow-sm'
                  : 'bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300'
              }`}
            >
              {t.title}
            </button>
          ))}
        </div>

        <button
          type="button"
          onClick={handleResetOriginal}
          className="inline-flex items-center gap-1.5 rounded-xl border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-800 hover:bg-amber-100 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300 transition"
        >
          <RotateCcw className="h-3.5 w-3.5" />
          Khôi phục chuẩn v1.0-stable
        </button>
      </div>

      {/* Khu vực soạn thảo & Lịch sử phiên bản */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        <div className="lg:col-span-2 rounded-2xl border border-slate-200 bg-white p-5 space-y-3 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-start justify-between gap-2">
            <div>
              <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
                <FileCode2 className="h-4 w-4 text-bdu-600" />
                {activeMeta.title}
              </h3>
              <p className="text-xs text-slate-500 mt-0.5">{activeMeta.desc}</p>
            </div>
            <span className="rounded-lg bg-slate-100 px-2 py-1 font-mono text-[11px] text-slate-600 dark:bg-slate-800 dark:text-slate-300">
              {content.length} ký tự
            </span>
          </div>

          <textarea
            rows={18}
            value={content}
            onChange={(e) => setContent(e.target.value)}
            disabled={loading}
            className="w-full rounded-xl border border-slate-300 bg-slate-50 p-3.5 font-mono text-xs leading-relaxed text-slate-800 focus:border-bdu-500 focus:bg-white focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200 custom-scrollbar"
          />

          <div className="flex flex-col sm:flex-row gap-2 pt-1">
            <input
              type="text"
              value={changeNote}
              onChange={(e) => setChangeNote(e.target.value)}
              placeholder="Ghi chú thay đổi (vd: Siết chặt quy tắc chỉ trả lời học phí khi khớp năm)..."
              className="flex-1 rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
            />
            <button
              type="button"
              disabled={saving || loading}
              onClick={handleSaveNewVersion}
              className="inline-flex items-center justify-center gap-1.5 rounded-xl bdu-gradient px-4 py-2 text-xs font-semibold text-white shadow-sm hover:opacity-95 disabled:opacity-60 transition shrink-0"
            >
              <Save className="h-3.5 w-3.5" />
              Lưu thành phiên bản mới
            </button>
          </div>
        </div>

        {/* Cột lịch sử phiên bản & Rollback */}
        <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-3 dark:border-slate-800 dark:bg-slate-900">
          <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
            <History className="h-4 w-4 text-bdu-600" />
            Lịch sử phiên bản ({versions.length})
          </h3>

          <div className="space-y-2.5 max-h-[520px] overflow-y-auto custom-scrollbar pr-1">
            {versions.map((ver) => (
              <div
                key={ver.id}
                className={`rounded-xl border p-3 text-xs transition ${
                  ver.is_active
                    ? 'border-bdu-400 bg-bdu-50/70 dark:border-bdu-700 dark:bg-bdu-950/40'
                    : 'border-slate-200 bg-slate-50/60 dark:border-slate-800 dark:bg-slate-800/40'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 font-bold text-slate-900 dark:text-white">
                    <span>v{ver.version_no}</span>
                    {ver.is_active && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-700 dark:bg-emerald-900/60 dark:text-emerald-300">
                        <CheckCircle2 className="h-3 w-3" />
                        Đang chạy
                      </span>
                    )}
                  </div>
                  {!ver.is_active && (
                    <button
                      type="button"
                      onClick={() => handleRollback(ver)}
                      className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-[11px] font-semibold text-slate-700 hover:border-bdu-400 hover:text-bdu-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 transition"
                    >
                      Rollback
                    </button>
                  )}
                </div>
                <p className="mt-1 text-slate-600 dark:text-slate-300">
                  {ver.change_note || 'Không có ghi chú'}
                </p>
                <div className="mt-1.5 text-[11px] text-slate-400">
                  Bởi {ver.author_name || 'Hệ thống'} · {ver.created_at?.slice(0, 16).replace('T', ' ')}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
