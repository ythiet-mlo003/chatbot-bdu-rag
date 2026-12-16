/**
 * Tệp: frontend/src/features/chat/ChatMessageItem.jsx
 * Phân hệ: Giao diện hội thoại sinh viên
 * Mục đích:
 *   Hiển thị một cặp Câu hỏi sinh viên + Câu trả lời của Chatbot BDU theo từng trạng thái (`status`):
 *   hiệu ứng chữ in từ từ (Typewriter), thẻ nguồn chính thức, nút Trích dẫn gốc, nút Sao chép,
 *   Like/Dislike (gửi reason_code + comment), thời gian xử lý (vd: 12.04s), và Chi tiết truy xuất (Admin).
 */
import React, { useState, useEffect, useRef } from 'react';
import {
  ExternalLink,
  FileText,
  Quote,
  Copy,
  Check,
  ThumbsUp,
  ThumbsDown,
  AlertTriangle,
  Info,
  RotateCcw,
  SearchCode,
  Clock,
  FastForward,
} from 'lucide-react';
import BotLogoAvatar from '../../components/common/BotLogoAvatar';
import { DISLIKE_REASONS } from '../../constants/campusAndLabels';
import { renderSafeMarkdown } from '../../utils/markdownRenderer';
import { formatDuration } from '../../utils/formatHelpers';
import UserAvatarBadge from '../../components/common/UserAvatarBadge';

export default function ChatMessageItem({
  turn,
  isLatest,
  isAdmin,
  user,
  onOpenPanel,
  onRetry,
  onFeedback,
  onTypingTick,
}) {
  const fullAnswer = turn.answer || '';
  const shouldAnimate =
    Boolean(turn._animate) &&
    turn.status !== 'form_link' &&
    turn.status !== 'error' &&
    fullAnswer.length > 0;

  const [visibleLen, setVisibleLen] = useState(shouldAnimate ? 0 : fullAnswer.length);
  const [copied, setCopied] = useState(false);
  const [rating, setRating] = useState(null);
  const [showReasons, setShowReasons] = useState(false);
  const [commentText, setCommentText] = useState('');
  const [feedbackSent, setFeedbackSent] = useState(false);
  const tickRef = useRef(onTypingTick);
  tickRef.current = onTypingTick;

  useEffect(() => {
    if (!shouldAnimate) {
      setVisibleLen(fullAnswer.length);
      return;
    }
    setVisibleLen(0);
    const stepSize = fullAnswer.length > 700 ? 7 : fullAnswer.length > 350 ? 4 : 3;
    const timer = setInterval(() => {
      setVisibleLen((prev) => {
        const next = Math.min(fullAnswer.length, prev + stepSize);
        if (next >= fullAnswer.length) clearInterval(timer);
        return next;
      });
      if (tickRef.current) tickRef.current();
    }, 16);

    return () => clearInterval(timer);
  }, [fullAnswer, shouldAnimate]);

  const isTyping = visibleLen < fullAnswer.length;
  const displayedText = isTyping ? fullAnswer.slice(0, visibleLen) : fullAnswer;

  const hasEvidence = Array.isArray(turn.evidence) && turn.evidence.length > 0;
  const rawSources = Array.isArray(turn.sources) ? turn.sources : [];
  const durationSeconds = turn.metrics?.duration_seconds ?? turn.duration ?? 0;

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(fullAnswer);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Bỏ qua nếu trình duyệt chặn clipboard
    }
  };

  const handleVote = (vote, reasonCode = '') => {
    setRating(vote);
    if (vote === 'down' && !reasonCode) {
      setShowReasons(true);
      return;
    }
    setShowReasons(false);
    setFeedbackSent(true);
    onFeedback({
      turn_id: turn.turn_id || null,
      question: turn.question,
      answer: fullAnswer,
      rating: vote,
      reason_code: reasonCode,
      comment: commentText,
    });
  };

  return (
    <div className="space-y-4 animate-fade-in-up">
      {/* Tin nhắn của sinh viên */}
      <div className="flex items-start justify-end gap-2.5">
        <div className="max-w-[86%] sm:max-w-[78%] rounded-2xl rounded-tr-sm bdu-gradient px-4 py-2.5 text-[15px] leading-relaxed text-white shadow-sm whitespace-pre-wrap break-words">
          {turn.question}
        </div>
        {user && (
          <div className="mt-0.5 hidden sm:block">
            <UserAvatarBadge user={user} size="sm" />
          </div>
        )}
      </div>

      {/* Tin nhắn của Trợ lý BDU */}
      <div className="flex items-start gap-2.5 sm:gap-3">
        <BotLogoAvatar size="sm" className="mt-0.5 hidden sm:block" />

        <div className="min-w-0 flex-1 max-w-[95%] sm:max-w-[90%] space-y-2.5">
          {/* Chỉ hiển thị nhãn trạng thái khi cần làm rõ hoặc trả lời một phần */}
          {(turn.status === 'partial' || turn.status === 'clarify') && (
            <div className="flex flex-wrap items-center gap-1.5">
              {turn.status === 'partial' && (
                <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-[11px] font-medium text-amber-800 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-300">
                  <Info className="h-3 w-3" />
                  Trả lời một phần
                </span>
              )}
              {turn.status === 'clarify' && (
                <span className="inline-flex items-center gap-1 rounded-full border border-sky-200 bg-sky-50 px-2.5 py-0.5 text-[11px] font-medium text-sky-800 dark:border-sky-800 dark:bg-sky-950/60 dark:text-sky-300">
                  Cần làm rõ thêm
                </span>
              )}
            </div>
          )}

          {/* Nội dung chính theo status */}
          {turn.status === 'form_link' ? (
            <div className="rounded-2xl border border-bdu-200 bg-bdu-50/70 p-4 dark:border-bdu-800 dark:bg-bdu-950/40 animate-scale-pop">
              <div className="flex items-start gap-3">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bdu-gradient text-white">
                  <FileText className="h-5 w-5" />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-semibold text-slate-900 dark:text-white">
                    Danh mục Văn bản &amp; Biểu mẫu sinh viên BDU
                  </div>
                  <p className="mt-0.5 text-xs text-slate-600 dark:text-slate-400">
                    Bao gồm mẫu đơn SV24.007 (Đơn xin thôi học, nghỉ học tạm thời / bảo lưu) và các biểu mẫu học vụ chính thức.
                  </p>
                  <a
                    href={fullAnswer}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="mt-3 inline-flex items-center gap-1.5 rounded-xl bdu-gradient bdu-gradient-hover px-3.5 py-2 text-xs font-medium text-white shadow-sm transition"
                  >
                    Mở trang tải biểu mẫu BDU
                    <ExternalLink className="h-3.5 w-3.5" />
                  </a>
                </div>
              </div>
            </div>
          ) : turn.status === 'error' ? (
            <div className="rounded-2xl border border-red-200 bg-red-50/80 p-4 text-sm text-red-800 dark:border-red-900/60 dark:bg-red-950/40 dark:text-red-300">
              <div className="flex items-start gap-2.5">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                <div className="space-y-2">
                  <p>{fullAnswer}</p>
                  <button
                    onClick={() => onRetry(turn.question, turn.request_id)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-red-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-red-700 transition"
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    Thử gửi lại
                  </button>
                </div>
              </div>
            </div>
          ) : (
            <div
              className={`rounded-2xl rounded-tl-sm border px-4 py-3.5 text-[15px] shadow-sm ${
                turn.status === 'refuse'
                  ? 'border-slate-200 bg-slate-100/85 text-slate-700 dark:border-slate-800 dark:bg-slate-900/90 dark:text-slate-300'
                  : 'border-slate-200/90 bg-white/95 text-slate-800 dark:border-slate-800 dark:bg-slate-900/90 dark:text-slate-100'
              }`}
            >
              <div
                className="bdu-markdown break-words"
                dangerouslySetInnerHTML={{
                  __html:
                    renderSafeMarkdown(displayedText) +
                    (isTyping ? '<span class="typing-caret"></span>' : ''),
                }}
              />

              {isTyping && (
                <div className="mt-2 flex justify-end">
                  <button
                    type="button"
                    onClick={() => setVisibleLen(fullAnswer.length)}
                    className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-500 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-400 transition"
                  >
                    <FastForward className="h-3 w-3" />
                    Hiện toàn bộ
                  </button>
                </div>
              )}

              {!isTyping && turn.status === 'refuse' && (
                <div className="mt-3 rounded-xl bg-white/80 p-2.5 text-xs text-slate-600 border border-slate-200/70 dark:bg-slate-800/60 dark:text-slate-400 dark:border-slate-700 animate-fade-in">
                  Mẹo: Hãy ghi rõ <strong>ngành học</strong>, <strong>khóa/năm học</strong>, hoặc{' '}
                  <strong>cơ sở (Bình Dương / Cà Mau)</strong> để mình tra chính xác hơn.
                </div>
              )}
            </div>
          )}

          {/* Thẻ nguồn chính thức */}
          {!isTyping && rawSources.length > 0 && (
            <div className="flex flex-wrap gap-1.5 animate-fade-in">
              {rawSources.map((src, idx) => {
                const url = Array.isArray(src) ? src[0] : src.url;
                const title = Array.isArray(src) ? src[1] : src.title || src.url;
                return (
                  <a
                    key={`${url}-${idx}`}
                    href={url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex max-w-full items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-bdu-700 shadow-sm transition hover:border-bdu-300 hover:bg-bdu-50 dark:border-slate-800 dark:bg-slate-900 dark:text-bdu-300 dark:hover:border-bdu-700"
                  >
                    <FileText className="h-3.5 w-3.5 shrink-0" />
                    <span className="truncate max-w-[230px] sm:max-w-[360px]">{title}</span>
                    <ExternalLink className="h-3 w-3 shrink-0 opacity-70" />
                  </a>
                );
              })}
            </div>
          )}

          {/* Thanh hành động & thời gian xử lý */}
          {!isTyping && turn.status !== 'error' && (
            <div className="flex flex-wrap items-center gap-1.5 pt-0.5 text-xs text-slate-500 dark:text-slate-400 animate-fade-in">
              {hasEvidence && (
                <button
                  onClick={() => onOpenPanel(turn, 'evidence')}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:border-bdu-300 hover:text-bdu-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 transition"
                >
                  <Quote className="h-3 w-3" />
                  Trích dẫn gốc ({turn.evidence.length})
                </button>
              )}

              <button
                onClick={handleCopy}
                className="inline-flex items-center gap-1 rounded-lg px-2 py-1 hover:bg-slate-100 dark:hover:bg-slate-800 transition"
                title="Sao chép câu trả lời"
              >
                {copied ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}
                <span className="hidden sm:inline">{copied ? 'Đã chép' : 'Sao chép'}</span>
              </button>

              <div className="flex items-center gap-0.5">
                <button
                  onClick={() => handleVote('up')}
                  disabled={feedbackSent}
                  aria-label="Hữu ích"
                  className={`rounded-lg p-1.5 transition ${
                    rating === 'up'
                      ? 'bg-emerald-50 text-emerald-600 dark:bg-emerald-950/60 dark:text-emerald-400'
                      : 'hover:bg-slate-100 dark:hover:bg-slate-800'
                  }`}
                >
                  <ThumbsUp className="h-3.5 w-3.5" />
                </button>
                <button
                  onClick={() => handleVote('down')}
                  disabled={feedbackSent}
                  aria-label="Chưa chính xác"
                  className={`rounded-lg p-1.5 transition ${
                    rating === 'down'
                      ? 'bg-red-50 text-red-600 dark:bg-red-950/60 dark:text-red-400'
                      : 'hover:bg-slate-100 dark:hover:bg-slate-800'
                  }`}
                >
                  <ThumbsDown className="h-3.5 w-3.5" />
                </button>
              </div>

              {feedbackSent && (
                <span className="text-[11px] text-emerald-600 dark:text-emerald-400">
                  Cảm ơn góp ý!
                </span>
              )}

              <span
                className="ml-auto inline-flex items-center gap-1 rounded-md bg-slate-100 px-2 py-0.5 font-mono text-[11px] text-slate-600 dark:bg-slate-800/80 dark:text-slate-400"
                title="Thời gian xử lý câu trả lời"
              >
                <Clock className="h-3 w-3 opacity-75" />
                {formatDuration(durationSeconds)}
              </span>

              {isAdmin && (
                <button
                  onClick={() => onOpenPanel(turn, 'retrieval')}
                  className="inline-flex items-center gap-1 rounded-lg border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800 hover:bg-amber-100 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-300 transition"
                >
                  <SearchCode className="h-3 w-3" />
                  Chi tiết truy xuất
                </button>
              )}
            </div>
          )}

          {/* Hộp chọn lý do + ghi chú khi bấm Dislike */}
          {showReasons && !feedbackSent && (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-700 dark:bg-slate-800/70 space-y-2.5 animate-fade-in">
              <div className="text-xs font-medium text-slate-700 dark:text-slate-300">
                Điều gì chưa ổn ở câu trả lời này?
              </div>
              <input
                type="text"
                value={commentText}
                onChange={(e) => setCommentText(e.target.value)}
                placeholder="Ghi chú thêm (tùy chọn)..."
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-600 dark:bg-slate-900"
              />
              <div className="flex flex-wrap gap-1.5">
                {DISLIKE_REASONS.map((reason) => (
                  <button
                    key={reason.code}
                    onClick={() => handleVote('down', reason.code)}
                    className="rounded-full border border-slate-300 bg-white px-2.5 py-1 text-xs text-slate-700 hover:border-bdu-400 hover:text-bdu-700 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-300 transition"
                  >
                    {reason.label}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
