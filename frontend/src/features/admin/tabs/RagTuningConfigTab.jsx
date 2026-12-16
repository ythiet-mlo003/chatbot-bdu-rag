/**
 * Tệp: frontend/src/features/admin/tabs/RagTuningConfigTab.jsx
 * Phân hệ: Quản trị Admin — Tab Tinh chỉnh LLM Ollama & 10 Tham số Hybrid Retrieval v1.0
 * Mục đích:
 *   Cho phép Quản trị viên:
 *     1) Kiểm tra kết nối Ollama thật, xem danh sách model đã cài, chọn chế độ chạy (Mock / Real)
 *     2) Cấu hình phần cứng & sinh văn bản (`model`, `ollama_url`, `num_ctx`, `num_predict`, `num_predict_max`, `max_context_chars`, `embed_device`, `rerank_device`, `max_concurrency`)
 *     3) Tinh chỉnh trực tiếp 10 trọng số & tham số của thuật toán Hybrid Retrieval v1.0 (`candidate_cap`, `meta_candidate_cap`, `expansion_weight`, `decomposition_weight`, `metadata_list_weight`, `rrf_k`, `reranker_weight`, `rrf_weight`, `metadata_weight`, `metadata_cache`), kèm nút Khôi phục chuẩn và Nạp lại Retriever.
 */
import React, { useState, useEffect, useCallback } from 'react';
import {
  Cpu,
  Sliders,
  Save,
  RotateCcw,
  RefreshCw,
  CheckCircle2,
  AlertTriangle,
} from 'lucide-react';
import { adminApi } from '../../../services/adminApi';
import ParamHelpPopover from '../../../components/common/ParamHelpPopover';

// Danh sách dự phòng 2 model chính thức (đồng bộ 1-1 với Backend allowlist)
const FALLBACK_ALLOWED_MODELS = [
  {
    order: 1,
    display_name: 'Qwen 3.8 27B',
    tag: 'qwen3.8:27b',
    think: false,
    role: 'Mặc định',
    is_default: true,
    pull_command: 'ollama pull qwen3.8:27b',
  },
  {
    order: 2,
    display_name: 'Gemma 4 26B-A4B (QAT)',
    tag: 'gemma4:26b-a4b-it-qat',
    think: false,
    role: 'Thay thế, ưu tiên tốc độ',
    is_default: false,
    pull_command: 'ollama pull gemma4:26b-a4b-it-qat',
  },
];

// Đặc tả 10 tham số cốt lõi của Hybrid Retrieval v1.0 để render thanh trượt đồng bộ
const RETRIEVAL_7521_CONTROLS = [
  { key: 'candidate_cap', label: 'Số ứng viên Hybrid tối đa (candidate_cap)', min: 30, max: 240, step: 10 },
  { key: 'meta_candidate_cap', label: 'Số ứng viên Metadata tối đa (meta_candidate_cap)', min: 10, max: 160, step: 5 },
  { key: 'expansion_weight', label: 'Trọng số mở rộng truy vấn (expansion_weight)', min: 0.05, max: 0.8, step: 0.05 },
  { key: 'decomposition_weight', label: 'Trọng số tách ý phức hợp (decomposition_weight)', min: 0.1, max: 1.0, step: 0.05 },
  { key: 'metadata_list_weight', label: 'Trọng số danh sách Metadata (metadata_list_weight)', min: 0.1, max: 1.5, step: 0.05 },
  { key: 'rrf_k', label: 'Hằng số hòa trộn RRF (rrf_k)', min: 1, max: 200, step: 1 },
  { key: 'reranker_weight', label: 'Trọng số Cross-Encoder Reranker (reranker_weight)', min: 0.1, max: 1.0, step: 0.05 },
  { key: 'rrf_weight', label: 'Trọng số điểm RRF khi xếp hạng cuối (rrf_weight)', min: 0.0, max: 0.8, step: 0.05 },
  { key: 'metadata_weight', label: 'Trọng số khớp Metadata văn bản (metadata_weight)', min: 0.0, max: 0.5, step: 0.02 },
];

// Từ điển giải thích ngắn gọn bằng tiếng Việt cho MỌI thông số trong tab LLM & Hybrid Retrieval
const PARAM_HELP = {
  mock_mode: {
    title: 'Chế độ xem trước (BDU_MOCK_MODE)',
    meaning: 'Dùng dữ liệu mô phỏng thay cho Ollama và FAISS/GPU thật để thử giao diện và luồng chat.',
    impact: 'Khi bật, hệ thống không kiểm tra /api/tags của Ollama và trả lời bằng kịch bản mẫu nhanh.',
    recommended: 'Tắt (0) trên máy chủ VM GPU L4 chạy thật; chỉ bật khi kiểm thử UI trên laptop.',
  },
  model: {
    title: 'Model Ollama chính thức',
    meaning: 'Chọn 1 trong 2 mô hình ngôn ngữ lớn chính thức được kiểm thử cho ChatBDU (cả hai chạy với think=false).',
    impact: 'Qwen 3.8 27B bám bảng biểu và quy chế chi tiết tốt hơn; Gemma 4 26B QAT phản hồi nhanh hơn trên L4.',
    recommended: 'qwen3.8:27b (Mặc định) hoặc gemma4:26b-a4b-it-qat khi ưu tiên tốc độ.',
  },
  ollama_url: {
    title: 'Ollama URL (BDU_DIALOGUE_OLLAMA_URL)',
    meaning: 'Địa chỉ HTTP của dịch vụ Ollama phục vụ planner và bước sinh câu trả lời RAG.',
    impact: 'Sai địa chỉ hoặc cổng sẽ khiến /health/ready báo not_ready và mọi lượt hỏi đáp bị lỗi kết nối.',
    recommended: 'http://127.0.0.1:11434 khi Ollama chạy cùng máy chủ VM.',
  },
  retrieval_mode: {
    title: 'Chế độ truy xuất mặc định',
    meaning: 'Quyết định chiến lược tìm kiếm đoạn văn bản trong kho tri thức BDU.',
    impact: 'Hybrid kết hợp cả từ khóa BM25, vector BGE-M3 và Reranker cho độ chính xác cao nhất; BM25 nhanh hơn nhưng không hiểu đồng nghĩa ngữ nghĩa.',
    recommended: 'hybrid (chuẩn mặc định Hybrid Retrieval v1.0).',
  },
  max_concurrency: {
    title: 'Luồng GPU song song tối đa',
    meaning: 'Giới hạn số lượt truy xuất/sinh LLM được phép chạy đồng thời qua GpuJobScheduler.',
    impact: 'Tăng lên >1 trên 1 GPU L4 24GB dễ gây tranh chấp VRAM, chậm đồng loạt hoặc lỗi OOM.',
    recommended: '1 trên GPU L4 đơn (các yêu cầu dư sẽ tự động xếp hàng tuần tự).',
  },
  num_ctx: {
    title: 'Cửa sổ ngữ cảnh (num_ctx)',
    meaning: 'Tổng số token tối đa (system prompt + ngữ cảnh nguồn + câu hỏi + đầu ra) cho mỗi lần gọi Ollama.',
    impact: 'Quá nhỏ dễ bị cắt đoạn nguồn; tăng quá cao làm tốn nhiều VRAM KV-cache và chậm hơn.',
    recommended: '8192 token.',
  },
  num_predict: {
    title: 'Độ dài trả lời (num_predict / max)',
    meaning: 'Giới hạn token sinh tối đa ở lượt chính (trái) và trần cho phép khi chạy sửa lỗi có biên (phải).',
    impact: 'Đặt quá thấp khiến JSON câu trả lời dài hoặc bảng so sánh bị cắt giữa chừng (done_reason=length).',
    recommended: '1500 / 2400 token (phải luôn lớn hơn hoặc bằng trái).',
  },
  max_context_chars: {
    title: 'Giới hạn ký tự Context nạp LLM',
    meaning: 'Ngân sách ký tự tối đa từ SourceContextIndex/prepare_context() đóng gói đưa vào prompt Ollama.',
    impact: 'Tăng lên giúp giữ thêm đoạn nguồn phụ nhưng dễ làm phình số token đọc đầu vào và tăng độ trễ.',
    recommended: '10000 ký tự.',
  },
  embed_rerank_device: {
    title: 'Thiết bị Embed / Rerank',
    meaning: 'Nơi chạy mô hình BGE-M3 embedding cho câu hỏi (trái) và Cross-Encoder Reranker (phải).',
    impact: 'Giữ Embed trên CPU giúp nhường VRAM GPU L4 cho Ollama và Reranker CUDA chạy nhanh nhất.',
    recommended: 'Embed: CPU · Rerank: CUDA.',
  },
  temperature_rag: {
    title: 'Nhiệt độ luồng RAG (temperature_rag)',
    meaning: 'Mức độ ngẫu nhiên khi LLM tổng hợp câu trả lời tra cứu tài liệu BDU.',
    impact: 'Giá trị 0.0 cho đầu ra ổn định, bám sát nguyên văn và schema JSON nhất; tăng cao dễ sáng tạo ngoài nguồn.',
    recommended: '0.0 (dải cho phép 0.0 – 1.0).',
  },
  temperature_social: {
    title: 'Nhiệt độ giao tiếp xã giao (temperature_social)',
    meaning: 'Mức độ linh hoạt từ ngữ cho các lượt trò chuyện chung hoặc đối chiếu lịch sử hội thoại (`chat_answer`).',
    impact: 'Hơi lớn hơn 0 giúp câu trò chuyện tự nhiên hơn mà không ảnh hưởng luồng tra cứu quy chế RAG.',
    recommended: '0.2 (dải cho phép 0.0 – 1.0).',
  },
  presence_penalty: {
    title: 'Phạt lặp ý (presence_penalty)',
    meaning: 'Hệ số giảm khả năng model lặp lại các cụm từ hoặc câu đã xuất hiện nhiều lần khi viết.',
    impact: 'Tăng quá cao (>0.6) có thể làm model tránh nhắc lại tên ngành/con số chính xác trong bảng.',
    recommended: '0.0 (dải cho phép 0.0 – 2.0).',
  },
  keep_alive: {
    title: 'Giữ model trên VRAM (keep_alive)',
    meaning: 'Thời gian Ollama giữ weights model trên VRAM sau mỗi lượt trước khi tự giải phóng.',
    impact: 'Đặt 0 làm lần sau phải nạp lại model từ đĩa (mất thêm vài giây); quá dài chiếm VRAM lâu.',
    recommended: '10m (hoặc 30m khi lưu lượng hỏi liên tục; chấp nhận 0, -1, 5m, 10m, 30m, 1h).',
  },
  history_turns: {
    title: 'Số lượt ngữ cảnh Planner (history_turns)',
    meaning: 'Số lượt hỏi đáp gần nhất trong cùng chủ đề gửi cho dialogue_planner khi xử lý câu hỏi nối tiếp.',
    impact: 'Quá ít dễ quên năm/cơ sở vừa hỏi; quá nhiều dễ kéo ngữ cảnh cũ không liên quan vào câu mới.',
    recommended: '5 lượt (dải 1 – 10).',
  },
  output_repair: {
    title: 'Tự sửa đầu ra lỗi (output_repair)',
    meaning: 'Cho phép chạy tối đa 1 lượt sửa có biên (`rag_repair`) nếu lần 1 chạm ngưỡng token, sai JSON/evidence hoặc vi phạm Quality Guard.',
    impact: 'Bật giúp cứu các câu lỗi định dạng/thiếu trích dẫn; tắt giúp cố định đúng 1 lượt gọi LLM nhưng trả từ chối an toàn nếu lượt 1 lỗi.',
    recommended: 'Bật (khuyến nghị). Không bật quality_review.',
  },
  candidate_cap: {
    title: 'Số ứng viên Hybrid tối đa (candidate_cap)',
    meaning: 'Số lượng chunk ứng viên hàng đầu sau hòa trộn RRF được đưa qua Cross-Encoder Reranker chấm điểm lại.',
    impact: 'Tăng giúp ít sót đoạn ở top sâu nhưng tăng tuyến tính thời gian chạy Reranker.',
    recommended: '60.',
  },
  meta_candidate_cap: {
    title: 'Số ứng viên Metadata tối đa (meta_candidate_cap)',
    meaning: 'Số ứng viên bổ sung trực tiếp từ chỉ mục metadata (chủ đề, ngành học, năm, khóa, cơ sở).',
    impact: 'Giúp kéo đúng bảng học phí/thông báo năm học dù từ khóa trong câu hỏi viết tắt hoặc lệch cụm từ.',
    recommended: '50.',
  },
  expansion_weight: {
    title: 'Trọng số mở rộng truy vấn (expansion_weight)',
    meaning: 'Trọng số của các truy vấn mở rộng đồng nghĩa khi gộp điểm RRF.',
    impact: 'Quá cao có thể làm câu mở rộng lấn át từ khóa chính xác trong câu hỏi gốc.',
    recommended: '0.38.',
  },
  decomposition_weight: {
    title: 'Trọng số tách ý phức hợp (decomposition_weight)',
    meaning: 'Trọng số áp cho từng truy vấn con khi tách câu hỏi so sánh nhiều năm (tối đa 8 năm).',
    impact: 'Giúp mỗi năm được truy xuất cân bằng thay vì bị một năm nổi bật chiếm hết top kết quả.',
    recommended: '0.82.',
  },
  metadata_list_weight: {
    title: 'Trọng số danh sách Metadata (metadata_list_weight)',
    meaning: 'Trọng số tham gia RRF của danh sách ứng viên khớp metadata cấu trúc.',
    impact: 'Điều chỉnh ảnh hưởng của danh sách khớp chủ đề/năm/ngành so với BM25 và Vector search.',
    recommended: '0.85.',
  },
  rrf_k: {
    title: 'Hằng số hòa trộn RRF (rrf_k)',
    meaning: 'Tham số điều hòa k trong công thức Reciprocal Rank Fusion: 1 / (k + hạng).',
    impact: 'k nhỏ ưu tiên mạnh các kết quả đầu bảng tuyệt đối; k lớn làm phẳng chênh lệch giữa các hạng đầu.',
    recommended: '60.',
  },
  reranker_weight: {
    title: 'Trọng số Cross-Encoder Reranker (reranker_weight)',
    meaning: 'Tỷ trọng điểm BGE Reranker khi tính điểm xếp hạng cuối cùng.',
    impact: 'Reranker đọc chéo cặp (câu hỏi, đoạn văn) nên giữ trọng số chính giúp lọc nhiễu tốt nhất.',
    recommended: '0.72.',
  },
  rrf_weight: {
    title: 'Trọng số điểm RRF khi xếp hạng cuối (rrf_weight)',
    meaning: 'Tỷ trọng điểm đồng thuận RRF giữ lại trong công thức xếp hạng tổng hợp cuối cùng.',
    impact: 'Giữ lại tín hiệu đồng thuận giữa BM25 + Vector + Metadata bên cạnh điểm Reranker.',
    recommended: '0.18.',
  },
  metadata_weight: {
    title: 'Trọng số khớp Metadata văn bản (metadata_weight)',
    meaning: 'Phần thưởng điểm trực tiếp cho đoạn có metadata khớp năm, ngành học, cơ sở và loại văn bản.',
    impact: 'Đặt quá lớn có thể đẩy tài liệu cũ đúng từ khóa nhưng lệch năm lên cao.',
    recommended: '0.10.',
  },
  metadata_cache: {
    title: 'Bộ nhớ đệm Metadata (metadata_cache)',
    meaning: 'Chế độ hoặc đường dẫn tệp cache metadata chỉ mục trước để tăng tốc khởi động Retriever.',
    impact: 'Đặt auto để hệ thống tự quản lý tệp cache an toàn theo thế hệ corpus hiện hành.',
    recommended: 'auto (hoặc runtime/chunks_metadata_7521.json).',
  },
};

export default function RagTuningConfigTab({ token, askConfirm, showNotice, onPublicConfigChanged }) {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [statusInfo, setStatusInfo] = useState(null);
  const [allowedModels, setAllowedModels] = useState(FALLBACK_ALLOWED_MODELS);
  const [savedActiveModel, setSavedActiveModel] = useState('qwen3.8:27b');
  const [pendingMigration, setPendingMigration] = useState('');
  const [form, setForm] = useState(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [cfgRes, sysRes] = await Promise.all([
        adminApi.getConfig(token),
        adminApi.getSystemStatus(token, false),
      ]);
      const nextCfg = cfgRes.config || {};
      setForm(nextCfg);
      setStatusInfo(sysRes);
      const mergedAllowed = sysRes?.allowed_models || cfgRes?.allowed_models || FALLBACK_ALLOWED_MODELS;
      setAllowedModels(mergedAllowed);
      setSavedActiveModel(nextCfg.model || cfgRes?.default_model || 'qwen3.8:27b');
      setPendingMigration(sysRes?.pending_model_migration || cfgRes?.pending_model_migration || '');
    } catch (err) {
      showNotice?.('error', err.message || 'Không tải được cấu hình lõi RAG.');
    } finally {
      setLoading(false);
    }
  }, [token, showNotice]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleSave = () => {
    if (!form) return;
    const selectedSpec = allowedModels.find((m) => m.tag === form.model);
    if (!form.mock_mode && selectedSpec && selectedSpec.installed === false) {
      showNotice(
        'error',
        `Model "${selectedSpec.tag}" chưa được cài trên Ollama. Hãy chạy trên máy chủ: ${selectedSpec.pull_command}`
      );
      return;
    }
    askConfirm({
      title: 'Lưu thông số LLM & Hybrid Retrieval v1.0',
      message:
        'Các tham số mới sẽ áp dụng ngay vào bộ nhớ vận hành (và tự nạp lại Retriever nếu thay đổi trọng số tìm kiếm). Tiếp tục?',
      confirmLabel: 'Lưu & Áp dụng',
      onConfirm: async () => {
        setSaving(true);
        try {
          const payload = {
            model: form.model,
            ollama_url: form.ollama_url,
            num_ctx: Number(form.num_ctx),
            num_predict: Number(form.num_predict),
            num_predict_max: Number(form.num_predict_max),
            max_context_chars: Number(form.max_context_chars),
            temperature_rag: Number(form.temperature_rag ?? 0.0),
            temperature_social: Number(form.temperature_social ?? 0.2),
            presence_penalty: Number(form.presence_penalty ?? 0.0),
            keep_alive: String(form.keep_alive ?? '10m').trim() || '10m',
            output_repair: form.output_repair !== false,
            history_turns: Number(form.history_turns ?? 5),
            embed_device: form.embed_device,
            rerank_device: form.rerank_device,
            mock_mode: Boolean(form.mock_mode),
            max_concurrency: Number(form.max_concurrency),
            retrieval_mode: form.retrieval_mode,
            candidate_cap: Number(form.candidate_cap),
            meta_candidate_cap: Number(form.meta_candidate_cap),
            expansion_weight: Number(form.expansion_weight),
            decomposition_weight: Number(form.decomposition_weight),
            metadata_list_weight: Number(form.metadata_list_weight),
            rrf_k: Number(form.rrf_k),
            reranker_weight: Number(form.reranker_weight),
            rrf_weight: Number(form.rrf_weight),
            metadata_weight: Number(form.metadata_weight),
            metadata_cache: form.metadata_cache,
          };
          const res = await adminApi.updateConfig(token, payload);
          const updatedCfg = res.config || form;
          setForm(updatedCfg);
          setSavedActiveModel(updatedCfg.model || form.model);
          if (Array.isArray(res.allowed_models) && res.allowed_models.length > 0) {
            setAllowedModels(res.allowed_models);
          }
          onPublicConfigChanged?.();
          showNotice(
            'success',
            res.apply_status === 'pending_apply'
              ? `Đã lưu cấu hình (rev #${res.config_revision}); model/tham số mới sẽ áp dụng ở lượt hỏi tiếp theo sau khi lượt đang chạy kết thúc.`
              : `Đã lưu & áp dụng cấu hình RAG (rev #${res.config_revision}).`
          );
          loadAll();
        } catch (err) {
          showNotice('error', err.message || 'Lưu cấu hình RAG thất bại.');
        } finally {
          setSaving(false);
        }
      },
    });
  };

  const handleResetLlm = () => {
    askConfirm({
      title: 'Khôi phục mặc định Model & Thông số LLM',
      message:
        'Đưa Model (Qwen 3.8 27B), Ollama URL, chế độ Hybrid, thiết bị, độ dài trả lời và 6 thông số LLM nâng cao về giá trị chuẩn? Trạng thái Mock Mode hiện tại vẫn được giữ nguyên.',
      confirmLabel: 'Khôi phục mặc định',
      tone: 'warning',
      onConfirm: async () => {
        setSaving(true);
        try {
          const res = await adminApi.resetLlmDefaults(token);
          const updatedCfg = res.config || form;
          setForm(updatedCfg);
          setSavedActiveModel(updatedCfg.model || 'qwen3.8:27b');
          if (Array.isArray(res.allowed_models) && res.allowed_models.length > 0) {
            setAllowedModels(res.allowed_models);
          }
          onPublicConfigChanged?.();
          showNotice(
            'success',
            res.apply_status === 'pending_apply'
              ? 'Đã khôi phục mặc định Model & LLM (sẽ áp dụng ở lượt tiếp theo).'
              : 'Đã khôi phục toàn bộ thông số Model & LLM về mặc định chuẩn!'
          );
          loadAll();
        } catch (err) {
          showNotice('error', err.message || 'Khôi phục mặc định LLM thất bại.');
        } finally {
          setSaving(false);
        }
      },
    });
  };

  const handleReset7521 = () => {
    askConfirm({
      title: 'Khôi phục 10 thông số Hybrid Retrieval v1.0 mặc định',
      message: 'Đưa toàn bộ trọng số xếp hạng, RRF và candidate_cap về bộ chuẩn ban đầu?',
      confirmLabel: 'Khôi phục chuẩn',
      tone: 'warning',
      onConfirm: async () => {
        try {
          const res = await adminApi.resetRetrievalDefaults(token);
          setForm(res.config || form);
          showNotice(
            'success',
            res.apply_status === 'pending_apply'
              ? 'Đã khôi phục 10 tham số Hybrid Retrieval v1.0 (sẽ áp dụng ở lượt tiếp theo).'
              : 'Đã khôi phục 10 tham số Hybrid Retrieval v1.0 về mặc định.'
          );
        } catch (err) {
          showNotice('error', err.message || 'Khôi phục thất bại.');
        }
      },
    });
  };

  const handleReloadRetriever = () => {
    askConfirm({
      title: 'Nạp lại chỉ mục Retriever trong RAM',
      message: 'Giải phóng bộ nhớ đệm Retriever để đọc lại chunks/vectors mới nhất từ đĩa?',
      confirmLabel: 'Nạp lại ngay',
      onConfirm: async () => {
        try {
          const res = await adminApi.reloadRetriever(token);
          showNotice('success', res.message || 'Đã làm mới bộ nhớ đệm Retriever thành công.');
        } catch (err) {
          showNotice('error', err.message || 'Không thể nạp lại Retriever.');
        }
      },
    });
  };

  if (loading || !form) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500 dark:border-slate-800 dark:bg-slate-900">
        Đang tải thông số hệ thống RAG...
      </div>
    );
  }

  const ollamaOk = statusInfo?.ollama?.available;
  const ollamaModels = statusInfo?.ollama?.models || [];
  const selectedModelMeta = allowedModels.find((m) => m.tag === form.model);
  const activeModelMeta = allowedModels.find((m) => m.tag === savedActiveModel);
  const activeNotInstalledInReal =
    !form.mock_mode && (statusInfo?.runtime?.model_installed === false || activeModelMeta?.installed === false);

  return (
    <div className="space-y-6">
      {/* 1. Tình trạng kết nối Ollama & Chế độ Mock */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <Cpu className="h-5 w-5 text-bdu-600" />
            <div>
              <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                Kết nối Model & Môi trường thực thi GPU/CPU
              </h3>
              <div className="mt-0.5 flex flex-wrap items-center gap-2 text-xs">
                {ollamaOk ? (
                  <span className="inline-flex items-center gap-1 text-emerald-600 dark:text-emerald-400 font-medium">
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Ollama đang hoạt động ({ollamaModels.length} model)
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 text-amber-600 dark:text-amber-400 font-medium">
                    <AlertTriangle className="h-3.5 w-3.5" />
                    Chưa kết nối được Ollama ({statusInfo?.ollama?.error || 'Offline'})
                  </span>
                )}
                <span className="text-slate-400">
                  · Đang xử lý: {statusInfo?.runtime?.active_requests || 0}/
                  {form.max_concurrency || 1} (Đợi: {statusInfo?.runtime?.queued_requests || 0})
                </span>
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={loadAll}
              className="inline-flex items-center gap-1 rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Kiểm tra lại
            </button>
            <button
              type="button"
              disabled={saving}
              onClick={handleResetLlm}
              className="inline-flex items-center gap-1 rounded-xl border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-800 hover:bg-amber-100 disabled:opacity-60 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300 transition"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Khôi phục mặc định
            </button>
            <button
              type="button"
              disabled={saving}
              onClick={handleSave}
              className="inline-flex items-center gap-1.5 rounded-xl bdu-gradient px-4 py-1.5 text-xs font-semibold text-white shadow-sm hover:opacity-95 transition"
            >
              <Save className="h-3.5 w-3.5" />
              Lưu toàn bộ
            </button>
          </div>
        </div>

        {/* Chế độ Mock Mode cho máy không có GPU */}
        <label className="flex items-center justify-between rounded-xl border border-amber-200 bg-amber-50/70 px-4 py-2.5 text-xs cursor-pointer dark:border-amber-900 dark:bg-amber-950/30">
          <div>
            <div className="flex items-center gap-1.5 font-bold text-amber-900 dark:text-amber-200">
              <span>Chế độ xem trước giao diện (BDU_MOCK_MODE)</span>
              <ParamHelpPopover {...PARAM_HELP.mock_mode} />
            </div>
            <div className="text-amber-700/90 dark:text-amber-300/80">
              Bật để test giao diện trên laptop không cài Ollama/GPU; tắt trên máy chủ có GPU thật.
            </div>
          </div>
          <input
            type="checkbox"
            checked={Boolean(form.mock_mode)}
            onChange={(e) => setForm({ ...form, mock_mode: e.target.checked })}
            className="h-4 w-4 rounded border-amber-400 text-bdu-600"
          />
        </label>

        {/* Thông số Ollama & Phần cứng */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
          <div>
            <label className="flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-300 mb-1">
              <span>Model Ollama chính thức</span>
              <ParamHelpPopover {...PARAM_HELP.model} />
            </label>
            <select
              value={form.model || 'qwen3.8:27b'}
              onChange={(e) => setForm({ ...form, model: e.target.value })}
              className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 font-medium dark:border-slate-700 dark:bg-slate-800"
            >
              {allowedModels.map((m) => {
                const isNotInstalledReal = !form.mock_mode && m.installed === false;
                const isCurrentVal = m.tag === form.model;
                return (
                  <option
                    key={m.tag}
                    value={m.tag}
                    disabled={isNotInstalledReal && !isCurrentVal}
                  >
                    {m.display_name}
                    {m.is_default ? ' · Mặc định' : ''}
                    {m.tag === savedActiveModel ? ' (Đang hoạt động)' : ''}
                    {isNotInstalledReal ? ' [Chưa cài]' : ''}
                  </option>
                );
              })}
            </select>
            <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-500 dark:text-slate-400">
              <span className="font-mono">{form.model}</span>
              {selectedModelMeta && (
                <span>
                  · think:{' '}
                  <code className="font-mono font-semibold">
                    {selectedModelMeta.think === false ? 'false' : `"${selectedModelMeta.think}"`}
                  </code>
                </span>
              )}
            </div>
          </div>

          <div>
            <label className="flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-300 mb-1">
              <span>Ollama URL</span>
              <ParamHelpPopover {...PARAM_HELP.ollama_url} />
            </label>
            <input
              type="text"
              value={form.ollama_url || ''}
              onChange={(e) => setForm({ ...form, ollama_url: e.target.value })}
              className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-800"
            />
          </div>

          <div>
            <label className="flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-300 mb-1">
              <span>Chế độ truy xuất mặc định</span>
              <ParamHelpPopover {...PARAM_HELP.retrieval_mode} />
            </label>
            <select
              value={form.retrieval_mode || 'hybrid'}
              onChange={(e) => setForm({ ...form, retrieval_mode: e.target.value })}
              className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="hybrid">Hybrid (BM25 + Vector + Rerank)</option>
              <option value="bm25">Chỉ BM25 (Từ khóa)</option>
              <option value="vector">Chỉ Vector (Ngữ nghĩa BGE-M3)</option>
            </select>
          </div>

          <div>
            <label className="flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-300 mb-1">
              <span>Luồng GPU song song tối đa</span>
              <ParamHelpPopover {...PARAM_HELP.max_concurrency} align="right" />
            </label>
            <input
              type="number"
              min={1}
              max={16}
              value={form.max_concurrency || 1}
              onChange={(e) => setForm({ ...form, max_concurrency: Number(e.target.value) })}
              className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 dark:border-slate-700 dark:bg-slate-800"
            />
          </div>

          <div>
            <label className="flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-300 mb-1">
              <span>Ngữ cảnh num_ctx</span>
              <ParamHelpPopover {...PARAM_HELP.num_ctx} />
            </label>
            <input
              type="number"
              min={1024}
              max={65536}
              step={512}
              value={form.num_ctx || 8192}
              onChange={(e) => setForm({ ...form, num_ctx: Number(e.target.value) })}
              className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 dark:border-slate-700 dark:bg-slate-800"
            />
          </div>

          <div>
            <label className="flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-300 mb-1">
              <span>Độ dài trả lời (num_predict / max)</span>
              <ParamHelpPopover {...PARAM_HELP.num_predict} />
            </label>
            <div className="flex gap-2">
              <input
                type="number"
                min={256}
                max={8192}
                value={form.num_predict || 1500}
                onChange={(e) => setForm({ ...form, num_predict: Number(e.target.value) })}
                className="w-1/2 rounded-xl border border-slate-300 bg-slate-50 px-2.5 py-2 dark:border-slate-700 dark:bg-slate-800"
              />
              <input
                type="number"
                min={256}
                max={12000}
                value={form.num_predict_max || 2400}
                onChange={(e) => setForm({ ...form, num_predict_max: Number(e.target.value) })}
                className="w-1/2 rounded-xl border border-slate-300 bg-slate-50 px-2.5 py-2 dark:border-slate-700 dark:bg-slate-800"
              />
            </div>
          </div>

          <div>
            <label className="flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-300 mb-1">
              <span>Giới hạn ký tự Context nạp LLM</span>
              <ParamHelpPopover {...PARAM_HELP.max_context_chars} />
            </label>
            <input
              type="number"
              min={2000}
              max={40000}
              step={500}
              value={form.max_context_chars || 10000}
              onChange={(e) => setForm({ ...form, max_context_chars: Number(e.target.value) })}
              className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 dark:border-slate-700 dark:bg-slate-800"
            />
          </div>

          <div>
            <label className="flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-300 mb-1">
              <span>Thiết bị Embed / Rerank</span>
              <ParamHelpPopover {...PARAM_HELP.embed_rerank_device} align="right" />
            </label>
            <div className="flex gap-2">
              <select
                value={form.embed_device || 'cpu'}
                onChange={(e) => setForm({ ...form, embed_device: e.target.value })}
                className="w-1/2 rounded-xl border border-slate-300 bg-slate-50 px-2 py-2 dark:border-slate-700 dark:bg-slate-800"
              >
                <option value="cuda">Embed: CUDA</option>
                <option value="cpu">Embed: CPU</option>
              </select>
              <select
                value={form.rerank_device || 'cuda'}
                onChange={(e) => setForm({ ...form, rerank_device: e.target.value })}
                className="w-1/2 rounded-xl border border-slate-300 bg-slate-50 px-2 py-2 dark:border-slate-700 dark:bg-slate-800"
              >
                <option value="cuda">Rerank: CUDA</option>
                <option value="cpu">Rerank: CPU</option>
              </select>
            </div>
          </div>

          {/* 6 Thông số LLM nâng cao */}
          <div>
            <label className="flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-300 mb-1">
              <span>Nhiệt độ RAG (temperature_rag)</span>
              <ParamHelpPopover {...PARAM_HELP.temperature_rag} />
            </label>
            <input
              type="number"
              min={0}
              max={1}
              step={0.05}
              value={form.temperature_rag ?? 0.0}
              onChange={(e) => setForm({ ...form, temperature_rag: Number(e.target.value) })}
              className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-800"
            />
          </div>

          <div>
            <label className="flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-300 mb-1">
              <span>Nhiệt độ xã giao (temperature_social)</span>
              <ParamHelpPopover {...PARAM_HELP.temperature_social} />
            </label>
            <input
              type="number"
              min={0}
              max={1}
              step={0.05}
              value={form.temperature_social ?? 0.2}
              onChange={(e) => setForm({ ...form, temperature_social: Number(e.target.value) })}
              className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-800"
            />
          </div>

          <div>
            <label className="flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-300 mb-1">
              <span>Phạt lặp ý (presence_penalty)</span>
              <ParamHelpPopover {...PARAM_HELP.presence_penalty} />
            </label>
            <input
              type="number"
              min={0}
              max={2}
              step={0.1}
              value={form.presence_penalty ?? 0.0}
              onChange={(e) => setForm({ ...form, presence_penalty: Number(e.target.value) })}
              className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-800"
            />
          </div>

          <div>
            <label className="flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-300 mb-1">
              <span>Giữ VRAM Ollama (keep_alive)</span>
              <ParamHelpPopover {...PARAM_HELP.keep_alive} align="right" />
            </label>
            <input
              type="text"
              list="bdu-keep-alive-presets"
              value={form.keep_alive ?? '10m'}
              onChange={(e) => setForm({ ...form, keep_alive: e.target.value })}
              placeholder="vd: 10m"
              className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-800"
            />
            <datalist id="bdu-keep-alive-presets">
              <option value="0" />
              <option value="5m" />
              <option value="10m" />
              <option value="30m" />
              <option value="1h" />
            </datalist>
          </div>

          <div>
            <label className="flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-300 mb-1">
              <span>Lượt nhớ Planner (history_turns)</span>
              <ParamHelpPopover {...PARAM_HELP.history_turns} />
            </label>
            <input
              type="number"
              min={1}
              max={10}
              step={1}
              value={form.history_turns ?? 5}
              onChange={(e) => setForm({ ...form, history_turns: Number(e.target.value) })}
              className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-800"
            />
          </div>

          <div className="sm:col-span-2 lg:col-span-3 flex items-center justify-between rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2.5 dark:border-slate-700 dark:bg-slate-800/60">
            <div className="pr-3">
              <div className="flex items-center gap-1.5 font-semibold text-slate-800 dark:text-slate-200">
                <span>Tự sửa đầu ra lỗi có biên (output_repair)</span>
                <ParamHelpPopover {...PARAM_HELP.output_repair} />
              </div>
              <div className="text-[11px] text-slate-500 dark:text-slate-400">
                Tự chạy tối đa 1 lượt sửa nếu lượt 1 lỗi JSON/schema/evidence hoặc chạm ngưỡng token (không phải quality_review).
              </div>
            </div>
            <label className="inline-flex items-center gap-2 cursor-pointer shrink-0">
              <input
                type="checkbox"
                checked={form.output_repair !== false}
                onChange={(e) => setForm({ ...form, output_repair: e.target.checked })}
                className="h-4 w-4 rounded border-slate-300 text-bdu-600 focus:ring-bdu-500"
              />
              <span className="font-semibold text-slate-700 dark:text-slate-200">
                {form.output_repair !== false ? 'Đang bật' : 'Đã tắt'}
              </span>
            </label>
          </div>
        </div>

        {/* Trạng thái 2 model chính thức & lệnh pull nếu thiếu */}
        <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 space-y-2.5 text-xs dark:border-slate-800 dark:bg-slate-800/40">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-bold text-slate-800 dark:text-slate-200">
              Danh mục 2 model chính thức (Qwen 3.8 27B mặc định · Đang hoạt động:{' '}
              <code className="font-mono text-bdu-700 dark:text-bdu-300">{savedActiveModel}</code>)
            </span>
            <span className="text-[11px] text-slate-500 dark:text-slate-400">
              {form.mock_mode
                ? 'Mock Mode: cho phép chuyển thử 2 model không cần GPU (chưa xác nhận model thật)'
                : 'Chế độ chạy thật: kiểm tra trực tiếp qua Ollama /api/tags'}
            </span>
          </div>

          {(pendingMigration || activeNotInstalledInReal) && (
            <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-800 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span>
                {pendingMigration ||
                  `Model đang hoạt động (${savedActiveModel}) chưa sẵn sàng trên Ollama. Chạy lệnh trên máy chủ: ${
                    activeModelMeta?.pull_command || `ollama pull ${savedActiveModel}`
                  }`}
              </span>
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
            {allowedModels.map((m) => {
              const isCurrentActive = m.tag === savedActiveModel;
              const isInstalledReal = ollamaOk ? m.installed === true : false;
              return (
                <div
                  key={m.tag}
                  className={`rounded-xl border p-2.5 transition ${
                    isCurrentActive
                      ? 'border-bdu-400 bg-bdu-50/60 dark:border-bdu-700 dark:bg-bdu-950/30'
                      : 'border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900'
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-1.5">
                    <span className="font-bold text-slate-800 dark:text-slate-100">
                      {m.order}. {m.display_name}
                    </span>
                    <div className="flex flex-wrap items-center gap-1">
                      {m.is_default && (
                        <span className="rounded-md bg-slate-200 px-1.5 py-0.5 text-[10px] font-bold text-slate-700 dark:bg-slate-700 dark:text-slate-200">
                          Mặc định
                        </span>
                      )}
                      {isCurrentActive && (
                        <span className="rounded-md bdu-gradient px-1.5 py-0.5 text-[10px] font-bold text-white">
                          Đang hoạt động
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="mt-1 font-mono text-[11px] text-slate-500 dark:text-slate-400">
                    {m.tag} · think={m.think === false ? 'false' : `"${m.think}"`}
                  </div>
                  <div className="mt-1 flex flex-wrap items-center justify-between gap-1 text-[11px]">
                    <span className="text-slate-500 dark:text-slate-400">{m.role}</span>
                    {form.mock_mode ? (
                      <span className="text-amber-600 dark:text-amber-400">Chế độ mô phỏng (chưa kiểm tra Ollama thật)</span>
                    ) : ollamaOk ? (
                      isInstalledReal ? (
                        <span className="font-semibold text-emerald-600 dark:text-emerald-400">
                          Đã cài trên Ollama
                        </span>
                      ) : (
                        <span className="font-semibold text-amber-600 dark:text-amber-400">
                          Chưa cài
                        </span>
                      )
                    ) : (
                      <span className="text-slate-400">Chưa rõ (/api/tags offline)</span>
                    )}
                  </div>
                  {!isInstalledReal && !form.mock_mode && (
                    <div className="mt-1.5 rounded bg-slate-100 px-2 py-1 font-mono text-[10px] text-slate-700 dark:bg-slate-800 dark:text-slate-300 select-all">
                      {m.pull_command}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* 2. Tinh chỉnh 10 tham số Hybrid Retrieval v1.0 */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
              <Sliders className="h-4 w-4 text-bdu-600" />
              10 Tham số thuật toán Hybrid Retrieval v1.0
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">
              Cân chỉnh trực tiếp các biến `BDU_R7521_*` trong lõi tìm kiếm lai.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleReloadRetriever}
              className="inline-flex items-center gap-1 rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Nạp lại Retriever
            </button>
            <button
              type="button"
              onClick={handleReset7521}
              className="inline-flex items-center gap-1 rounded-xl border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-800 hover:bg-amber-100 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Khôi phục chuẩn
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {RETRIEVAL_7521_CONTROLS.map((ctrl, idx) => (
            <div
              key={ctrl.key}
              className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-800/50"
            >
              <div className="flex items-center justify-between gap-2 text-xs mb-2">
                <div className="flex items-center gap-1.5 min-w-0">
                  <span className="font-semibold text-slate-700 dark:text-slate-200 truncate" title={ctrl.label}>
                    {ctrl.label}
                  </span>
                  {PARAM_HELP[ctrl.key] && (
                    <ParamHelpPopover
                      {...PARAM_HELP[ctrl.key]}
                      align={idx % 3 === 2 ? 'right' : 'left'}
                    />
                  )}
                </div>
                <span className="shrink-0 rounded bg-white px-2 py-0.5 font-mono font-bold text-bdu-700 shadow-sm dark:bg-slate-900 dark:text-bdu-300">
                  {form[ctrl.key]}
                </span>
              </div>
              <input
                type="range"
                min={ctrl.min}
                max={ctrl.max}
                step={ctrl.step}
                value={Number(form[ctrl.key] ?? ctrl.min)}
                onChange={(e) => setForm({ ...form, [ctrl.key]: Number(e.target.value) })}
                className="w-full accent-bdu-600 cursor-pointer"
              />
            </div>
          ))}

          {/* Tham số thứ 10: đường dẫn metadata_cache */}
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-800/50 text-xs">
            <label className="flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-200 mb-1.5">
              <span>Bộ nhớ đệm Metadata (metadata_cache)</span>
              <ParamHelpPopover {...PARAM_HELP.metadata_cache} />
            </label>
            <input
              type="text"
              value={form.metadata_cache || 'runtime/chunks_metadata_7521.json'}
              onChange={(e) => setForm({ ...form, metadata_cache: e.target.value })}
              className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono dark:border-slate-700 dark:bg-slate-900"
            />
          </div>
        </div>
      </section>
    </div>
  );
}
