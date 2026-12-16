/**
 * Tệp: frontend/src/features/admin/tabs/FeedbackReviewTab.jsx
 * Phân hệ: Quản trị Admin — Tab Quy trình xử lý phản hồi Like/Dislike
 * Mục đích:
 *   Cho phép Quản trị viên lọc toàn bộ đánh giá của sinh viên theo loại (Like/Dislike)
 *   và trạng thái xử lý (`open` -> `reviewed` -> `resolved`), xem chi tiết câu hỏi + câu trả lời +
 *   lý do góp ý, đánh dấu đã xử lý (có hộp thoại xác nhận) và chuyển nhanh sang Kho tri thức để bổ sung tài liệu.
 */
import React, { useState, useEffect, useCallback } from 'react';
import {
  ThumbsUp,
  ThumbsDown,
  CheckCircle2,
  Eye,
  Upload,
  RefreshCw,
} from 'lucide-react';
import { adminApi } from '../../../services/adminApi';
import { DISLIKE_REASON_MAP, CAMPUS_LABELS } from '../../../constants/campusAndLabels';

const REVIEW_STATUS_BADGE = {
  open: { label: 'Chờ xử lý', cls: 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/50 dark:text-rose-300 dark:border-rose-800' },
  reviewed: { label: 'Đang kiểm tra', cls: 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/50 dark:text-amber-300 dark:border-amber-800' },
  resolved: { label: 'Đã khắc phục', cls: 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-800' },
};

export default function FeedbackReviewTab({ token, askConfirm, showNotice, onNavigateTab }) {
  const [ratingFilter, setRatingFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');
  const [feedbacks, setFeedbacks] = useState([]);
  const [loading, setLoading] = useState(true);

  const loadFeedbacks = useCallback(async () => {
    setLoading(true);
    try {
      const data = await adminApi.getFeedbacks(token, {
        rating: ratingFilter,
        review_status: statusFilter,
        limit: 100,
      });
      setFeedbacks(data.feedbacks || []);
    } catch (err) {
      showNotice?.('error', err.message || 'Không tải được danh sách phản hồi.');
    } finally {
      setLoading(false);
    }
  }, [token, ratingFilter, statusFilter, showNotice]);

  useEffect(() => {
    loadFeedbacks();
  }, [loadFeedbacks]);

  const handleChangeReviewStatus = (fb, newStatus) => {
    const label = REVIEW_STATUS_BADGE[newStatus]?.label || newStatus;
    askConfirm({
      title: 'Cập nhật trạng thái phản hồi',
      message: `Chuyển phản hồi #${fb.id} sang trạng thái "${label}"?`,
      confirmLabel: 'Xác nhận',
      tone: 'primary',
      onConfirm: async () => {
        try {
          await adminApi.reviewFeedback(token, fb.id, newStatus);
          setFeedbacks((prev) =>
            prev.map((item) => (item.id === fb.id ? { ...item, review_status: newStatus } : item))
          );
          showNotice('success', `Đã chuyển phản hồi #${fb.id} sang "${label}".`);
        } catch (err) {
          showNotice('error', err.message || 'Không thể cập nhật trạng thái.');
        }
      },
    });
  };

  return (
    <div className="space-y-4">
      {/* Thanh lọc nhanh */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white px-4 py-3 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={ratingFilter}
            onChange={(e) => setRatingFilter(e.target.value)}
            className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium dark:border-slate-700 dark:bg-slate-800"
          >
            <option value="all">Tất cả đánh giá</option>
            <option value="down">Chỉ Dislike (Cần chú ý)</option>
            <option value="up">Chỉ Like (Hài lòng)</option>
          </select>

          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium dark:border-slate-700 dark:bg-slate-800"
          >
            <option value="all">Mọi trạng thái xử lý</option>
            <option value="open">Chờ xử lý</option>
            <option value="reviewed">Đang kiểm tra</option>
            <option value="resolved">Đã khắc phục</option>
          </select>
        </div>

        <button
          type="button"
          onClick={loadFeedbacks}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 transition"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
          Làm mới ({feedbacks.length})
        </button>
      </div>

      {/* Danh sách phản hồi */}
      {loading && feedbacks.length === 0 ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500 dark:border-slate-800 dark:bg-slate-900">
          Đang tải danh sách phản hồi...
        </div>
      ) : feedbacks.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-200 bg-white p-10 text-center text-sm text-slate-400 dark:border-slate-800 dark:bg-slate-900">
          Không có phản hồi nào khớp bộ lọc hiện tại.
        </div>
      ) : (
        <div className="space-y-3">
          {feedbacks.map((fb) => {
            const badge = REVIEW_STATUS_BADGE[fb.review_status] || REVIEW_STATUS_BADGE.open;
            const isDown = fb.rating === 'down';
            return (
              <div
                key={fb.id}
                className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900 space-y-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span
                      className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 font-semibold ${
                        isDown
                          ? 'bg-rose-50 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300'
                          : 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                      }`}
                    >
                      {isDown ? <ThumbsDown className="h-3.5 w-3.5" /> : <ThumbsUp className="h-3.5 w-3.5" />}
                      {isDown ? 'Không hài lòng' : 'Hữu ích'}
                    </span>

                    <span className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${badge.cls}`}>
                      {badge.label}
                    </span>

                    {fb.reason_code && (
                      <span className="rounded-lg bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                        Lý do: {DISLIKE_REASON_MAP[fb.reason_code] || fb.reason_code}
                      </span>
                    )}

                    <span className="text-slate-400">
                      {fb.user_name || 'Khách'} · {CAMPUS_LABELS[fb.campus_scope] || fb.campus_scope} ·{' '}
                      {fb.created_at?.slice(0, 16).replace('T', ' ')}
                    </span>
                  </div>

                  {/* Nhóm nút quy trình xử lý */}
                  <div className="flex flex-wrap items-center gap-1.5">
                    {fb.review_status !== 'reviewed' && (
                      <button
                        type="button"
                        onClick={() => handleChangeReviewStatus(fb, 'reviewed')}
                        className="inline-flex items-center gap-1 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-800 hover:bg-amber-100 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300 transition"
                      >
                        <Eye className="h-3.5 w-3.5" />
                        Đang kiểm tra
                      </button>
                    )}
                    {fb.review_status !== 'resolved' && (
                      <button
                        type="button"
                        onClick={() => handleChangeReviewStatus(fb, 'resolved')}
                        className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700 hover:bg-emerald-100 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300 transition"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        Đã khắc phục
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => onNavigateTab?.('knowledge')}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-medium text-bdu-700 hover:bg-bdu-50 dark:border-slate-700 dark:text-bdu-300 dark:hover:bg-slate-800 transition"
                    >
                      <Upload className="h-3.5 w-3.5" />
                      Bổ sung tài liệu
                    </button>
                  </div>
                </div>

                {/* Câu hỏi & Câu trả lời liên quan */}
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 text-xs">
                  <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/60">
                    <div className="text-[11px] font-bold uppercase text-slate-400 mb-1">
                      Câu hỏi sinh viên
                    </div>
                    <p className="text-slate-800 dark:text-slate-200">{fb.question}</p>
                    {fb.comment && (
                      <div className="mt-2 rounded-lg border border-rose-200 bg-rose-50/70 p-2 text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200">
                        <strong>Ghi chú góp ý:</strong> {fb.comment}
                      </div>
                    )}
                  </div>
                  <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/60">
                    <div className="text-[11px] font-bold uppercase text-slate-400 mb-1">
                      Câu trả lời của Chatbot
                    </div>
                    <p className="text-slate-700 dark:text-slate-300 line-clamp-4 whitespace-pre-wrap">
                      {fb.answer}
                    </p>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
