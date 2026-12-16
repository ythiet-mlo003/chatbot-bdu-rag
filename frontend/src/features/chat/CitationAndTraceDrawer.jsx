/**
 * Tệp: frontend/src/features/chat/CitationAndTraceDrawer.jsx
 * Phân hệ: Giao diện hội thoại sinh viên
 * Mục đích:
 *   Ngăn kéo bên phải hiển thị:
 *     1) Tab "Trích dẫn gốc" (mảnh chứng cứ gốc + nguồn liên kết dành cho mọi sinh viên)
 *     2) Tab "Chi tiết truy xuất" (dành riêng cho Admin: query_plan, topic/major,
 *        retrieval_trace, context_trace, latency và prompt_ids)
 *   Hỗ trợ kéo chỉnh độ rộng khi rê chuột vào viền trái và tự thu gọn khi kéo sát mép phải.
 */
import React, { useState, useEffect, useRef } from 'react';
import {
  X,
  Quote,
  SearchCode,
  ExternalLink,
  Clock,
  GripVertical,
  PanelRightClose,
  Cpu,
  Tag,
} from 'lucide-react';
import {
  CAMPUS_LABELS,
  STATUS_LABELS,
  TOPIC_LABELS,
  MAJOR_LABELS,
} from '../../constants/campusAndLabels';
import { formatDuration } from '../../utils/formatHelpers';

export default function CitationAndTraceDrawer({
  open,
  activeTab,
  onChangeTab,
  turn,
  isAdmin,
  onClose,
}) {
  const [width, setWidth] = useState(376);
  const [isDragging, setIsDragging] = useState(false);
  const draggingRef = useRef(false);

  // Bảo vệ quyền xem tab Chi tiết truy xuất: sinh viên thường tự động chuyển về tab Trích dẫn
  useEffect(() => {
    if (!isAdmin && activeTab === 'retrieval') {
      onChangeTab('evidence');
    }
  }, [isAdmin, activeTab, onChangeTab]);

  // Xử lý kéo thay đổi kích thước ngăn bên phải & tự động đóng nếu kéo sát mép phải
  useEffect(() => {
    const handleMouseMove = (e) => {
      if (!draggingRef.current) return;
      const newWidth = window.innerWidth - e.clientX;
      if (newWidth < 210) {
        draggingRef.current = false;
        setIsDragging(false);
        document.body.style.userSelect = '';
        onClose();
        return;
      }
      setWidth(Math.min(640, Math.max(270, newWidth)));
    };

    const handleMouseUp = () => {
      if (!draggingRef.current) return;
      draggingRef.current = false;
      setIsDragging(false);
      document.body.style.userSelect = '';
    };

    window.addEventListener('mousemove', handleMouseMove);
    window.addEventListener('mouseup', handleMouseUp);
    return () => {
      window.removeEventListener('mousemove', handleMouseMove);
      window.removeEventListener('mouseup', handleMouseUp);
    };
  }, [onClose]);

  const startResize = (e) => {
    e.preventDefault();
    draggingRef.current = true;
    setIsDragging(true);
    document.body.style.userSelect = 'none';
  };

  if (!open || !turn) return null;

  const evidenceList = Array.isArray(turn.evidence) ? turn.evidence : [];
  const sources = Array.isArray(turn.sources) ? turn.sources : [];
  const details = turn.retrieval_details || {};
  const retrievalTrace = details.retrieval_trace || {};
  const contextTrace = details.context_trace || {};
  const durationSeconds = turn.metrics?.duration_seconds ?? turn.metrics?.timing_seconds;
  const effectiveTab = isAdmin && activeTab === 'retrieval' ? 'retrieval' : 'evidence';

  return (
    <>
      {/* Nền mờ trên màn hình di động */}
      <div
        onClick={onClose}
        className="fixed inset-0 z-30 bg-slate-950/40 backdrop-blur-[1px] lg:hidden"
      />

      <aside
        style={{ width }}
        className={`fixed inset-y-0 right-0 z-40 flex max-w-[92vw] shrink-0 flex-col border-l border-slate-200 bg-white shadow-2xl lg:relative lg:z-20 lg:shadow-none dark:border-slate-800 dark:bg-slate-900 ${
          isDragging ? 'transition-none' : 'transition-[width] duration-200'
        }`}
      >
        {/* Tay nắm kéo rộng/hẹp ẩn mặc định, chỉ hiện khi rê chuột sát mép trái trên Desktop */}
        <div
          onMouseDown={startResize}
          title="Kéo để chỉnh chiều rộng — Kéo sát sang phải để thu gọn"
          className="group hidden lg:flex absolute -left-2.5 inset-y-0 w-5 cursor-col-resize items-center justify-center z-30"
        >
          <div className="h-full w-1 bg-transparent group-hover:bg-bdu-500/40 transition-colors" />
          <div className="absolute flex h-12 w-5 items-center justify-center rounded-l-lg border border-r-0 border-slate-200 bg-white/95 text-slate-400 shadow-md opacity-0 translate-x-1 group-hover:opacity-100 group-hover:translate-x-0 group-hover:text-bdu-600 transition-all dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300">
            <GripVertical className="h-3.5 w-3.5" />
          </div>
        </div>

        {/* Tiêu đề & chuyển Tab */}
        <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3 dark:border-slate-800">
          <div className="flex items-center gap-1 rounded-xl bg-slate-100 p-1 dark:bg-slate-800">
            <button
              type="button"
              onClick={() => onChangeTab('evidence')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold transition ${
                effectiveTab === 'evidence'
                  ? 'bg-white text-bdu-700 shadow-sm dark:bg-slate-900 dark:text-bdu-300'
                  : 'text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white'
              }`}
            >
              <Quote className="h-3.5 w-3.5" />
              Trích dẫn gốc
            </button>
            {isAdmin && (
              <button
                type="button"
                onClick={() => onChangeTab('retrieval')}
                className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold transition ${
                  effectiveTab === 'retrieval'
                    ? 'bg-white text-amber-700 shadow-sm dark:bg-slate-900 dark:text-amber-300'
                    : 'text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white'
                }`}
              >
                <SearchCode className="h-3.5 w-3.5" />
                Chi tiết truy xuất
              </button>
            )}
          </div>

          <button
            type="button"
            onClick={onClose}
            aria-label="Đóng ngăn trích dẫn"
            title="Thu gọn"
            className="flex h-8 w-8 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 hover:text-slate-800 dark:hover:bg-slate-800 dark:text-slate-400 transition"
          >
            <PanelRightClose className="hidden lg:block h-4 w-4" />
            <X className="lg:hidden h-4 w-4" />
          </button>
        </div>

        {/* Nội dung cuộn */}
        <div className="flex-1 overflow-y-auto custom-scrollbar p-4 space-y-4">
          {/* Câu hỏi được đối chiếu */}
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/50">
            <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              Câu hỏi đã truy vấn
            </div>
            <p className="mt-1 text-xs font-medium text-slate-800 dark:text-slate-200 line-clamp-3">
              {turn.question}
            </p>
          </div>

          {effectiveTab === 'evidence' ? (
            <>
              {/* Danh sách đoạn trích dẫn nguyên văn */}
              <div>
                <h4 className="text-xs font-bold uppercase tracking-wide text-slate-500 dark:text-slate-400 mb-2">
                  Đoạn trích nguyên văn ({evidenceList.length})
                </h4>
                {evidenceList.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-slate-200 p-4 text-center text-xs text-slate-500 dark:border-slate-700 dark:text-slate-400">
                    Lượt hỏi đáp này không kèm đoạn trích văn bản chi tiết.
                  </div>
                ) : (
                  <div className="space-y-2.5">
                    {evidenceList.map((ev, i) => (
                      <div
                        key={`${ev.chunk_id || 'ev'}-${i}`}
                        className="rounded-xl border border-slate-200 bg-white p-3 shadow-sm dark:border-slate-700 dark:bg-slate-800/70"
                      >
                        <div className="flex items-center justify-between gap-2 text-[11px] text-bdu-700 dark:text-bdu-300 font-semibold">
                          <span className="truncate">{ev.source || 'Tài liệu BDU'}</span>
                          {ev.chunk_id && (
                            <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-500 dark:bg-slate-900 dark:text-slate-400">
                              #{ev.chunk_id}
                            </span>
                          )}
                        </div>
                        <blockquote className="mt-2 border-l-2 border-bdu-400 pl-2.5 text-xs leading-relaxed text-slate-700 dark:text-slate-300 whitespace-pre-wrap">
                          {ev.quote || '(Không có nội dung trích)'}
                        </blockquote>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Liên kết văn bản chính thức */}
              {sources.length > 0 && (
                <div>
                  <h4 className="text-xs font-bold uppercase tracking-wide text-slate-500 dark:text-slate-400 mb-2">
                    Nguồn công bố chính thức ({sources.length})
                  </h4>
                  <div className="space-y-1.5">
                    {sources.map((src, idx) => (
                      <a
                        key={`${src.url}-${idx}`}
                        href={src.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="flex items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-xs text-slate-700 hover:border-bdu-300 hover:bg-bdu-50/40 hover:text-bdu-700 dark:border-slate-700 dark:bg-slate-800/50 dark:text-slate-300 transition"
                      >
                        <span className="truncate font-medium">{src.title || src.url}</span>
                        <ExternalLink className="h-3.5 w-3.5 shrink-0 opacity-70" />
                      </a>
                    ))}
                  </div>
                </div>
              )}
            </>
          ) : (
            /* Tab Chi tiết truy xuất chỉ dành cho Admin */
            <div className="space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-2">
                <div className="rounded-xl border border-slate-200 p-2.5 dark:border-slate-800">
                  <div className="text-[10px] text-slate-400 uppercase">Trạng thái</div>
                  <div className="mt-0.5 font-semibold text-slate-800 dark:text-slate-100">
                    {STATUS_LABELS[turn.status]?.label || turn.status}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 p-2.5 dark:border-slate-800">
                  <div className="text-[10px] text-slate-400 uppercase flex items-center gap-1">
                    <Clock className="h-3 w-3" /> Độ trễ
                  </div>
                  <div className="mt-0.5 font-mono font-semibold text-slate-800 dark:text-slate-100">
                    {formatDuration(durationSeconds)}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 p-2.5 dark:border-slate-800">
                  <div className="text-[10px] text-slate-400 uppercase flex items-center gap-1">
                    <Tag className="h-3 w-3" /> Chủ đề nhận diện
                  </div>
                  <div className="mt-0.5 font-semibold text-slate-800 dark:text-slate-100">
                    {TOPIC_LABELS[turn.detected_topic || retrievalTrace?.query_plan?.topic] ||
                      turn.detected_topic ||
                      retrievalTrace?.query_plan?.topic ||
                      '—'}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 p-2.5 dark:border-slate-800">
                  <div className="text-[10px] text-slate-400 uppercase flex items-center gap-1">
                    <Cpu className="h-3 w-3" /> Ngành / Cơ sở
                  </div>
                  <div className="mt-0.5 font-semibold text-slate-800 dark:text-slate-100 truncate">
                    {MAJOR_LABELS[turn.detected_major || retrievalTrace?.query_plan?.major] ||
                      turn.detected_major ||
                      CAMPUS_LABELS[turn.campus_scope] ||
                      turn.campus_scope}
                  </div>
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 p-3 space-y-1.5 dark:border-slate-800">
                <div>
                  <span className="text-slate-400">Action / Method: </span>
                  <span className="font-mono font-semibold text-slate-800 dark:text-slate-200">
                    {details.action || turn.action} · {details.method || turn.method}
                  </span>
                </div>
                {details.mode && (
                  <div>
                    <span className="text-slate-400">Chế độ chạy: </span>
                    <span className="font-mono text-slate-700 dark:text-slate-300">
                      {details.mode} ({details.model || 'default'})
                    </span>
                  </div>
                )}
                {details.query && (
                  <div>
                    <div className="text-slate-400">Query truy xuất:</div>
                    <div className="mt-0.5 rounded-lg bg-slate-100 p-2 font-mono text-[11px] text-slate-800 dark:bg-slate-800 dark:text-slate-200">
                      {details.query}
                    </div>
                  </div>
                )}
                {Array.isArray(details.prompt_ids) && details.prompt_ids.length > 0 && (
                  <div>
                    <span className="text-slate-400">Prompt IDs: </span>
                    <span className="font-mono text-slate-700 dark:text-slate-300">
                      {details.prompt_ids.join(', ')}
                    </span>
                  </div>
                )}
              </div>

              {/* Dấu vết Retrieval Trace JSON */}
              {Object.keys(retrievalTrace).length > 0 && (
                <div>
                  <div className="font-semibold text-slate-600 dark:text-slate-300 mb-1">
                    Retrieval Trace (Hybrid + Rerank)
                  </div>
                  <pre className="max-h-60 overflow-auto rounded-xl bg-slate-900 p-3 font-mono text-[11px] text-emerald-300 custom-scrollbar">
                    {JSON.stringify(retrievalTrace, null, 2)}
                  </pre>
                </div>
              )}

              {/* Dấu vết Context Trace JSON */}
              {Object.keys(contextTrace).length > 0 && (
                <div>
                  <div className="font-semibold text-slate-600 dark:text-slate-300 mb-1">
                    Context Trace (Ngữ cảnh hội thoại)
                  </div>
                  <pre className="max-h-48 overflow-auto rounded-xl bg-slate-900 p-3 font-mono text-[11px] text-sky-300 custom-scrollbar">
                    {JSON.stringify(contextTrace, null, 2)}
                  </pre>
                </div>
              )}
            </div>
          )}
        </div>
      </aside>
    </>
  );
}
