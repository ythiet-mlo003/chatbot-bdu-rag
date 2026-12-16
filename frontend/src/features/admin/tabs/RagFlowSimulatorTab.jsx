/**
 * Tệp: frontend/src/features/admin/tabs/RagFlowSimulatorTab.jsx
 * Phân hệ: Quản trị Admin — Tab Mô phỏng luồng RAG động (Hybrid Retrieval v1.0)
 * Mục đích:
 *   Trực quan hóa toàn bộ đường ống xử lý thật của ChatBDU v1.0-stable bằng sơ đồ khối động
 *   (React + SVG, hỗ trợ Light & Dark Mode) với hai chế độ:
 *     1) Chạy trực tiếp (Live): Gửi câu hỏi thật qua SSE `/api/v1/chat/stream`, các khối & đường
 *        truyền phát sáng theo từng giai đoạn SSE (`planning` -> `analyzing` -> `retrieving` ->
 *        `packing` -> `generating` -> `verifying` -> `result`), hỗ trợ nhánh rẽ tắt khi Planner
 *        chọn `social`/`clarify`/`identity`/`form_link`.
 *     2) Phát lại từng bước (Replay): Chọn bất kỳ lượt hỏi đã lưu trong Nhật ký truy xuất (hoặc
 *        lượt Live vừa chạy), điều khiển Phát / Tạm dừng / Bước trước / Bước kế tiếp / Đặt lại và
 *        bấm vào từng khối để xem chi tiết trace thật (`timing`, `query_plan`, `retrieval_trace`,
 *        `context_trace`, `generation`, `sources`, `evidence`).
 */
import React, { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import {
  Play,
  Pause,
  SkipBack,
  SkipForward,
  RotateCcw,
  Square,
  Send,
  RefreshCw,
  GitBranch,
  Clock,
  Cpu,
  Layers,
  ShieldCheck,
  Sparkles,
  FileText,
  ChevronRight,
} from 'lucide-react';
import { adminApi } from '../../../services/adminApi';
import { chatApi } from '../../../services/chatApi';
import {
  STATUS_LABELS,
  CAMPUS_LABELS,
  TOPIC_LABELS,
  MAJOR_LABELS,
} from '../../../constants/campusAndLabels';
import { formatDuration } from '../../../utils/formatHelpers';

// Danh sách câu hỏi mẫu nhanh giúp Admin kiểm chứng đủ nhánh chính và nhánh rẽ tắt
const QUICK_SAMPLES = [
  {
    label: 'Tra cứu học phí K28',
    question: 'Tân sinh viên K28 cần đóng những khoản học phí và lệ phí nào khi nhập học?',
  },
  {
    label: 'So sánh 2 cơ sở',
    question: 'So sánh học phí ngành CNTT giữa Cơ sở chính Bình Dương và Phân hiệu Cà Mau năm 2026',
  },
  {
    label: 'Nhánh tắt (Chào)',
    question: 'Xin chào',
  },
];

// Thứ tự bước cho 2 kịch bản luồng: RAG đầy đủ và Nhánh rẽ tắt Planner
const RAG_REPLAY_STEPS = [
  { key: 'input', label: '1. Nhận câu hỏi đầu vào', nodes: ['input'], edges: [] },
  { key: 'planner', label: '2. Dialogue Planner định tuyến', nodes: ['planner'], edges: ['input->planner'] },
  { key: 'analyze', label: '3. Phân tích ý định (analyze_query)', nodes: ['analyze'], edges: ['planner->analyze'] },
  {
    key: 'branches',
    label: '4. Truy xuất song song BM25 + FAISS/BGE-M3 + Metadata',
    nodes: ['bm25', 'vector', 'metadata'],
    edges: ['analyze->bm25', 'analyze->vector', 'analyze->metadata'],
  },
  {
    key: 'rrf',
    label: '5. Hòa trộn Weighted RRF',
    nodes: ['rrf'],
    edges: ['bm25->rrf', 'vector->rrf', 'metadata->rrf'],
  },
  { key: 'reranker', label: '6. Cross-Encoder Reranker', nodes: ['reranker'], edges: ['rrf->reranker'] },
  {
    key: 'context',
    label: '7. SourceContextIndex & Đóng gói ngữ cảnh',
    nodes: ['context'],
    edges: ['reranker->context'],
  },
  {
    key: 'llm',
    label: '8. LLM Ollama (1 lượt · quality_review=0)',
    nodes: ['llm'],
    edges: ['context->llm'],
  },
  { key: 'guard', label: '9. Quality Guard & Evidence', nodes: ['guard'], edges: ['llm->guard'] },
  { key: 'output', label: '10. Trả kết quả & Trích dẫn nguồn', nodes: ['output'], edges: ['guard->output'] },
];

const SHORTCUT_REPLAY_STEPS = [
  { key: 'input', label: '1. Nhận câu hỏi đầu vào', nodes: ['input'], edges: [] },
  { key: 'planner', label: '2. Dialogue Planner (rẽ nhánh tắt)', nodes: ['planner'], edges: ['input->planner'] },
  {
    key: 'output',
    label: '3. Trả kết quả trực tiếp (bỏ qua Retrieval/LLM RAG)',
    nodes: ['output'],
    edges: ['planner->output'],
  },
];

// Ánh xạ tọa độ % chuẩn trên canvas 960x420 cho 10 nút kiến trúc
const DIAGRAM_NODES = [
  { id: 'input', title: 'Câu hỏi đầu vào', subtitle: 'User Query', x: 16, y: 165, w: 148, h: 66 },
  { id: 'planner', title: 'Dialogue Planner', subtitle: 'Định tuyến ngữ cảnh', x: 194, y: 165, w: 156, h: 66 },
  { id: 'analyze', title: 'Phân tích ý định', subtitle: 'analyze_query', x: 382, y: 165, w: 150, h: 66 },
  { id: 'bm25', title: 'BM25 Từ khóa', subtitle: 'IDF + TF chuẩn hóa', x: 564, y: 36, w: 156, h: 62 },
  { id: 'vector', title: 'FAISS / BGE-M3', subtitle: 'Vector 1024 chiều', x: 564, y: 112, w: 156, h: 62 },
  { id: 'metadata', title: 'Metadata Index', subtitle: 'Chủ đề · Ngành · Năm', x: 564, y: 188, w: 156, h: 62 },
  { id: 'rrf', title: 'Weighted RRF', subtitle: 'Hòa trộn xếp hạng', x: 754, y: 112, w: 176, h: 66 },
  { id: 'reranker', title: 'BGE Reranker', subtitle: 'Cross-Encoder chấm lại', x: 754, y: 294, w: 176, h: 66 },
  { id: 'context', title: 'SourceContextIndex', subtitle: 'Đóng gói ngữ cảnh', x: 552, y: 294, w: 174, h: 66 },
  { id: 'llm', title: 'LLM Ollama (1 lượt)', subtitle: 'quality_review = 0', x: 356, y: 294, w: 170, h: 66 },
  { id: 'guard', title: 'Quality Guard', subtitle: 'Evidence & Kiểm tra nhẹ', x: 176, y: 294, w: 154, h: 66 },
  { id: 'output', title: 'Câu trả lời cuối', subtitle: 'Markdown + Nguồn', x: 16, y: 294, w: 138, h: 66 },
];

const DIAGRAM_EDGES = [
  { id: 'input->planner', from: 'input', to: 'planner' },
  { id: 'planner->analyze', from: 'planner', to: 'analyze' },
  { id: 'planner->output', from: 'planner', to: 'output', shortcut: true },
  { id: 'analyze->bm25', from: 'analyze', to: 'bm25' },
  { id: 'analyze->vector', from: 'analyze', to: 'vector' },
  { id: 'analyze->metadata', from: 'analyze', to: 'metadata' },
  { id: 'bm25->rrf', from: 'bm25', to: 'rrf' },
  { id: 'vector->rrf', from: 'vector', to: 'rrf' },
  { id: 'metadata->rrf', from: 'metadata', to: 'rrf' },
  { id: 'rrf->reranker', from: 'rrf', to: 'reranker' },
  { id: 'reranker->context', from: 'reranker', to: 'context' },
  { id: 'context->llm', from: 'context', to: 'llm' },
  { id: 'llm->guard', from: 'llm', to: 'guard' },
  { id: 'guard->output', from: 'guard', to: 'output' },
];

const SHORTCUT_ACTIONS = new Set(['social', 'clarify', 'identity', 'form_link', 'general', 'history']);

/** Chuyển kết quả SSE `/api/v1/chat/stream` thành cùng định dạng với bản ghi Nhật ký truy xuất. */
function normalizeStreamResultToRecord(res) {
  const details = res.retrieval_details || {};
  const metrics = res.metrics || {};
  return {
    turn_id: res.turn_id || `live-${Date.now()}`,
    session_id: res.session_id,
    question: res.question || '',
    answer: res.answer || '',
    status: res.status || 'answer',
    action: res.action || details.action || 'direct',
    method: res.method || details.method || '',
    campus_scope: res.campus_scope || 'co_so_chinh',
    detected_topic: res.detected_topic || null,
    detected_major: res.detected_major || null,
    mode: details.mode || 'hybrid',
    model: details.model || '',
    duration: metrics.duration_seconds ?? 0,
    query: details.query || '',
    extra_query: details.extra_query || '',
    prompt_ids: details.prompt_ids || [],
    timing: metrics.timing_seconds || {},
    generation: metrics.generation || {},
    retrieval_trace: details.retrieval_trace || {},
    context_trace: details.context_trace || {},
    sources: Array.isArray(res.sources)
      ? res.sources.map((s, idx) =>
          Array.isArray(s)
            ? { source_order: idx + 1, url: s[0], title: s[1] }
            : { source_order: idx + 1, url: s.url || '', title: s.title || '' }
        )
      : [],
    evidence: res.evidence || [],
    timestamp: res.created_at || new Date().toISOString(),
  };
}

/** Tính toán đường cong SVG nối 2 khối trong sơ đồ. */
function buildEdgePath(edge) {
  const src = DIAGRAM_NODES.find((n) => n.id === edge.from);
  const dst = DIAGRAM_NODES.find((n) => n.id === edge.to);
  if (!src || !dst) return '';

  // Nhánh rẽ tắt từ Dialogue Planner -> Câu trả lời cuối (vòng phía trái)
  if (edge.shortcut) {
    const sx = src.x + src.w / 2;
    const sy = src.y + src.h;
    const dx = dst.x + dst.w / 2;
    const dy = dst.y;
    return `M ${sx} ${sy} C ${sx} ${sy + 46}, ${dx} ${dy - 46}, ${dx} ${dy}`;
  }

  // Nối dọc từ RRF xuống Reranker
  if (edge.from === 'rrf' && edge.to === 'reranker') {
    const sx = src.x + src.w / 2;
    const sy = src.y + src.h;
    const dx = dst.x + dst.w / 2;
    const dy = dst.y;
    return `M ${sx} ${sy} L ${dx} ${dy}`;
  }

  // Hàng dưới đi từ phải sang trái: reranker -> context -> llm -> guard -> output
  if (dst.x < src.x) {
    const sx = src.x;
    const sy = src.y + src.h / 2;
    const dx = dst.x + dst.w;
    const dy = dst.y + dst.h / 2;
    return `M ${sx} ${sy} L ${dx} ${dy}`;
  }

  // Hàng trên đi từ trái sang phải (gồm cả tỏa 3 nhánh và gộp vào RRF)
  const sx = src.x + src.w;
  const sy = src.y + src.h / 2;
  const dx = dst.x;
  const dy = dst.y + dst.h / 2;
  const midX = (sx + dx) / 2;
  return `M ${sx} ${sy} C ${midX} ${sy}, ${midX} ${dy}, ${dx} ${dy}`;
}

export default function RagFlowSimulatorTab({
  token,
  showNotice,
  initialRecord = null,
}) {
  const [mode, setMode] = useState(initialRecord ? 'replay' : 'live');
  const [logs, setLogs] = useState([]);
  const [loadingLogs, setLoadingLogs] = useState(false);

  // Dữ liệu lượt đang mô phỏng & trạng thái các bước
  const [activeRecord, setActiveRecord] = useState(initialRecord);
  const [selectedNodeId, setSelectedNodeId] = useState('input');
  const [showRawJson, setShowRawJson] = useState(false);

  // Chế độ Live SSE
  const [liveQuestion, setLiveQuestion] = useState(QUICK_SAMPLES[0].question);
  const [liveScope, setLiveScope] = useState('');
  const [liveRunning, setLiveRunning] = useState(false);
  const [liveStage, setLiveStage] = useState('');
  const [liveStageMessage, setLiveStageMessage] = useState('');
  const simSessionIdRef = useRef(null);
  const abortRef = useRef(null);
  const liveRequestIdRef = useRef('');

  // Chế độ Replay từng bước
  const [stepIndex, setStepIndex] = useState(initialRecord ? 99 : -1);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);

  const loadRecentLogs = useCallback(async () => {
    setLoadingLogs(true);
    try {
      const res = await adminApi.getLogs(token, { limit: 40 });
      const rows = Array.isArray(res.logs) ? res.logs : [];
      setLogs(rows);
      setActiveRecord((prev) => prev || rows[0] || null);
    } catch (err) {
      showNotice?.('error', err.message || 'Không tải được danh sách lượt truy xuất để mô phỏng.');
    } finally {
      setLoadingLogs(false);
    }
  }, [token, showNotice]);

  useEffect(() => {
    if (activeRecord && stepIndex < 0) {
      setStepIndex(99);
    }
  }, [activeRecord, stepIndex]);

  useEffect(() => {
    loadRecentLogs();
  }, [loadRecentLogs]);

  // Nếu người dùng bấm "Mô phỏng luồng" từ tab Nhật ký truy xuất
  useEffect(() => {
    if (initialRecord) {
      setMode('replay');
      setActiveRecord(initialRecord);
      setPlaying(false);
      const isShort = SHORTCUT_ACTIONS.has(initialRecord.action) || SHORTCUT_ACTIONS.has(initialRecord.status);
      setStepIndex((isShort ? SHORTCUT_REPLAY_STEPS.length : RAG_REPLAY_STEPS.length) - 1);
      setSelectedNodeId('planner');
    }
  }, [initialRecord]);

  const isShortcutRecord = useMemo(() => {
    if (!activeRecord) return false;
    return (
      SHORTCUT_ACTIONS.has(activeRecord.action) ||
      SHORTCUT_ACTIONS.has(activeRecord.status)
    );
  }, [activeRecord]);

  const replaySteps = isShortcutRecord ? SHORTCUT_REPLAY_STEPS : RAG_REPLAY_STEPS;

  // Chạy tự động theo timer trong chế độ Replay
  useEffect(() => {
    if (!playing || mode !== 'replay' || !activeRecord) return undefined;
    const delayMs = speed === 1.5 ? 620 : 950;
    const timer = setInterval(() => {
      setStepIndex((prev) => {
        if (prev >= replaySteps.length - 1) {
          setPlaying(false);
          return prev;
        }
        const next = prev + 1;
        const stepObj = replaySteps[next];
        if (stepObj?.nodes?.[0]) setSelectedNodeId(stepObj.nodes[0]);
        return next;
      });
    }, delayMs);
    return () => clearInterval(timer);
  }, [playing, mode, activeRecord, replaySteps, speed]);

  // Hủy stream SSE nếu unmount khi đang chạy Live
  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  // Thực thi Live qua SSE thật
  const handleRunLive = async (overrideQuestion) => {
    const q = (typeof overrideQuestion === 'string' ? overrideQuestion : liveQuestion).trim();
    if (!q || liveRunning) return;

    setMode('live');
    setPlaying(false);
    setLiveRunning(true);
    setLiveStage('planning');
    setLiveStageMessage('Đang gửi câu hỏi qua Dialogue Planner…');
    setSelectedNodeId('planner');

    const reqId = `sim-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    liveRequestIdRef.current = reqId;
    const controller = new AbortController();
    abortRef.current = controller;

    try {
      let sid = simSessionIdRef.current;
      if (!sid) {
        const created = await chatApi.createSession(token, 'Mô phỏng Admin · Hybrid Retrieval v1.0', liveScope || '');
        sid = created.session_id;
        simSessionIdRef.current = sid;
      }

      const result = await chatApi.streamChat({
        token,
        message: q,
        sessionId: sid,
        requestId: reqId,
        defaultScope: liveScope || null,
        signal: controller.signal,
        onStage: (ev) => {
          const st = ev?.stage || 'retrieving';
          setLiveStage(st);
          setLiveStageMessage(ev?.message || 'Đang xử lý...');
          const stageNodeMap = {
            queued: 'input',
            planning: 'planner',
            analyzing: 'analyze',
            retrieving: 'rrf',
            packing: 'context',
            generating: 'llm',
            verifying: 'guard',
          };
          if (stageNodeMap[st]) setSelectedNodeId(stageNodeMap[st]);
        },
      });

      const normalized = normalizeStreamResultToRecord(result);
      setActiveRecord(normalized);
      setLiveStage('done');
      setLiveStageMessage(`Hoàn tất trong ${formatDuration(normalized.duration)}`);
      const nextSteps =
        SHORTCUT_ACTIONS.has(normalized.action) || SHORTCUT_ACTIONS.has(normalized.status)
          ? SHORTCUT_REPLAY_STEPS
          : RAG_REPLAY_STEPS;
      setStepIndex(nextSteps.length - 1);
      setSelectedNodeId('output');
      loadRecentLogs();
    } catch (err) {
      if (err.name === 'AbortError') {
        setLiveStage('cancelled');
        setLiveStageMessage('Đã dừng mô phỏng.');
      } else {
        setLiveStage('error');
        setLiveStageMessage(err.message || 'Lỗi khi chạy mô phỏng Live.');
        showNotice?.('error', err.message || 'Chạy mô phỏng Live thất bại.');
      }
    } finally {
      setLiveRunning(false);
    }
  };

  const handleStopLive = async () => {
    abortRef.current?.abort();
    if (simSessionIdRef.current && liveRequestIdRef.current) {
      try {
        await chatApi.cancelChat(token, {
          sessionId: simSessionIdRef.current,
          requestId: liveRequestIdRef.current,
        });
      } catch {
        // Bỏ qua nếu job đã xong
      }
    }
    setLiveRunning(false);
  };

  const handleSelectReplayRecord = (rec) => {
    setActiveRecord(rec);
    setPlaying(false);
    const isShort = SHORTCUT_ACTIONS.has(rec?.action) || SHORTCUT_ACTIONS.has(rec?.status);
    const steps = isShort ? SHORTCUT_REPLAY_STEPS : RAG_REPLAY_STEPS;
    setStepIndex(steps.length - 1);
    setSelectedNodeId('planner');
  };

  const handleStartReplay = () => {
    if (!activeRecord) return;
    setMode('replay');
    if (stepIndex >= replaySteps.length - 1 || stepIndex < 0) {
      setStepIndex(0);
      setSelectedNodeId('input');
    }
    setPlaying(true);
  };

  // Tính tập node/edge đang phát sáng hoặc đã đi qua
  const visualState = useMemo(() => {
    const activeNodes = new Set();
    const doneNodes = new Set();
    const skippedNodes = new Set();
    const activeEdges = new Set();
    const doneEdges = new Set();

    const rMode = activeRecord?.mode || 'hybrid';

    if (liveRunning) {
      const stageToDone = {
        queued: ['input'],
        planning: ['input'],
        analyzing: ['input', 'planner'],
        retrieving: ['input', 'planner', 'analyze'],
        packing: ['input', 'planner', 'analyze', 'bm25', 'vector', 'metadata', 'rrf', 'reranker'],
        generating: ['input', 'planner', 'analyze', 'bm25', 'vector', 'metadata', 'rrf', 'reranker', 'context'],
        verifying: ['input', 'planner', 'analyze', 'bm25', 'vector', 'metadata', 'rrf', 'reranker', 'context', 'llm'],
      };
      const stageToActive = {
        queued: ['input'],
        planning: ['planner'],
        analyzing: ['analyze'],
        retrieving: ['bm25', 'vector', 'metadata', 'rrf', 'reranker'],
        packing: ['context'],
        generating: ['llm'],
        verifying: ['guard'],
      };
      const stageToActiveEdges = {
        planning: ['input->planner'],
        analyzing: ['planner->analyze'],
        retrieving: ['analyze->bm25', 'analyze->vector', 'analyze->metadata', 'bm25->rrf', 'vector->rrf', 'metadata->rrf', 'rrf->reranker'],
        packing: ['reranker->context'],
        generating: ['context->llm'],
        verifying: ['llm->guard'],
      };
      (stageToDone[liveStage] || []).forEach((n) => doneNodes.add(n));
      (stageToActive[liveStage] || []).forEach((n) => activeNodes.add(n));
      (stageToActiveEdges[liveStage] || []).forEach((e) => activeEdges.add(e));
      return { activeNodes, doneNodes, skippedNodes, activeEdges, doneEdges };
    }

    if (!activeRecord) {
      return { activeNodes, doneNodes, skippedNodes, activeEdges, doneEdges };
    }

    const clamped = Math.max(-1, Math.min(stepIndex, replaySteps.length - 1));
    for (let i = 0; i <= clamped; i += 1) {
      const step = replaySteps[i];
      if (!step) continue;
      if (i < clamped) {
        step.nodes.forEach((n) => doneNodes.add(n));
        step.edges.forEach((e) => doneEdges.add(e));
      } else {
        step.nodes.forEach((n) => activeNodes.add(n));
        step.edges.forEach((e) => activeEdges.add(e));
      }
    }

    if (isShortcutRecord) {
      ['analyze', 'bm25', 'vector', 'metadata', 'rrf', 'reranker', 'context', 'llm', 'guard'].forEach((n) =>
        skippedNodes.add(n)
      );
    } else if (rMode === 'bm25') {
      skippedNodes.add('vector');
      activeNodes.delete('vector');
      doneNodes.delete('vector');
    } else if (rMode === 'vector') {
      skippedNodes.add('bm25');
      activeNodes.delete('bm25');
      doneNodes.delete('bm25');
    }

    return { activeNodes, doneNodes, skippedNodes, activeEdges, doneEdges };
  }, [liveRunning, liveStage, activeRecord, stepIndex, replaySteps, isShortcutRecord]);

  // Nội dung chi tiết hiển thị tại Node Inspector dựa trên khối đang bấm
  const renderInspectorContent = () => {
    if (!activeRecord) {
      return (
        <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-400 dark:border-slate-700">
          Chạy câu hỏi Live hoặc chọn một lượt trong danh sách Nhật ký truy xuất để kiểm tra dữ liệu từng khối.
        </div>
      );
    }

    const rTrace = activeRecord.retrieval_trace || {};
    const cTrace = activeRecord.context_trace || {};
    const timing = activeRecord.timing || {};
    const gen = activeRecord.generation || {};
    const qPlan = rTrace.query_plan || {};
    const rankings = rTrace.rankings || {};

    switch (selectedNodeId) {
      case 'input':
        return (
          <div className="space-y-2 text-xs">
            <InfoRow label="Câu hỏi gốc" value={activeRecord.question} />
            <InfoRow label="Cơ sở yêu cầu" value={CAMPUS_LABELS[activeRecord.campus_scope] || activeRecord.campus_scope || 'Tự động'} />
            <InfoRow label="Chế độ truy xuất" value={activeRecord.mode || 'hybrid'} mono />
            <InfoRow label="Model sử dụng" value={activeRecord.model || '—'} mono />
          </div>
        );

      case 'planner':
        return (
          <div className="space-y-2 text-xs">
            <InfoRow label="Quyết định (action)" value={`${activeRecord.action || '—'} (${activeRecord.method || '—'})`} mono />
            <InfoRow label="Nhánh thực thi" value={isShortcutRecord ? 'Rẽ nhánh tắt trực tiếp tới câu trả lời (không cần tìm tài liệu)' : 'Chuyển tiếp xuống Hybrid Retrieval v1.0'} />
            <InfoRow label="Câu truy xuất sau diễn giải" value={activeRecord.query || '(Không viết lại / câu nhánh tắt)'} />
            {activeRecord.extra_query && <InfoRow label="Truy vấn bổ sung" value={activeRecord.extra_query} />}
            <InfoRow
              label="Thời gian xử lý ngữ cảnh"
              value={formatDuration(timing['Xử lý ngữ cảnh hội thoại'])}
              mono
            />
          </div>
        );

      case 'analyze':
        return (
          <div className="space-y-2 text-xs">
            <InfoRow
              label="Chủ đề phát hiện"
              value={TOPIC_LABELS[activeRecord.detected_topic] || activeRecord.detected_topic || 'Chưa phân loại'}
            />
            <InfoRow
              label="Ngành học phát hiện"
              value={MAJOR_LABELS[activeRecord.detected_major] || activeRecord.detected_major || 'Không chỉ định'}
            />
            <InfoRow label="Phạm vi cơ sở" value={CAMPUS_LABELS[activeRecord.campus_scope] || activeRecord.campus_scope || '—'} />
            {Object.keys(qPlan).length > 0 && (
              <div>
                <div className="font-semibold text-slate-500 mb-1">Query Plan chi tiết:</div>
                <pre className="max-h-44 overflow-auto rounded-lg bg-slate-900 p-2.5 font-mono text-[11px] text-sky-300 custom-scrollbar">
                  {JSON.stringify(qPlan, null, 2)}
                </pre>
              </div>
            )}
          </div>
        );

      case 'bm25':
      case 'vector':
      case 'metadata': {
        const list =
          selectedNodeId === 'bm25'
            ? rankings.bm25 || []
            : selectedNodeId === 'vector'
              ? rankings.vector || []
              : rankings.metadata || [];
        return (
          <div className="space-y-2 text-xs">
            <InfoRow
              label="Trạng thái nhánh"
              value={
                visualState.skippedNodes.has(selectedNodeId)
                  ? `Bỏ qua ở chế độ ${activeRecord.mode}`
                  : `Hoạt động (${list.length} ứng viên top trong trace)`
              }
            />
            {selectedNodeId === 'vector' && timing['Embedding câu hỏi'] != null && (
              <InfoRow label="Thời gian Embed BGE-M3" value={formatDuration(timing['Embedding câu hỏi'])} mono />
            )}
            {selectedNodeId === 'metadata' && rTrace.metadata_candidate_count != null && (
              <InfoRow label="Số ứng viên Metadata" value={String(rTrace.metadata_candidate_count)} mono />
            )}
            {list.length > 0 ? (
              <div>
                <div className="font-semibold text-slate-500 mb-1">Danh sách chunk_id đứng đầu nhánh {selectedNodeId.toUpperCase()}:</div>
                <ul className="space-y-1 max-h-40 overflow-auto custom-scrollbar">
                  {list.slice(0, 12).map((cid, i) => (
                    <li key={`${cid}-${i}`} className="rounded bg-slate-100 px-2 py-1 font-mono text-[11px] dark:bg-slate-800">
                      #{i + 1} · {cid}
                    </li>
                  ))}
                </ul>
              </div>
            ) : (
              <div className="text-slate-400 italic">Không có danh sách ranking riêng cho nhánh này trong trace.</div>
            )}
          </div>
        );
      }

      case 'rrf':
        return (
          <div className="space-y-2 text-xs">
            <InfoRow label="Thuật toán gộp" value={rTrace.fusion || 'weighted_reciprocal_rank_fusion'} mono />
            <InfoRow label="Hằng số rrf_k" value={String(rTrace.rrf_k ?? '—')} mono />
            <InfoRow label="Ứng viên trước/sau cap" value={`${rTrace.candidate_count_before_cap ?? '—'} → ${rTrace.candidate_count_after_cap ?? '—'} (cap=${rTrace.candidate_cap ?? '—'})`} mono />
          </div>
        );

      case 'reranker':
        return (
          <div className="space-y-2 text-xs">
            <InfoRow label="Thời gian Reranker" value={formatDuration(timing.Reranker)} mono />
            <InfoRow label="Tổng thời gian Truy xuất" value={formatDuration(timing['Truy xuất'])} mono />
            {Array.isArray(rTrace.top_ranked) && rTrace.top_ranked.length > 0 && (
              <div>
                <div className="font-semibold text-slate-500 mb-1">Top chunk sau Rerank:</div>
                <div className="space-y-1 max-h-44 overflow-auto custom-scrollbar">
                  {rTrace.top_ranked.slice(0, 8).map((item, i) => (
                    <div key={`${item.chunk_id}-${i}`} className="flex items-center justify-between rounded bg-slate-100 px-2 py-1 font-mono text-[11px] dark:bg-slate-800">
                      <span className="truncate mr-2">{item.chunk_id}</span>
                      <span className="shrink-0 font-bold text-bdu-700 dark:text-bdu-300">
                        {item.score != null ? Number(item.score).toFixed(4) : '—'}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        );

      case 'context':
        return (
          <div className="space-y-2 text-xs">
            <InfoRow label="Ngân sách ký tự" value={`${cTrace.used_chars_estimate ?? '—'} / ${cTrace.budget_chars ?? '—'} ký tự`} mono />
            <InfoRow label="Số văn bản / chunk chọn" value={`${cTrace.document_count ?? '—'} tài liệu · ${(activeRecord.prompt_ids || cTrace.selected_chunk_ids || []).length} đoạn`} mono />
            {(activeRecord.prompt_ids || cTrace.selected_chunk_ids || []).length > 0 && (
              <div className="flex flex-wrap gap-1">
                {(activeRecord.prompt_ids || cTrace.selected_chunk_ids || []).map((cid, i) => (
                  <span key={`${cid}-${i}`} className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[11px] dark:bg-slate-800">
                    {cid}
                  </span>
                ))}
              </div>
            )}
          </div>
        );

      case 'llm':
        return (
          <div className="space-y-2 text-xs">
            <InfoRow label="Model sinh câu trả lời" value={activeRecord.model || '—'} mono />
            <InfoRow
              label="Số lượt gọi LLM (1 lượt · không reviewer)"
              value={`rag_calls=${gen.rag_generation_calls ?? 1} · retries=${gen.generation_retries ?? 0} · quality_review_calls=${gen.quality_review_calls ?? 0}`}
              mono
            />
            <InfoRow
              label="Prompt / Output Tokens"
              value={`${gen.prompt_tokens ?? '—'} in / ${gen.output_tokens ?? '—'} out (${gen.tokens_per_second ? `${Number(gen.tokens_per_second).toFixed(1)} tok/s` : '—'})`}
              mono
            />
            {rTrace.llm_params && (
              <div>
                <div className="font-semibold text-slate-500 mb-1">Thông số LLM snapshot lượt này:</div>
                <pre className="max-h-36 overflow-auto rounded-lg bg-slate-900 p-2.5 font-mono text-[11px] text-amber-300 custom-scrollbar">
                  {JSON.stringify(rTrace.llm_params, null, 2)}
                </pre>
              </div>
            )}
          </div>
        );

      case 'guard':
        return (
          <div className="space-y-2 text-xs">
            <InfoRow label="Trạng thái sau kiểm chứng" value={STATUS_LABELS[activeRecord.status]?.label || activeRecord.status} />
            <InfoRow label="Chính sách rà soát" value="Chỉ kiểm tra xác định bằng code nhẹ (Quality Guard), 0 lượt LLM rà soát" />
            <InfoRow label="Số trích dẫn nguyên văn đã khóa" value={`${(activeRecord.evidence || []).length} trích dẫn`} mono />
          </div>
        );

      case 'output':
      default:
        return (
          <div className="space-y-2.5 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-md bg-bdu-50 px-2 py-0.5 font-bold text-bdu-700 dark:bg-bdu-950/60 dark:text-bdu-300">
                {STATUS_LABELS[activeRecord.status]?.label || activeRecord.status}
              </span>
              <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                Tổng thời gian: {formatDuration(activeRecord.duration)}
              </span>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 whitespace-pre-wrap text-slate-700 max-h-40 overflow-auto custom-scrollbar dark:border-slate-700 dark:bg-slate-800/60 dark:text-slate-200">
              {activeRecord.answer}
            </div>
            {Array.isArray(activeRecord.sources) && activeRecord.sources.length > 0 && (
              <div>
                <div className="font-semibold text-slate-500 mb-1">Nguồn trích dẫn ({activeRecord.sources.length}):</div>
                <ul className="space-y-1">
                  {activeRecord.sources.map((s, i) => (
                    <li key={i} className="truncate rounded bg-slate-100 px-2 py-1 text-[11px] dark:bg-slate-800">
                      <span className="font-bold text-bdu-600 dark:text-bdu-400">[{i + 1}]</span> {s.title || s.url}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        );
    }
  };

  const currentStepLabel = liveRunning
    ? liveStageMessage || 'Đang chạy trực tiếp qua SSE…'
    : activeRecord
      ? replaySteps[Math.max(0, Math.min(stepIndex, replaySteps.length - 1))]?.label || 'Sẵn sàng phát lại'
      : 'Chưa có lượt nào được chọn';

  return (
    <div className="space-y-5">
      {/* 1. Thanh điều khiển Chế độ Live & Replay */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <GitBranch className="h-5 w-5 text-bdu-600" />
            <div>
              <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                Mô phỏng luồng xử lý Hybrid Retrieval v1.0
              </h3>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Quan sát đường đi câu hỏi qua Dialogue Planner, 3 nhánh truy xuất, Weighted RRF, Reranker, SourceContextIndex và LLM 1 lượt.
              </p>
            </div>
          </div>

          <div className="inline-flex rounded-xl border border-slate-200 bg-slate-100 p-1 text-xs dark:border-slate-700 dark:bg-slate-800">
            <button
              type="button"
              onClick={() => {
                setPlaying(false);
                setMode('live');
              }}
              className={`rounded-lg px-3 py-1.5 font-semibold transition ${
                mode === 'live'
                  ? 'bdu-gradient text-white shadow-sm'
                  : 'text-slate-600 hover:text-slate-900 dark:text-slate-300'
              }`}
            >
              Chạy trực tiếp (Live)
            </button>
            <button
              type="button"
              onClick={() => {
                setMode('replay');
                if (activeRecord && stepIndex < 0) setStepIndex(replaySteps.length - 1);
              }}
              className={`rounded-lg px-3 py-1.5 font-semibold transition ${
                mode === 'replay'
                  ? 'bdu-gradient text-white shadow-sm'
                  : 'text-slate-600 hover:text-slate-900 dark:text-slate-300'
              }`}
            >
              Phát lại từ Nhật ký (Replay)
            </button>
          </div>
        </div>

        {/* Giao diện điều khiển Chế độ Live */}
        {mode === 'live' && (
          <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-800/40 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-semibold text-slate-600 dark:text-slate-300">Mẫu nhanh:</span>
              {QUICK_SAMPLES.map((sample) => (
                <button
                  key={sample.label}
                  type="button"
                  disabled={liveRunning}
                  onClick={() => {
                    setLiveQuestion(sample.question);
                    handleRunLive(sample.question);
                  }}
                  className="rounded-lg border border-bdu-200 bg-white px-2.5 py-1 font-medium text-bdu-700 hover:bg-bdu-50 disabled:opacity-50 dark:border-bdu-800 dark:bg-slate-900 dark:text-bdu-300 transition"
                >
                  <Sparkles className="mr-1 inline h-3 w-3" />
                  {sample.label}
                </button>
              ))}
            </div>

            <div className="flex flex-col sm:flex-row gap-2">
              <input
                type="text"
                value={liveQuestion}
                onChange={(e) => setLiveQuestion(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !liveRunning) handleRunLive();
                }}
                placeholder="Nhập câu hỏi kiểm thử để xem luồng SSE chạy qua từng khối..."
                className="flex-1 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm dark:border-slate-700 dark:bg-slate-900"
              />
              <select
                value={liveScope}
                onChange={(e) => setLiveScope(e.target.value)}
                className="rounded-xl border border-slate-300 bg-white px-3 py-2 font-medium dark:border-slate-700 dark:bg-slate-900"
              >
                <option value="">Cơ sở: Tự động</option>
                <option value="co_so_chinh">Cơ sở chính Bình Dương</option>
                <option value="ca_mau">Phân hiệu Cà Mau</option>
                <option value="ca_hai">Cả hai cơ sở</option>
              </select>
              {liveRunning ? (
                <button
                  type="button"
                  onClick={handleStopLive}
                  className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-rose-600 px-4 py-2 font-semibold text-white hover:bg-rose-700 transition"
                >
                  <Square className="h-3.5 w-3.5" />
                  Dừng SSE
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => handleRunLive()}
                  className="inline-flex items-center justify-center gap-1.5 rounded-xl bdu-gradient px-4 py-2 font-semibold text-white shadow-sm hover:opacity-95 transition"
                >
                  <Send className="h-3.5 w-3.5" />
                  Chạy mô phỏng
                </button>
              )}
            </div>
          </div>
        )}

        {/* Giao diện điều khiển Chế độ Replay */}
        {mode === 'replay' && (
          <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 dark:border-slate-800 dark:bg-slate-800/40 text-xs">
            <div className="flex flex-1 items-center gap-2 min-w-0">
              <select
                value={activeRecord?.turn_id || ''}
                onChange={(e) => {
                  const found = logs.find((item) => item.turn_id === e.target.value);
                  if (found) handleSelectReplayRecord(found);
                }}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 font-medium dark:border-slate-700 dark:bg-slate-900"
              >
                {logs.length === 0 && <option value="">Chưa có nhật ký truy xuất nào</option>}
                {activeRecord && !logs.some((item) => item.turn_id === activeRecord.turn_id) && (
                  <option value={activeRecord.turn_id}>
                    [Vừa chạy] {activeRecord.question?.slice(0, 75)}
                  </option>
                )}
                {logs.map((item) => (
                  <option key={item.turn_id} value={item.turn_id}>
                    [{STATUS_LABELS[item.status]?.label || item.status} · {formatDuration(item.duration)}] {item.question?.slice(0, 72)}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={loadRecentLogs}
                title="Tải lại danh sách nhật ký"
                className="shrink-0 rounded-xl border border-slate-300 bg-white p-2 text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300"
              >
                <RefreshCw className={`h-4 w-4 ${loadingLogs ? 'animate-spin' : ''}`} />
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-1.5 shrink-0">
              <button
                type="button"
                disabled={!activeRecord}
                onClick={() => {
                  setPlaying(false);
                  setStepIndex(0);
                  setSelectedNodeId('input');
                }}
                title="Đặt lại bước 1"
                className="inline-flex items-center gap-1 rounded-xl border border-slate-300 bg-white px-2.5 py-1.5 font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                Đầu
              </button>
              <button
                type="button"
                disabled={!activeRecord || stepIndex <= 0}
                onClick={() => {
                  setPlaying(false);
                  const prev = Math.max(0, stepIndex - 1);
                  setStepIndex(prev);
                  if (replaySteps[prev]?.nodes?.[0]) setSelectedNodeId(replaySteps[prev].nodes[0]);
                }}
                className="inline-flex items-center gap-1 rounded-xl border border-slate-300 bg-white px-2.5 py-1.5 font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
              >
                <SkipBack className="h-3.5 w-3.5" />
                Lùi
              </button>
              <button
                type="button"
                disabled={!activeRecord}
                onClick={() => (playing ? setPlaying(false) : handleStartReplay())}
                className="inline-flex items-center gap-1.5 rounded-xl bdu-gradient px-3.5 py-1.5 font-semibold text-white shadow-sm hover:opacity-95 disabled:opacity-40"
              >
                {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                {playing ? 'Tạm dừng' : 'Phát từng bước'}
              </button>
              <button
                type="button"
                disabled={!activeRecord || stepIndex >= replaySteps.length - 1}
                onClick={() => {
                  setPlaying(false);
                  const next = Math.min(replaySteps.length - 1, stepIndex + 1);
                  setStepIndex(next);
                  if (replaySteps[next]?.nodes?.[0]) setSelectedNodeId(replaySteps[next].nodes[0]);
                }}
                className="inline-flex items-center gap-1 rounded-xl border border-slate-300 bg-white px-2.5 py-1.5 font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
              >
                Tiếp
                <SkipForward className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                onClick={() => setSpeed((s) => (s === 1 ? 1.5 : 1))}
                className="rounded-xl border border-slate-300 bg-white px-2.5 py-1.5 font-mono font-bold text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300"
                title="Đổi tốc độ phát lại"
              >
                {speed}x
              </button>
            </div>
          </div>
        )}

        {/* Thanh trạng thái bước hiện tại */}
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-bdu-200/70 bg-bdu-50/60 px-3.5 py-2 text-xs dark:border-bdu-900 dark:bg-bdu-950/30">
          <div className="flex items-center gap-2 font-semibold text-bdu-800 dark:text-bdu-200">
            <span
              className={`h-2.5 w-2.5 rounded-full ${
                liveRunning || playing
                  ? 'bg-emerald-500 animate-pulse'
                  : activeRecord
                    ? 'bg-bdu-600'
                    : 'bg-slate-400'
              }`}
            />
            <span>{currentStepLabel}</span>
          </div>
          {activeRecord && (
            <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-500 dark:text-slate-400">
              <span className="inline-flex items-center gap-1 font-mono">
                <Clock className="h-3 w-3" />
                {formatDuration(activeRecord.duration)}
              </span>
              <span className="inline-flex items-center gap-1 font-mono">
                <Cpu className="h-3 w-3" />
                {activeRecord.model || '—'}
              </span>
              <span className="inline-flex items-center gap-1 font-mono">
                <Layers className="h-3 w-3" />
                {activeRecord.mode || 'hybrid'}
              </span>
            </div>
          )}
        </div>
      </section>

      {/* 2. Sơ đồ khối động + Bảng Thanh tra nút đang chọn */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
        {/* Sơ đồ đường ống SVG + Khối nút */}
        <section className="xl:col-span-8 rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3 text-xs">
            <span className="font-bold text-slate-800 dark:text-slate-200">
              Sơ đồ đường ống thực thi (Bấm vào từng khối để xem trace)
            </span>
            <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-500 dark:text-slate-400">
              <span className="inline-flex items-center gap-1">
                <span className="h-2.5 w-2.5 rounded-full bg-bdu-500" /> Đang chạy
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="h-2.5 w-2.5 rounded-full bg-emerald-500" /> Hoàn thành
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="h-2.5 w-2.5 rounded-full bg-slate-300 dark:bg-slate-600" /> Bỏ qua / Rẽ tắt
              </span>
            </div>
          </div>

          <div className="w-full overflow-x-auto custom-scrollbar pb-1">
            <div className="relative min-w-[780px] aspect-[960/390] rounded-xl border border-slate-100 bg-slate-50/70 dark:border-slate-800 dark:bg-slate-950/60 overflow-hidden">
              <svg
                viewBox="0 0 960 390"
                className="w-full h-full select-none"
                role="img"
                aria-label="Sơ đồ luồng Hybrid Retrieval v1.0"
              >
                <defs>
                  <marker
                    id="rag-arrow-idle"
                    viewBox="0 0 10 10"
                    refX="8"
                    refY="5"
                    markerWidth="6"
                    markerHeight="6"
                    orient="auto-start-reverse"
                  >
                    <path d="M 0 1 L 10 5 L 0 9 z" className="fill-slate-300 dark:fill-slate-600" />
                  </marker>
                  <marker
                    id="rag-arrow-done"
                    viewBox="0 0 10 10"
                    refX="8"
                    refY="5"
                    markerWidth="6"
                    markerHeight="6"
                    orient="auto-start-reverse"
                  >
                    <path d="M 0 1 L 10 5 L 0 9 z" className="fill-emerald-500" />
                  </marker>
                  <marker
                    id="rag-arrow-active"
                    viewBox="0 0 10 10"
                    refX="8"
                    refY="5"
                    markerWidth="6"
                    markerHeight="6"
                    orient="auto-start-reverse"
                  >
                    <path d="M 0 1 L 10 5 L 0 9 z" className="fill-bdu-500" />
                  </marker>
                </defs>

                {/* Nhãn nhóm 3 nhánh truy xuất song song */}
                <rect
                  x="550"
                  y="14"
                  width="184"
                  height="248"
                  rx="14"
                  className="fill-bdu-50/40 stroke-bdu-200/80 dark:fill-bdu-950/20 dark:stroke-bdu-800/60"
                  strokeWidth="1"
                  strokeDasharray="4 4"
                />
                <text
                  x="642"
                  y="28"
                  textAnchor="middle"
                  className="fill-bdu-700 dark:fill-bdu-300 text-[10px] font-bold"
                >
                  3 NHÁNH TRUY XUẤT SONG SONG
                </text>

                {/* Đường truyền SVG */}
                {DIAGRAM_EDGES.map((edge) => {
                  const isActive = visualState.activeEdges.has(edge.id);
                  const isDone = visualState.doneEdges.has(edge.id);
                  const isEdgeSkipped =
                    visualState.skippedNodes.has(edge.from) || visualState.skippedNodes.has(edge.to);
                  const strokeCls = isActive
                    ? 'stroke-bdu-500 rag-flow-line-active'
                    : isDone
                      ? 'stroke-emerald-500'
                      : 'stroke-slate-300 dark:stroke-slate-700';
                  const markerId = isActive
                    ? 'url(#rag-arrow-active)'
                    : isDone
                      ? 'url(#rag-arrow-done)'
                      : 'url(#rag-arrow-idle)';
                  return (
                    <path
                      key={edge.id}
                      d={buildEdgePath(edge)}
                      fill="none"
                      strokeWidth={isActive ? 3 : isDone ? 2.4 : 1.7}
                      strokeDasharray={edge.shortcut && !isActive && !isDone ? '5 4' : undefined}
                      opacity={isEdgeSkipped ? 0.32 : 1}
                      markerEnd={markerId}
                      className={`${strokeCls} transition-colors duration-200`}
                    />
                  );
                })}

                {/* Các khối nút kiến trúc */}
                {DIAGRAM_NODES.map((node) => {
                  const isActive = visualState.activeNodes.has(node.id);
                  const isDone = visualState.doneNodes.has(node.id);
                  const isSkipped = visualState.skippedNodes.has(node.id);
                  const isSelected = selectedNodeId === node.id;

                  const rectCls = isSkipped
                    ? 'fill-slate-100/70 stroke-slate-200 dark:fill-slate-900/50 dark:stroke-slate-800'
                    : isActive
                      ? 'fill-bdu-50 stroke-bdu-500 dark:fill-bdu-950/70 dark:stroke-bdu-400'
                      : isDone
                        ? 'fill-emerald-50/80 stroke-emerald-400 dark:fill-emerald-950/40 dark:stroke-emerald-600'
                        : 'fill-white stroke-slate-200 dark:fill-slate-900 dark:stroke-slate-700';

                  return (
                    <g
                      key={node.id}
                      onClick={() => setSelectedNodeId(node.id)}
                      className="cursor-pointer group"
                      opacity={isSkipped ? 0.45 : 1}
                    >
                      {isSelected && (
                        <rect
                          x={node.x - 4}
                          y={node.y - 4}
                          width={node.w + 8}
                          height={node.h + 8}
                          rx="15"
                          fill="none"
                          strokeWidth="2.5"
                          className="stroke-bdu-500 dark:stroke-bdu-400"
                        />
                      )}
                      <rect
                        x={node.x}
                        y={node.y}
                        width={node.w}
                        height={node.h}
                        rx="12"
                        strokeWidth={isActive || isDone ? '2' : '1.4'}
                        className={`${rectCls} transition-all duration-200`}
                      />
                      <text
                        x={node.x + node.w / 2}
                        y={node.y + 27}
                        textAnchor="middle"
                        className={`text-[12px] font-bold ${
                          isActive
                            ? 'fill-bdu-800 dark:fill-bdu-200'
                            : isDone
                              ? 'fill-emerald-800 dark:fill-emerald-200'
                              : 'fill-slate-800 dark:fill-slate-100'
                        }`}
                      >
                        {node.title}
                      </text>
                      <text
                        x={node.x + node.w / 2}
                        y={node.y + 45}
                        textAnchor="middle"
                        className="fill-slate-500 dark:fill-slate-400 text-[10px] font-medium"
                      >
                        {isSkipped ? 'Bỏ qua' : node.subtitle}
                      </text>
                    </g>
                  );
                })}
              </svg>
            </div>
          </div>
        </section>

        {/* Bảng Thanh tra dữ liệu của Khối đang chọn */}
        <section className="xl:col-span-4 rounded-2xl border border-slate-200 bg-white p-4 space-y-3 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between gap-2 border-b border-slate-100 pb-2.5 dark:border-slate-800">
            <div className="flex items-center gap-2 min-w-0">
              <ShieldCheck className="h-4 w-4 text-bdu-600 shrink-0" />
              <div className="min-w-0">
                <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                  Chi tiết khối đang chọn
                </div>
                <h4 className="truncate text-sm font-bold text-slate-900 dark:text-white">
                  {DIAGRAM_NODES.find((n) => n.id === selectedNodeId)?.title || 'Câu hỏi đầu vào'}
                </h4>
              </div>
            </div>
            {activeRecord && (
              <button
                type="button"
                onClick={() => setShowRawJson((v) => !v)}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 text-[11px] font-semibold text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300"
              >
                <FileText className="h-3 w-3" />
                {showRawJson ? 'Xem tóm tắt' : 'JSON gốc'}
              </button>
            )}
          </div>

          {showRawJson && activeRecord ? (
            <pre className="max-h-96 overflow-auto rounded-xl bg-slate-900 p-3 font-mono text-[11px] text-emerald-300 custom-scrollbar">
              {JSON.stringify(
                {
                  action: activeRecord.action,
                  method: activeRecord.method,
                  mode: activeRecord.mode,
                  model: activeRecord.model,
                  timing: activeRecord.timing,
                  generation: activeRecord.generation,
                  retrieval_trace: activeRecord.retrieval_trace,
                  context_trace: activeRecord.context_trace,
                },
                null,
                2
              )}
            </pre>
          ) : (
            renderInspectorContent()
          )}

          {/* Thanh chọn nhanh giữa các khối trên màn hình nhỏ */}
          <div className="pt-2 border-t border-slate-100 dark:border-slate-800">
            <div className="text-[11px] font-semibold text-slate-400 mb-1.5">Chuyển nhanh khối:</div>
            <div className="flex flex-wrap gap-1">
              {DIAGRAM_NODES.map((n) => (
                <button
                  key={n.id}
                  type="button"
                  onClick={() => setSelectedNodeId(n.id)}
                  className={`inline-flex items-center gap-0.5 rounded-lg px-2 py-1 text-[11px] font-medium transition ${
                    selectedNodeId === n.id
                      ? 'bg-bdu-600 text-white'
                      : 'bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300'
                  }`}
                >
                  {n.title}
                  <ChevronRight className="h-2.5 w-2.5 opacity-60" />
                </button>
              ))}
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}

function InfoRow({ label, value, mono = false }) {
  return (
    <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 px-3 py-2 dark:border-slate-800 dark:bg-slate-800/40">
      <div className="text-[10px] font-bold uppercase tracking-wide text-slate-400">{label}</div>
      <div className={`mt-0.5 break-words text-slate-800 dark:text-slate-200 ${mono ? 'font-mono text-[11px]' : ''}`}>
        {value || '—'}
      </div>
    </div>
  );
}
