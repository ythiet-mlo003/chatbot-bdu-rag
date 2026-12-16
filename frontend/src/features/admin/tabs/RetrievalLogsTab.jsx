/**
 * Tệp: frontend/src/features/admin/tabs/RetrievalLogsTab.jsx
 * Phân hệ: Quản trị Admin — Tab Nhật ký & Chi tiết Hybrid Retrieval v1.0
 * Mục đích:
 *   Tra cứu chi tiết từng lượt hỏi của sinh viên, lọc theo trạng thái / cơ sở / chủ đề / từ khóa,
 *   mở xem câu trả lời kèm dấu vết `retrieval_trace` (query_plan, BM25/Vector/RRF/Rerank) và `context_trace`,
 *   đồng thời hỗ trợ xuất nhật ký ra định dạng JSONL phục vụ kiểm tra ngoại tuyến.
 */
import React, { useState, useEffect, useCallback } from 'react';
import {
  SearchCode,
  Search,
  Download,
  RefreshCw,
  ChevronDown,
  ChevronUp,
  Clock,
  GitBranch,
} from 'lucide-react';
import { adminApi } from '../../../services/adminApi';
import {
  STATUS_LABELS,
  CAMPUS_LABELS,
  TOPIC_LABELS,
  MAJOR_LABELS,
} from '../../../constants/campusAndLabels';
import { formatDuration, downloadTextFile } from '../../../utils/formatHelpers';

export default function RetrievalLogsTab({ token, showNotice, onSimulateLog }) {
  const [status, setStatus] = useState('all');
  const [campus, setCampus] = useState('all');
  const [topic, setTopic] = useState('all');
  const [searchQ, setSearchQ] = useState('');
  const [logs, setLogs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [expandedId, setExpandedId] = useState(null);

  const loadLogs = useCallback(async () => {
    setLoading(true);
    try {
      const res = await adminApi.getLogs(token, {
        status,
        campus,
        topic,
        q: searchQ,
        limit: 80,
      });
      setLogs(res.logs || []);
    } catch (err) {
      showNotice?.('error', err.message || 'Không tải được nhật ký truy xuất.');
    } finally {
      setLoading(false);
    }
  }, [token, status, campus, topic, searchQ, showNotice]);

  useEffect(() => {
    loadLogs();
  }, [loadLogs]);

  const handleExportJsonl = () => {
    const content = logs.map((item) => JSON.stringify(item)).join('\n');
    downloadTextFile('bdu_retrieval_logs.jsonl', content, 'application/x-ndjson;charset=utf-8');
    showNotice?.('success', `Đã xuất ${logs.length} dòng nhật ký JSONL.`);
  };

  return (
    <div className="space-y-4">
      {/* Thanh bộ lọc */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-slate-200 bg-white px-4 py-3 dark:border-slate-800 dark:bg-slate-900 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="h-3.5 w-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={searchQ}
              onChange={(e) => setSearchQ(e.target.value)}
              placeholder="Tìm câu hỏi hoặc câu trả lời..."
              className="w-56 rounded-xl border border-slate-200 bg-slate-50 pl-8 pr-3 py-1.5 dark:border-slate-700 dark:bg-slate-800"
            />
          </div>

          <select
            value={status}
            onChange={(e) => setStatus(e.target.value)}
            className="rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-800"
          >
            <option value="all">Mọi trạng thái</option>
            {Object.entries(STATUS_LABELS).map(([k, info]) => (
              <option key={k} value={k}>
                {info?.label || k}
              </option>
            ))}
          </select>

          <select
            value={campus}
            onChange={(e) => setCampus(e.target.value)}
            className="rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-800"
          >
            <option value="all">Mọi cơ sở</option>
            <option value="co_so_chinh">Cơ sở chính</option>
            <option value="ca_mau">Phân hiệu Cà Mau</option>
            <option value="ca_hai">Cả hai</option>
            <option value="unspecified">Tự động</option>
          </select>

          <select
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
            className="rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-800"
          >
            <option value="all">Mọi chủ đề</option>
            {Object.entries(TOPIC_LABELS).map(([k, lbl]) => (
              <option key={k} value={k}>
                {lbl}
              </option>
            ))}
          </select>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleExportJsonl}
            disabled={logs.length === 0}
            className="inline-flex items-center gap-1 rounded-xl border border-slate-200 px-3 py-1.5 font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200"
          >
            <Download className="h-3.5 w-3.5" />
            Xuất JSONL
          </button>
          <button
            type="button"
            onClick={loadLogs}
            className="inline-flex items-center gap-1 rounded-xl border border-slate-200 px-3 py-1.5 font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Làm mới
          </button>
        </div>
      </div>

      {/* Danh sách Logs */}
      {logs.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-200 bg-white p-10 text-center text-sm text-slate-400 dark:border-slate-800 dark:bg-slate-900">
          {loading ? 'Đang tải nhật ký...' : 'Không có bản ghi truy xuất nào khớp bộ lọc.'}
        </div>
      ) : (
        <div className="space-y-2.5">
          {logs.map((log, idx) => {
            const rowId = log.turn_id || log.id || idx;
            const isOpen = expandedId === rowId;
            const statusText = STATUS_LABELS[log.status]?.label || log.status;
            const createdAt = log.timestamp || log.created_at || '';
            const durationSec = log.duration ?? log.duration_sec;
            const retrievalMode = log.mode || log.retrieval_mode;
            const modelName = log.model || log.model_used;
            const queryText = log.query || log.rewritten_query;
            return (
              <div
                key={rowId}
                className="rounded-2xl border border-slate-200 bg-white overflow-hidden dark:border-slate-800 dark:bg-slate-900"
              >
                <button
                  type="button"
                  onClick={() => setExpandedId(isOpen ? null : rowId)}
                  className="w-full px-4 py-3 text-left flex items-center justify-between gap-3 hover:bg-slate-50/70 dark:hover:bg-slate-800/40 transition"
                >
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2 text-[11px]">
                      <span className="rounded-md bg-bdu-50 px-2 py-0.5 font-semibold text-bdu-700 dark:bg-bdu-950/60 dark:text-bdu-300">
                        {statusText}
                      </span>
                      {log.detected_topic && (
                        <span className="rounded-md bg-slate-100 px-2 py-0.5 font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                          {TOPIC_LABELS[log.detected_topic] || log.detected_topic}
                        </span>
                      )}
                      {log.detected_major && (
                        <span className="rounded-md bg-emerald-50 px-2 py-0.5 font-medium text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300">
                          {MAJOR_LABELS[log.detected_major] || log.detected_major}
                        </span>
                      )}
                      <span className="text-slate-400">
                        {CAMPUS_LABELS[log.campus_scope] || log.campus_scope || 'Tự động'} ·{' '}
                        {log.user_name || 'Khách'} · {createdAt.slice(0, 19).replace('T', ' ')}
                      </span>
                    </div>
                    <div className="text-xs font-semibold text-slate-900 dark:text-slate-100 line-clamp-1">
                      {log.question}
                    </div>
                  </div>

                  <div className="flex items-center gap-2 shrink-0 text-xs text-slate-500">
                    <span className="inline-flex items-center gap-1 rounded bg-slate-100 px-2 py-0.5 font-mono dark:bg-slate-800">
                      <Clock className="h-3 w-3" />
                      {formatDuration(durationSec)}
                    </span>
                    {isOpen ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
                  </div>
                </button>

                {isOpen && (
                  <div className="border-t border-slate-100 bg-slate-50/70 p-4 space-y-3 text-xs dark:border-slate-800 dark:bg-slate-950/40">
                    <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
                      <div className="rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
                        <div className="font-bold text-slate-500 uppercase text-[10px] mb-1">
                          Câu trả lời đã xuất
                        </div>
                        <div className="whitespace-pre-wrap text-slate-700 dark:text-slate-300 max-h-48 overflow-y-auto custom-scrollbar">
                          {log.answer}
                        </div>
                      </div>

                      <div className="rounded-xl border border-slate-200 bg-white p-3 space-y-1.5 dark:border-slate-800 dark:bg-slate-900">
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-1 font-bold text-slate-500 uppercase text-[10px]">
                            <SearchCode className="h-3.5 w-3.5 text-bdu-600" />
                            Siêu dữ liệu truy xuất
                          </div>
                          {onSimulateLog && (
                            <button
                              type="button"
                              onClick={() => onSimulateLog(log)}
                              className="inline-flex items-center gap-1 rounded-lg border border-bdu-200 bg-bdu-50 px-2.5 py-1 text-[11px] font-semibold text-bdu-700 hover:bg-bdu-100 dark:border-bdu-800 dark:bg-bdu-950/50 dark:text-bdu-300 transition"
                            >
                              <GitBranch className="h-3 w-3" />
                              Mô phỏng luồng
                            </button>
                          )}
                        </div>
                        <div>
                          <span className="text-slate-400">Method / Mode: </span>
                          <span className="font-mono">
                            {log.action || '—'} · {log.method || '—'} · {retrievalMode || '—'}
                          </span>
                        </div>
                        <div>
                          <span className="text-slate-400">Model: </span>
                          <span className="font-mono">{modelName || '—'}</span>
                        </div>
                        {queryText && (
                          <div>
                            <div className="text-slate-400">Query truy xuất:</div>
                            <div className="mt-0.5 rounded bg-slate-100 p-1.5 font-mono text-[11px] dark:bg-slate-800">
                              {queryText}
                            </div>
                          </div>
                        )}
                        {log.error_message && (
                          <div className="rounded bg-rose-50 p-2 text-rose-700 dark:bg-rose-950/50 dark:text-rose-300">
                            Lỗi: {log.error_message}
                          </div>
                        )}
                      </div>
                    </div>

                    {log.retrieval_trace && Object.keys(log.retrieval_trace).length > 0 && (
                      <div>
                        <div className="font-semibold text-slate-600 dark:text-slate-300 mb-1">
                          Retrieval Trace JSON (Hybrid Retrieval v1.0)
                        </div>
                        <pre className="max-h-56 overflow-auto rounded-xl bg-slate-900 p-3 font-mono text-[11px] text-emerald-300 custom-scrollbar">
                          {JSON.stringify(log.retrieval_trace, null, 2)}
                        </pre>
                      </div>
                    )}

                    {log.context_trace && Object.keys(log.context_trace).length > 0 && (
                      <div>
                        <div className="font-semibold text-slate-600 dark:text-slate-300 mb-1">
                          Context Trace JSON (Ngữ cảnh đa lượt)
                        </div>
                        <pre className="max-h-44 overflow-auto rounded-xl bg-slate-900 p-3 font-mono text-[11px] text-sky-300 custom-scrollbar">
                          {JSON.stringify(log.context_trace, null, 2)}
                        </pre>
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
