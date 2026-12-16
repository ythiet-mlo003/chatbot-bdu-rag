/**
 * Tệp: frontend/src/features/admin/tabs/AnalyticsOverviewTab.jsx
 * Phân hệ: Quản trị Admin — Tab Dashboard Tổng quan & Thống kê
 * Mục đích:
 *   Hiển thị các chỉ số KPI vận hành (Tổng lượt hỏi, Tỷ lệ trả lời thành công, Độ trễ trung bình,
 *   Like/Dislike, Phản hồi chờ xử lý), xu hướng theo ngày, phân bổ 12 Chủ đề & 10 Ngành học,
 *   Top câu hỏi nhiều nhất, Top tài liệu trích dẫn nhiều nhất và Câu hỏi thiếu dữ liệu (kèm xuất CSV).
 */
import React, { useState, useEffect, useCallback } from 'react';
import {
  BarChart3,
  Clock,
  ThumbsUp,
  ThumbsDown,
  MessageSquare,
  Users,
  AlertTriangle,
  Download,
  RefreshCw,
  TrendingUp,
  FileText,
} from 'lucide-react';
import { adminApi } from '../../../services/adminApi';
import {
  CAMPUS_LABELS,
  STATUS_LABELS,
  TOPIC_LABELS,
  MAJOR_LABELS,
  DISLIKE_REASON_MAP,
} from '../../../constants/campusAndLabels';
import { formatDuration, downloadTextFile } from '../../../utils/formatHelpers';

const PERIOD_OPTIONS = [
  { value: 7, label: '7 ngày' },
  { value: 30, label: '30 ngày' },
  { value: 90, label: '90 ngày' },
  { value: 0, label: 'Toàn thời gian' },
];

export default function AnalyticsOverviewTab({ token, showNotice, onNavigateTab }) {
  const [days, setDays] = useState(30);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);

  const loadDashboard = useCallback(async () => {
    setLoading(true);
    try {
      const res = await adminApi.getDashboard(token, days);
      setData(res);
    } catch (err) {
      showNotice?.('error', err.message || 'Không tải được số liệu Dashboard.');
    } finally {
      setLoading(false);
    }
  }, [token, days, showNotice]);

  useEffect(() => {
    loadDashboard();
  }, [loadDashboard]);

  // Xuất CSV danh sách Top câu hỏi & Câu hỏi thiếu dữ liệu để Ban Quản trị rà soát ngoại tuyến
  const handleExportCsv = () => {
    if (!data) return;
    const rows = [
      ['Loai', 'Cau_hoi', 'So_luot', 'Trang_thai', 'Do_tre_TB_s'],
      ...(data.top_questions || []).map((q) => [
        'top_question',
        `"${String(q.question || '').replace(/"/g, '""')}"`,
        q.count || 0,
        q.last_status || '',
        q.avg_duration ?? '',
      ]),
      ...(data.unanswered || []).map((u) => [
        'unanswered',
        `"${String(u.question || '').replace(/"/g, '""')}"`,
        1,
        u.status || '',
        u.duration_sec ?? '',
      ]),
    ];
    const csv = '\uFEFF' + rows.map((r) => r.join(',')).join('\n');
    downloadTextFile(`bdu_dashboard_analytics_${days}d.csv`, csv, 'text/csv;charset=utf-8');
    showNotice?.('success', 'Đã xuất tệp CSV báo cáo thống kê.');
  };

  if (loading && !data) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500 dark:border-slate-800 dark:bg-slate-900">
        Đang tổng hợp số liệu thống kê...
      </div>
    );
  }

  const kpis = data?.kpis || {};
  const totalTurns = Number(kpis.total_turns || 0);
  const successRate =
    totalTurns > 0 ? Math.round(((Number(kpis.answered_count || 0)) / totalTurns) * 100) : 0;

  // Tìm giá trị lớn nhất để chuẩn hóa thanh phần trăm trực quan
  const maxTrend = Math.max(1, ...(data?.daily_trend || []).map((d) => Number(d.total || 0)));
  const maxTopic = Math.max(1, ...(data?.topic_breakdown || []).map((t) => Number(t.count || 0)));
  const maxMajor = Math.max(1, ...(data?.major_breakdown || []).map((m) => Number(m.count || 0)));

  return (
    <div className="space-y-6">
      {/* Thanh công cụ lọc thời gian & Xuất báo cáo */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white px-4 py-3 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-xs font-semibold text-slate-500 dark:text-slate-400 mr-1">
            Khoảng thời gian:
          </span>
          {PERIOD_OPTIONS.map((opt) => (
            <button
              key={opt.value}
              type="button"
              onClick={() => setDays(opt.value)}
              className={`rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                days === opt.value
                  ? 'bdu-gradient text-white shadow-sm'
                  : 'bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300'
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleExportCsv}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800 transition"
          >
            <Download className="h-3.5 w-3.5" />
            Xuất CSV
          </button>
          <button
            type="button"
            onClick={loadDashboard}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800 transition"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Làm mới
          </button>
        </div>
      </div>

      {/* Hàng thẻ KPI chính */}
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">
        <KpiCard
          icon={<MessageSquare className="h-4 w-4 text-bdu-600" />}
          label="Tổng lượt hỏi"
          value={totalTurns}
          sub={`${kpis.total_conversations || 0} cuộc trò chuyện`}
        />
        <KpiCard
          icon={<BarChart3 className="h-4 w-4 text-emerald-600" />}
          label="Trả lời đạt"
          value={`${successRate}%`}
          sub={`${kpis.answered_count || 0} lượt · ${kpis.partial_count || 0} một phần`}
        />
        <KpiCard
          icon={<Clock className="h-4 w-4 text-sky-600" />}
          label="Độ trễ TB"
          value={formatDuration(kpis.avg_duration)}
          sub={`${kpis.refuse_count || 0} từ chối · ${kpis.clarify_count || 0} hỏi lại`}
        />
        <KpiCard
          icon={<ThumbsUp className="h-4 w-4 text-emerald-600" />}
          label="Hài lòng (Like)"
          value={kpis.likes || 0}
          sub="Đánh giá tích cực"
        />
        <KpiCard
          icon={<ThumbsDown className="h-4 w-4 text-rose-600" />}
          label="Chưa ổn (Dislike)"
          value={kpis.dislikes || 0}
          sub={`${kpis.open_dislikes || 0} lượt chờ xử lý`}
          highlight={Number(kpis.open_dislikes || 0) > 0}
          onClick={() => onNavigateTab?.('feedback')}
        />
        <KpiCard
          icon={<Users className="h-4 w-4 text-violet-600" />}
          label="Tài khoản"
          value={kpis.total_users || 0}
          sub={`${kpis.error_count || 0} lỗi hệ thống`}
        />
      </div>

      {/* Xu hướng lượt hỏi theo ngày & Phân bổ trạng thái/cơ sở */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between mb-4">
            <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
              <TrendingUp className="h-4 w-4 text-bdu-600" />
              Xu hướng lượt hỏi theo ngày
            </h3>
            <span className="text-[11px] text-slate-400">
              Xanh: Trả lời đạt · Đỏ: Chưa đạt / Từ chối
            </span>
          </div>
          {(data?.daily_trend || []).length === 0 ? (
            <EmptyBox text="Chưa có dữ liệu hội thoại trong khoảng thời gian này." />
          ) : (
            <div className="flex items-end gap-1.5 h-44 pt-4 overflow-x-auto custom-scrollbar">
              {data.daily_trend.map((d) => {
                const hPct = Math.max(8, Math.round((Number(d.total || 0) / maxTrend) * 100));
                const gapPct =
                  Number(d.total || 0) > 0
                    ? Math.round((Number(d.gap || 0) / Number(d.total || 1)) * 100)
                    : 0;
                return (
                  <div
                    key={d.day}
                    title={`${d.day}: ${d.total} lượt (${d.answered || 0} đạt, ${d.gap || 0} thiếu dữ liệu)`}
                    className="flex flex-col items-center gap-1 min-w-[26px] flex-1 h-full justify-end group"
                  >
                    <span className="text-[10px] font-semibold text-slate-500 opacity-0 group-hover:opacity-100 transition">
                      {d.total}
                    </span>
                    <div
                      style={{ height: `${hPct}%` }}
                      className="w-full max-w-[26px] rounded-t-lg overflow-hidden bg-bdu-500/85 flex flex-col justify-start"
                    >
                      {gapPct > 0 && (
                        <div style={{ height: `${gapPct}%` }} className="w-full bg-rose-400" />
                      )}
                    </div>
                    <span className="text-[10px] text-slate-400 truncate w-full text-center">
                      {String(d.day || '').slice(5)}
                    </span>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4 dark:border-slate-800 dark:bg-slate-900">
          <div>
            <h3 className="text-sm font-bold text-slate-900 dark:text-white mb-2.5">
              Phân bổ trạng thái trả lời
            </h3>
            <div className="space-y-2">
              {(data?.status_breakdown || []).map((item) => {
                const pct = totalTurns > 0 ? Math.round((item.count / totalTurns) * 100) : 0;
                return (
                  <div key={item.status} className="text-xs">
                    <div className="flex justify-between mb-1">
                      <span className="font-medium text-slate-700 dark:text-slate-300">
                        {STATUS_LABELS[item.status]?.label || item.status}
                      </span>
                      <span className="font-mono text-slate-500">
                        {item.count} ({pct}%)
                      </span>
                    </div>
                    <div className="h-1.5 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                      <div className="h-full bdu-gradient" style={{ width: `${pct}%` }} />
                    </div>
                  </div>
                );
              })}
              {(data?.status_breakdown || []).length === 0 && (
                <EmptyBox text="Chưa có lượt hỏi nào." />
              )}
            </div>
          </div>

          <div className="border-t border-slate-100 pt-3 dark:border-slate-800">
            <h4 className="text-xs font-bold uppercase tracking-wide text-slate-500 mb-2">
              Phạm vi cơ sở
            </h4>
            <div className="flex flex-wrap gap-1.5">
              {(data?.campus_breakdown || []).map((c) => (
                <span
                  key={c.scope}
                  className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs dark:border-slate-700 dark:bg-slate-800"
                >
                  {CAMPUS_LABELS[c.scope] || c.scope}: <strong>{c.count}</strong>
                </span>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Phân bổ 12 Chủ đề & 10 Ngành học của Hybrid Retrieval v1.0 */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <h3 className="text-sm font-bold text-slate-900 dark:text-white mb-3">
            Chủ đề câu hỏi (Phát hiện từ Planner)
          </h3>
          {(data?.topic_breakdown || []).length === 0 ? (
            <EmptyBox text="Chưa có dữ liệu chủ đề." />
          ) : (
            <div className="space-y-2">
              {data.topic_breakdown.map((t) => (
                <div key={t.topic} className="flex items-center gap-3 text-xs">
                  <span className="w-36 truncate font-medium text-slate-700 dark:text-slate-300">
                    {TOPIC_LABELS[t.topic] || t.topic}
                  </span>
                  <div className="flex-1 h-2 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                    <div
                      className="h-full bg-bdu-500 rounded-full"
                      style={{ width: `${Math.round((t.count / maxTopic) * 100)}%` }}
                    />
                  </div>
                  <span className="w-8 text-right font-mono font-semibold text-slate-600 dark:text-slate-300">
                    {t.count}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <h3 className="text-sm font-bold text-slate-900 dark:text-white mb-3">
            Ngành đào tạo được hỏi nhiều nhất
          </h3>
          {(data?.major_breakdown || []).length === 0 ? (
            <EmptyBox text="Chưa ghi nhận câu hỏi gắn mã ngành cụ thể." />
          ) : (
            <div className="space-y-2">
              {data.major_breakdown.map((m) => (
                <div key={m.major} className="flex items-center gap-3 text-xs">
                  <span className="w-40 truncate font-medium text-slate-700 dark:text-slate-300">
                    {MAJOR_LABELS[m.major] || m.major}
                  </span>
                  <div className="flex-1 h-2 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                    <div
                      className="h-full bg-emerald-500 rounded-full"
                      style={{ width: `${Math.round((m.count / maxMajor) * 100)}%` }}
                    />
                  </div>
                  <span className="w-8 text-right font-mono font-semibold text-slate-600 dark:text-slate-300">
                    {m.count}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Top câu hỏi & Top tài liệu trích dẫn */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <h3 className="text-sm font-bold text-slate-900 dark:text-white mb-3">
            Câu hỏi được hỏi nhiều nhất
          </h3>
          {(data?.top_questions || []).length === 0 ? (
            <EmptyBox text="Chưa có lịch sử câu hỏi." />
          ) : (
            <div className="divide-y divide-slate-100 dark:divide-slate-800">
              {data.top_questions.map((q, idx) => (
                <div key={idx} className="py-2.5 flex items-start justify-between gap-3 text-xs">
                  <div className="min-w-0">
                    <div className="font-medium text-slate-800 dark:text-slate-200 line-clamp-2">
                      {q.question}
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-400">
                      Trạng thái cuối: {STATUS_LABELS[q.last_status]?.label || q.last_status} · TB{' '}
                      {formatDuration(q.avg_duration)}
                    </div>
                  </div>
                  <span className="shrink-0 rounded-lg bg-bdu-50 px-2 py-0.5 font-mono font-bold text-bdu-700 dark:bg-bdu-950/60 dark:text-bdu-300">
                    {q.count}×
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white mb-3">
            <FileText className="h-4 w-4 text-bdu-600" />
            Top văn bản được trích dẫn nhiều nhất
          </h3>
          {(data?.top_sources || []).length === 0 ? (
            <EmptyBox text="Chưa ghi nhận nguồn trích dẫn." />
          ) : (
            <div className="divide-y divide-slate-100 dark:divide-slate-800">
              {data.top_sources.map((s, idx) => (
                <div key={idx} className="py-2.5 flex items-center justify-between gap-3 text-xs">
                  <div className="min-w-0">
                    <div className="truncate font-medium text-slate-800 dark:text-slate-200">
                      {s.title}
                    </div>
                    <div className="truncate text-[11px] text-slate-400">{s.url}</div>
                  </div>
                  <span className="shrink-0 rounded-lg bg-slate-100 px-2 py-0.5 font-mono font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                    {s.cite_count} lượt
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Câu hỏi thiếu dữ liệu & Lý do Dislike */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between mb-3">
            <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
              <AlertTriangle className="h-4 w-4 text-amber-500" />
              Câu hỏi cần bổ sung dữ liệu (Từ chối / Chưa đầy đủ)
            </h3>
            <button
              type="button"
              onClick={() => onNavigateTab?.('knowledge')}
              className="text-xs font-semibold text-bdu-600 hover:underline dark:text-bdu-400"
            >
              Tải tài liệu bổ sung →
            </button>
          </div>
          {(data?.unanswered || []).length === 0 ? (
            <EmptyBox text="Tuyệt vời! Chưa có câu hỏi nào bị thiếu dữ liệu." />
          ) : (
            <div className="space-y-2 max-h-64 overflow-y-auto custom-scrollbar pr-1">
              {data.unanswered.map((u, idx) => (
                <div
                  key={u.turn_id || u.id || idx}
                  className="rounded-xl border border-amber-200/70 bg-amber-50/50 px-3 py-2 text-xs dark:border-amber-900/60 dark:bg-amber-950/30"
                >
                  <div className="font-medium text-slate-800 dark:text-slate-200">
                    {u.question}
                  </div>
                  <div className="mt-1 flex flex-wrap gap-2 text-[11px] text-slate-500">
                    <span>Trạng thái: {STATUS_LABELS[u.status]?.label || u.status}</span>
                    {u.detected_topic && (
                      <span>· Chủ đề: {TOPIC_LABELS[u.detected_topic] || u.detected_topic}</span>
                    )}
                    <span>· {u.created_at?.slice(0, 16).replace('T', ' ')}</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <h3 className="text-sm font-bold text-slate-900 dark:text-white mb-3">
            Thống kê lý do Dislike
          </h3>
          {(data?.dislike_reasons || []).length === 0 ? (
            <EmptyBox text="Chưa có phản hồi không hài lòng." />
          ) : (
            <div className="space-y-2">
              {data.dislike_reasons.map((r) => (
                <div
                  key={r.reason_code || 'none'}
                  className="flex items-center justify-between rounded-xl border border-slate-200 px-3 py-2 text-xs dark:border-slate-800"
                >
                  <span className="text-slate-700 dark:text-slate-300">
                    {DISLIKE_REASON_MAP[r.reason_code] || r.reason_code || 'Khác'}
                  </span>
                  <span className="font-mono font-bold text-rose-600 dark:text-rose-400">
                    {r.count}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function KpiCard({ icon, label, value, sub, highlight, onClick }) {
  return (
    <div
      onClick={onClick}
      className={`rounded-2xl border bg-white p-4 dark:bg-slate-900 transition ${
        highlight
          ? 'border-rose-300 ring-1 ring-rose-200 dark:border-rose-800 dark:ring-rose-900/40'
          : 'border-slate-200 dark:border-slate-800'
      } ${onClick ? 'cursor-pointer hover:border-bdu-300' : ''}`}
    >
      <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
        <span>{label}</span>
        {icon}
      </div>
      <div className="mt-2 text-2xl font-extrabold text-slate-900 dark:text-white">{value}</div>
      {sub && <div className="mt-0.5 text-[11px] text-slate-400 truncate">{sub}</div>}
    </div>
  );
}

function EmptyBox({ text }) {
  return (
    <div className="rounded-xl border border-dashed border-slate-200 py-6 text-center text-xs text-slate-400 dark:border-slate-800">
      {text}
    </div>
  );
}
