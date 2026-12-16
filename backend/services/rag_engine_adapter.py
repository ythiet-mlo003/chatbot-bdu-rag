"""
Tệp: backend/services/rag_engine_adapter.py
Phân hệ: Dịch vụ nghiệp vụ RAG (Tích hợp Biện pháp 6.3, 6.4, 6.5)
Mục đích:
    Làm cầu nối giữa FastAPI và lõi Retrieval 7.5.2.1 (`rag_engine`):
    - Điều phối mọi lượt thực thi qua `GpuJobScheduler` thống nhất (chống rò slot & cạnh tranh GPU).
    - Quản lý cache `Retriever7521` theo khóa bất biến `(mode, corpus_generation, retriever_fingerprint, reload_nonce)`.
    - Chụp & áp dụng `RuntimeConfigSnapshot` tại ranh giới job để lượt đang chạy không bị cấu hình mới ghi đè.
    - Kiểm tra kết nối Ollama, trạng thái tệp corpus/snapshot và cung cấp Mock Mode để demo UI.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.request import Request, urlopen

from backend.core.config_manager import RuntimeConfigSnapshot, config_manager
from backend.core.exceptions import ConfigurationApplyError
from backend.core.model_catalog import DEFAULT_OLLAMA_MODEL, is_allowed_model
from backend.services.corpus_snapshot_service import _base_corpus_paths, _resolve_base_corpus, corpus_snapshot_service
from backend.services.job_scheduler import GpuJobScheduler
from rag_engine import ALGORITHM_NAME, ENGINE_VERSION, HybridRetriever, run_turn
from rag_engine import rag_pipeline

logger = logging.getLogger("bdu_engine_adapter")

CacheKey = Tuple[str, str, str, int]  # (mode, corpus_generation, retriever_fingerprint, reload_nonce)


class RagEngineAdapter:
    """Bộ điều phối an toàn luồng cho các lượt truy xuất Hybrid Retrieval v1.0 và kiểm tra hệ thống."""

    def __init__(self, max_concurrency: int = 1):
        self.scheduler = GpuJobScheduler(capacity=max_concurrency)
        self._retrievers: Dict[CacheKey, HybridRetriever] = {}
        self._retriever_lock = threading.RLock()
        self._active_cache_keys: Dict[str, CacheKey] = {}
        self._last_good_snapshot: Optional[RuntimeConfigSnapshot] = None

    def update_concurrency(self, new_limit: int) -> str:
        """Cập nhật giới hạn số lượt chạy GPU song song một cách an toàn qua scheduler."""
        return self.scheduler.update_concurrency(new_limit)

    @property
    def active_requests(self) -> int:
        return self.scheduler.active_requests

    @property
    def queued_requests(self) -> int:
        return self.scheduler.queued_requests

    def is_busy(self) -> bool:
        return self.scheduler.is_busy()

    def shutdown(self, timeout: float = 10.0) -> None:
        self.scheduler.shutdown(timeout=timeout)

    def loaded_modes(self) -> List[str]:
        with self._retriever_lock:
            return sorted({k[0] for k in self._retrievers})

    def get_retriever(
        self,
        mode: str,
        snapshot: Optional[RuntimeConfigSnapshot] = None,
    ) -> HybridRetriever:
        """
        Lấy thực thể HybridRetriever đã cache theo `(mode, corpus_generation, retriever_fingerprint, reload_nonce)`.
        Thay đổi chỉ mang tính per-turn (prompt, num_ctx, model...) giữ nguyên cache cũ;
        thay đổi 10 trọng số Hybrid Retrieval, device, corpus generation hoặc reload sẽ dựng instance mới an toàn.
        """
        snap = snapshot or config_manager.build_snapshot()
        key: CacheKey = (mode, snap.corpus_generation, snap.retriever_fingerprint, snap.reload_nonce)
        with self._retriever_lock:
            existing = self._retrievers.get(key)
            if existing is not None:
                return existing

            logger.info(
                "Đang nạp bộ truy xuất %s (%s, mode=%s, gen=%s, fp=%s, rev=%s)...",
                ALGORITHM_NAME,
                ENGINE_VERSION,
                mode,
                snap.corpus_generation,
                snap.retriever_fingerprint,
                snap.revision,
            )
            spec = corpus_snapshot_service.build_corpus_spec(snap.corpus_version_tag)
            retriever = HybridRetriever(mode, corpus_spec=spec)
            self._retrievers[key] = retriever

            # Giải phóng tham chiếu cache cũ của cùng mode (không phá instance đang được lượt cũ tham chiếu)
            stale_keys = [k for k in self._retrievers if k[0] == mode and k != key]
            for sk in stale_keys:
                self._retrievers.pop(sk, None)
            self._active_cache_keys[mode] = key
            return retriever

    def reload_retriever(self, verify_reload: bool = False) -> Dict[str, Any]:
        """
        Làm mới cache Retriever: tăng `reload_nonce` để lượt tiếp theo dựng lại.
        Nếu `verify_reload=True`, chủ động nạp thử trong maintenance lock và rollback nếu thất bại.
        """
        with self._retriever_lock:
            prev_retrievers = dict(self._retrievers)
            prev_keys = dict(self._active_cache_keys)
        prev_rev, prev_nonce = config_manager.get_revision_state()

        new_rev = config_manager.bump_revision(bump_reload_nonce=True)
        snap = config_manager.build_snapshot()
        if not verify_reload:
            with self._retriever_lock:
                self._retrievers.clear()
                self._active_cache_keys.clear()
            return {"apply_status": "pending_apply" if self.scheduler.has_inflight_or_queued() else "applied", "config_revision": new_rev}

        def _do_verify_reload() -> Dict[str, Any]:
            config_manager.apply_snapshot_to_process(snap)
            mode = str(snap.get("retrieval_mode", "hybrid"))
            mock_mode = bool(snap.get("mock_mode", False))
            resolved = _resolve_base_corpus()
            try:
                can_load = resolved.bm25_ready and (mock_mode or mode == "bm25" or resolved.hybrid_ready)
                if can_load:
                    target_mode = "bm25" if mock_mode else mode
                    ret = self.get_retriever(target_mode, snapshot=snap)
                    self._last_good_snapshot = snap
                    return {
                        "apply_status": "applied",
                        "config_revision": new_rev,
                        "corpus_generation": ret.corpus_generation,
                    }
                return {"apply_status": "applied", "config_revision": new_rev}
            except Exception as exc:
                # Rollback cache + revision/nonce về trạng thái an toàn trước khi ném lỗi
                with self._retriever_lock:
                    self._retrievers = prev_retrievers
                    self._active_cache_keys = prev_keys
                config_manager.restore_revision_state(prev_rev, prev_nonce)
                raise ConfigurationApplyError(f"Nạp lại Retriever thất bại (đã rollback): {type(exc).__name__}: {exc}") from exc

        return self.scheduler.run_maintenance(_do_verify_reload)

    @staticmethod
    def build_configuration_label(mode: str, snapshot: RuntimeConfigSnapshot) -> str:
        """Tạo chuỗi mô tả cấu hình hiện hành để lưu vào nhật ký lượt hỏi đáp."""
        model_tag = str(snapshot.get("model", DEFAULT_OLLAMA_MODEL))
        text = (
            f"{ALGORITHM_NAME} ({ENGINE_VERSION}) · mode={mode} · model={model_tag} · rev={snapshot.revision} "
            f"· gen={snapshot.corpus_generation} · ctx={snapshot.get('num_ctx', 8192)}"
        )
        if mode == "hybrid":
            text += (
                f" · BGE-M3={snapshot.get('embed_device', 'cpu')} "
                f"· Reranker={snapshot.get('rerank_device', 'cuda')}"
            )
        return text

    @staticmethod
    def check_ollama(ollama_url: str) -> Dict[str, Any]:
        """Kiểm tra dịch vụ Ollama local và danh sách các model đang sẵn sàng."""
        try:
            req = Request(ollama_url.rstrip("/") + "/api/tags", headers={"Accept": "application/json"})
            with urlopen(req, timeout=3) as resp:
                if resp.status == 200:
                    payload = json.load(resp)
                    models = [
                        str(item.get("name") or item.get("model") or "")
                        for item in payload.get("models", [])
                        if item.get("name") or item.get("model")
                    ]
                    return {"available": True, "models": sorted(set(models))}
        except Exception as exc:
            return {"available": False, "models": [], "error": f"{type(exc).__name__}: {exc}"}
        return {"available": False, "models": []}

    def inspect_data_files(self, compute_hash: bool = False) -> Dict[str, Any]:
        """Kiểm tra trạng thái 3 tệp dữ liệu nền v7.5.0, snapshot hiện hành và `uploaded_chunks.jsonl` cũ."""
        def _file_info(p: Path) -> Dict[str, Any]:
            exists = p.is_file()
            size_mb = round(p.stat().st_size / (1024 * 1024), 2) if exists else 0
            sha256 = ""
            if exists and compute_hash and p.stat().st_size <= 350 * 1024 * 1024:
                h = hashlib.sha256()
                with p.open("rb") as fh:
                    for block in iter(lambda: fh.read(1024 * 1024), b""):
                        h.update(block)
                sha256 = h.hexdigest()
            return {"path": str(p), "exists": exists, "size_mb": size_mb, "sha256": sha256}

        resolved = _resolve_base_corpus()
        chunks_p, link_p, vec_p = resolved.chunks_path, resolved.link_only_path, resolved.vector_path
        manifest = corpus_snapshot_service.get_active_manifest()
        legacy = corpus_snapshot_service.inspect_legacy_uploaded_chunks()

        return {
            "engine_version": ENGINE_VERSION,
            "algorithm_name": ALGORITHM_NAME,
            "data_root": str(resolved.data_root),
            "data_layout": resolved.layout,
            "bm25_ready": resolved.bm25_ready,
            "layout_valid": resolved.hybrid_ready,
            "layout_error": resolved.error,
            "layout_warnings": list(resolved.warnings),
            "chunks_file": _file_info(chunks_p),
            "link_only_file": _file_info(link_p),
            "vector_file": _file_info(vec_p),
            "uploaded_chunks_file": _file_info(Path(legacy["path"])),
            "legacy_uploaded_chunks": legacy,
            "active_snapshot": manifest,
            "corpus_generation": corpus_snapshot_service.get_active_generation_id(),
            "loaded_modes": self.loaded_modes(),
        }

    def execute_turn(
        self,
        question: str,
        history_turns: List[Dict[str, Any]],
        snapshot: RuntimeConfigSnapshot,
        mode: Optional[str] = None,
        default_scope: Optional[str] = None,
        on_stage: Optional[Callable[[str, str], None]] = None,
    ) -> Dict[str, Any]:
        """
        Thực thi 1 lượt hỏi đáp dưới một `RuntimeConfigSnapshot` bất biến duy nhất từ đầu đến cuối lượt.
        """
        # Áp dụng cấu hình & Prompt của snapshot ngay tại ranh giới job trước khi gọi engine
        config_manager.apply_snapshot_to_process(snapshot)

        cfg = snapshot.values
        active_mode = mode if mode in {"hybrid", "bm25", "vector"} else str(cfg.get("retrieval_mode", "hybrid"))
        config_label = self.build_configuration_label(active_mode, snapshot)
        model_name = str(cfg.get("model", DEFAULT_OLLAMA_MODEL) or DEFAULT_OLLAMA_MODEL).strip()

        if bool(cfg.get("mock_mode", False)):
            turn = self._run_mock_turn(question, active_mode, default_scope, cfg, config_label, on_stage)
        elif not is_allowed_model(model_name):
            logger.error("Từ chối thực thi lượt hỏi vì model '%s' không thuộc danh sách cho phép.", model_name)
            turn = {
                "question": question,
                "answer": f"Cấu hình model '{model_name}' không hợp lệ. Vui lòng báo Quản trị viên chọn lại model chuẩn.",
                "sources": [],
                "evidence": [],
                "status": "error",
                "action": "error",
                "method": "Kiểm tra model hợp lệ",
                "query": "",
                "extra_query": None,
                "prompt_ids": [],
                "detected_topic": None,
                "detected_major": None,
                "campus_scope": default_scope,
                "duration": 0.0,
                "timing": {},
                "generation": {},
                "retrieval_trace": {"engine": ENGINE_VERSION, "mode": active_mode},
                "context_trace": {},
                "mode": active_mode,
                "model": model_name,
                "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "configuration": config_label,
                "new_topic": False,
            }
        else:
            turn = run_turn(
                question,
                history_turns,
                model_name,
                active_mode,
                config_label,
                lambda req_mode: self.get_retriever(req_mode, snapshot=snapshot),
                default_scope=default_scope,
                on_stage=on_stage,
            )
            if turn.get("status") == "error":
                turn["answer"] = (
                    "Hệ thống tạm thời gặp sự cố khi xử lý câu hỏi này. "
                    "Bạn vui lòng bấm thử lại sau vài giây nhé."
                )

        # Gắn dấu vết config revision, corpus generation & thông số LLM áp dụng vào kết quả lượt
        r_trace = dict(turn.get("retrieval_trace") or {})
        r_trace.setdefault("config_revision", snapshot.revision)
        r_trace.setdefault("corpus_generation", snapshot.corpus_generation)
        r_trace.setdefault("prompt_versions", snapshot.prompt_versions)
        r_trace.setdefault(
            "llm_params",
            {
                "model": model_name,
                "num_ctx": int(cfg.get("num_ctx", 8192)),
                "num_predict": int(cfg.get("num_predict", 1500)),
                "num_predict_max": int(cfg.get("num_predict_max", 2400)),
                "max_context_chars": int(cfg.get("max_context_chars", 10000)),
                "temperature_rag": float(cfg.get("temperature_rag", 0.0)),
                "temperature_social": float(cfg.get("temperature_social", 0.2)),
                "presence_penalty": float(cfg.get("presence_penalty", 0.0)),
                "keep_alive": str(cfg.get("keep_alive", "10m")),
                "output_repair": bool(cfg.get("output_repair", True)),
                "history_turns": int(cfg.get("history_turns", 5)),
            },
        )
        turn["retrieval_trace"] = r_trace
        return turn

    @staticmethod
    def _run_mock_turn(
        question: str,
        mode: str,
        default_scope: Optional[str],
        cfg: Dict[str, Any],
        config_label: str,
        on_stage: Optional[Callable[[str, str], None]],
    ) -> Dict[str, Any]:
        """Sinh dữ liệu mô phỏng đầy đủ để kiểm thử giao diện Chat & Admin khi chưa bật Ollama."""
        from rag_engine.reference_rules import fold

        def _emit(stage: str, msg: str) -> None:
            if on_stage:
                try:
                    on_stage(stage, msg)
                except Exception:
                    pass

        started = time.perf_counter()
        q = fold(question)
        ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
        model_name = f"{cfg.get('model', DEFAULT_OLLAMA_MODEL)} (mock)"

        _emit("planning", "Đang phân tích ngữ cảnh và ý định câu hỏi…")
        time.sleep(0.15)

        if q in {"xin chao", "chao", "chao ban", "chao bot", "hello", "hi"}:
            return {
                "question": question,
                "answer": "Chào bạn! Mình có thể giúp bạn tra thông tin BDU hoặc hỗ trợ việc học. Bạn muốn hỏi gì nhỉ?",
                "sources": [],
                "evidence": [],
                "status": "social",
                "action": "social",
                "method": "Lời chào",
                "query": "",
                "extra_query": None,
                "prompt_ids": [],
                "detected_topic": None,
                "detected_major": None,
                "campus_scope": default_scope,
                "duration": time.perf_counter() - started,
                "timing": {"Xử lý ngữ cảnh hội thoại": 0.15},
                "generation": {},
                "retrieval_trace": {"engine": ENGINE_VERSION, "mode": mode, "mock": True},
                "context_trace": {},
                "mode": mode,
                "model": model_name,
                "timestamp": ts,
                "configuration": config_label,
                "new_topic": False,
            }

        if "ban la ai" in q or "ban lam duoc gi" in q:
            from rag_engine.turn_orchestrator import capabilities, introduce

            is_cap = "lam duoc" in q
            return {
                "question": question,
                "answer": capabilities([]) if is_cap else introduce([]),
                "sources": [],
                "evidence": [],
                "status": "identity",
                "action": "identity",
                "method": "Liệt kê khả năng" if is_cap else "Giới thiệu trợ lý",
                "query": "",
                "extra_query": None,
                "prompt_ids": [],
                "detected_topic": None,
                "detected_major": None,
                "campus_scope": default_scope,
                "duration": time.perf_counter() - started,
                "timing": {"Xử lý ngữ cảnh hội thoại": 0.15},
                "generation": {},
                "retrieval_trace": {"engine": ENGINE_VERSION, "mode": mode, "mock": True},
                "context_trace": {},
                "mode": mode,
                "model": model_name,
                "timestamp": ts,
                "configuration": config_label,
                "new_topic": False,
            }

        if any(k in q for k in ("mau don", "bieu mau", "sv24", "tai mau")):
            return {
                "question": question,
                "answer": "https://daotao.bdu.edu.vn/sinh-vien/van-ban-bieu-mau-cap-nhat-nam-2024-40.html",
                "sources": [],
                "evidence": [],
                "status": "form_link",
                "action": "form_link",
                "method": "Danh mục biểu mẫu BDU",
                "query": "",
                "extra_query": None,
                "prompt_ids": [],
                "detected_topic": "forms",
                "detected_major": None,
                "campus_scope": default_scope or "co_so_chinh",
                "duration": time.perf_counter() - started,
                "timing": {"Xử lý ngữ cảnh hội thoại": 0.15},
                "generation": {},
                "retrieval_trace": {"engine": ENGINE_VERSION, "mode": mode, "mock": True},
                "context_trace": {},
                "mode": mode,
                "model": model_name,
                "timestamp": ts,
                "configuration": config_label,
                "new_topic": True,
            }

        if q in {"hoc phi", "hoc phi bao nhieu", "diem chuan", "diem chuan bao nhieu"}:
            subject = "học phí" if "hoc phi" in q else "điểm chuẩn"
            return {
                "question": question,
                "answer": f"Bạn muốn biết {subject} của ngành nào, năm nào?",
                "sources": [],
                "evidence": [],
                "status": "clarify",
                "action": "clarify",
                "method": "Thiếu phạm vi",
                "query": "",
                "extra_query": None,
                "prompt_ids": [],
                "detected_topic": "tuition" if "hoc phi" in q else "admission_score",
                "detected_major": None,
                "campus_scope": default_scope,
                "duration": time.perf_counter() - started,
                "timing": {"Xử lý ngữ cảnh hội thoại": 0.15},
                "generation": {},
                "retrieval_trace": {"engine": ENGINE_VERSION, "mode": mode, "mock": True},
                "context_trace": {},
                "mode": mode,
                "model": model_name,
                "timestamp": ts,
                "configuration": config_label,
                "new_topic": True,
            }

        _emit("analyzing", "Đang phân tích ý định và trích xuất thực thể câu hỏi…")
        time.sleep(0.14)
        _emit("retrieving", f"Đang tìm tài liệu ({mode}: BM25 + Vector + Metadata → RRF → Reranker)…")
        time.sleep(0.18)
        _emit("packing", "Đang bảo toàn bảng/điều khoản (SourceContextIndex) & đóng gói ngữ cảnh…")
        time.sleep(0.14)
        _emit("generating", f"Đang tổng hợp câu trả lời với {cfg.get('model', DEFAULT_OLLAMA_MODEL)}…")
        time.sleep(0.18)
        _emit("verifying", "Đang kiểm tra căn cứ trích dẫn & chuẩn hóa hiển thị (Quality Guard)…")
        time.sleep(0.12)

        topic = (
            "tuition" if "hoc phi" in q or "k28" in q or "khoan" in q
            else "admission_methods" if "tuyen sinh" in q or "phuong thuc" in q
            else "transcript_service" if "bang diem" in q
            else "leave_of_absence" if "bao luu" in q
            else "regulation"
        )
        major = "information_technology" if ("cntt" in q or "cong nghe thong tin" in q) else None
        mock_rrf_k = int(cfg.get("rrf_k", 60))
        mock_cand_cap = int(cfg.get("candidate_cap", 60))
        mock_meta_cap = int(cfg.get("meta_candidate_cap", 50))
        mock_rerank_w = float(cfg.get("reranker_weight", 0.72))

        if "so sanh" in q or ("ca mau" in q and "co so chinh" in q):
            cmp_ids = ["tuyensinh/2026/hp_binhduong.txt#12", "camau/2026/hp_camau.txt#8"]
            return {
                "question": question,
                "answer": (
                    "Dưới đây là bảng so sánh tham khảo giữa **Cơ sở chính Bình Dương** và **Phân hiệu Cà Mau** (dữ liệu mô phỏng):\n\n"
                    "| Hạng mục | Cơ sở chính Bình Dương | Phân hiệu Cà Mau |\n"
                    "| :--- | :--- | :--- |\n"
                    "| Hệ đào tạo | Đại học chính quy | Đại học chính quy |\n"
                    "| Biểu phí áp dụng | Theo Quyết định công bố tại Bình Dương | Theo chính sách hỗ trợ Phân hiệu Cà Mau |\n"
                    "| Lưu ý | Đối chiếu chi tiết theo từng khóa | Đối chiếu thông báo riêng tại Phân hiệu |\n\n"
                    "Bạn có thể mở 2 văn bản nguồn bên dưới hoặc bấm **Trích dẫn gốc** để kiểm tra nguyên văn."
                ),
                "sources": [
                    ("https://tuyensinh.bdu.edu.vn/hoc-phi-co-so-chinh-2026", "Thông báo học phí Cơ sở chính Bình Dương (Mẫu)"),
                    ("https://camau.bdu.edu.vn/hoc-phi-phan-hieu-2026", "Thông báo học phí Phân hiệu Cà Mau (Mẫu)"),
                ],
                "evidence": [
                    {"source": 1, "line_id": "1.1", "quote": "Học phí đại học chính quy tại Cơ sở chính Bình Dương được áp dụng theo mức công bố từng năm học cho từng ngành đào tạo."},
                    {"source": 2, "line_id": "2.1", "quote": "Phân hiệu Trường Đại học Bình Dương tại Cà Mau áp dụng mức thu riêng kèm chính sách hỗ trợ học phí cho sinh viên khu vực ĐBSCL."},
                ],
                "status": "answer",
                "action": "direct",
                "method": "So sánh hai cơ sở",
                "query": question,
                "extra_query": None,
                "prompt_ids": cmp_ids,
                "detected_topic": topic,
                "detected_major": major,
                "campus_scope": "ca_hai",
                "duration": time.perf_counter() - started,
                "timing": {"Xử lý ngữ cảnh hội thoại": 0.15, "Truy xuất": 0.32, "Embedding câu hỏi": 0.09, "Reranker": 0.16, "Ollama (gồm đọc ngữ cảnh và sinh câu trả lời)": 0.30},
                "generation": {"prompt_tokens": 1820, "output_tokens": 175, "tokens_per_second": 24.5, "rag_generation_calls": 1, "quality_review_calls": 0, "generation_retries": 0},
                "retrieval_trace": {
                    "engine": ENGINE_VERSION,
                    "mode": mode,
                    "scope": "ca_hai",
                    "fusion": "weighted_reciprocal_rank_fusion",
                    "rrf_k": mock_rrf_k,
                    "candidate_cap": mock_cand_cap,
                    "metadata_candidate_count": 12,
                    "candidate_count_before_cap": 46,
                    "candidate_count_after_cap": 18,
                    "reranker_weight": mock_rerank_w,
                    "query_plan": {"topic": topic, "major": major, "years": ["2026"], "intents": ["comparison", "campus_both"]},
                    "rankings": {
                        "bm25": [cmp_ids[0], cmp_ids[1], "tuyensinh/2025/hp_binhduong.txt#4"],
                        "vector": [cmp_ids[1], cmp_ids[0], "camau/2025/hp_camau.txt#2"] if mode != "bm25" else [],
                        "metadata": [cmp_ids[0], cmp_ids[1]],
                    },
                    "top_ranked": [
                        {"chunk_id": cmp_ids[0], "score": 0.9412, "rerank": 0.96, "rrf": 0.89},
                        {"chunk_id": cmp_ids[1], "score": 0.9185, "rerank": 0.93, "rrf": 0.86},
                    ],
                    "final_chunk_ids": cmp_ids,
                    "mock": True,
                },
                "context_trace": {
                    "scope": "ca_hai",
                    "budget_chars": cfg.get("max_context_chars", 10000),
                    "used_chars_estimate": 4200,
                    "selected_chunk_ids": cmp_ids,
                    "document_count": 2,
                },
                "mode": mode,
                "model": model_name,
                "timestamp": ts,
                "configuration": config_label,
                "new_topic": True,
            }

        if "k28" in q or "khoa 28" in q:
            k28_ids = ["tuyensinh/2025/k28_nhaphoc.txt#3", "tuyensinh/2025/k28_nhaphoc.txt#4"]
            return {
                "question": question,
                "answer": (
                    "Mình đã tìm thấy thông tin về các khoản thu đầu khóa dành cho **tân sinh viên K28**:\n\n"
                    "- **Học phí học kỳ 1**: Đóng theo số tín chỉ đăng ký của từng ngành.\n"
                    "- **Bảo hiểm y tế (BHYT)**: Thực hiện theo mức quy định hiện hành.\n"
                    "- **Lệ phí nhập học & thẻ sinh viên**: Thu theo thông báo nhập học chính thức.\n\n"
                    "**Phần chưa xác nhận đủ**: Số tài khoản ngân hàng cụ thể cho đợt thu bổ sung chưa có đầy đủ trong đoạn trích này."
                ),
                "sources": [
                    ("https://daotao.bdu.edu.vn/thong-bao-nhap-hoc-k28", "Hướng dẫn tân sinh viên K28 nộp học phí & lệ phí (Mẫu)"),
                ],
                "evidence": [
                    {"source": 1, "line_id": "1.2", "quote": "Tân sinh viên khóa 28 hoàn thành các khoản gồm học phí học kỳ I, bảo hiểm y tế bắt buộc và lệ phí làm thẻ sinh viên theo thông báo."},
                ],
                "status": "partial",
                "action": "direct",
                "method": "Truy xuất bổ sung K28",
                "query": question,
                "extra_query": question + " — hướng dẫn tân sinh viên khóa 28 nộp học phí",
                "prompt_ids": k28_ids[:1],
                "detected_topic": "tuition",
                "detected_major": major,
                "campus_scope": default_scope or "co_so_chinh",
                "duration": time.perf_counter() - started,
                "timing": {"Xử lý ngữ cảnh hội thoại": 0.15, "Truy xuất": 0.28, "Embedding câu hỏi": 0.08, "Reranker": 0.14, "Ollama (gồm đọc ngữ cảnh và sinh câu trả lời)": 0.26},
                "generation": {"prompt_tokens": 1450, "output_tokens": 140, "tokens_per_second": 26.2, "rag_generation_calls": 1, "quality_review_calls": 0, "generation_retries": 0},
                "retrieval_trace": {
                    "engine": ENGINE_VERSION,
                    "mode": mode,
                    "scope": default_scope or "co_so_chinh",
                    "fusion": "weighted_reciprocal_rank_fusion",
                    "rrf_k": mock_rrf_k,
                    "candidate_cap": mock_cand_cap,
                    "metadata_candidate_count": min(mock_meta_cap, 9),
                    "candidate_count_before_cap": 32,
                    "candidate_count_after_cap": 14,
                    "query_plan": {"topic": "tuition", "major": major, "cohorts": ["K28"], "years": ["2025"]},
                    "rankings": {"bm25": k28_ids, "vector": k28_ids if mode != "bm25" else [], "metadata": k28_ids[:1]},
                    "top_ranked": [{"chunk_id": k28_ids[0], "score": 0.9034}],
                    "final_chunk_ids": k28_ids[:1],
                    "mock": True,
                },
                "context_trace": {"budget_chars": cfg.get("max_context_chars", 10000), "used_chars_estimate": 2600, "selected_chunk_ids": k28_ids[:1], "document_count": 1},
                "mode": mode,
                "model": model_name,
                "timestamp": ts,
                "configuration": config_label,
                "new_topic": True,
            }

        if any(k in q for k in ("thoi tiet", "gia vang", "bong da", "khong co")):
            return {
                "question": question,
                "answer": "Mình chưa tìm được đoạn tài liệu đủ rõ để xác nhận thông tin bạn hỏi. Nếu bạn có tên thông báo hoặc văn bản liên quan, bạn gửi mình để mình tra tiếp nhé.",
                "sources": [],
                "evidence": [],
                "status": "refuse",
                "action": "direct",
                "method": "Từ chối do thiếu căn cứ",
                "query": question,
                "extra_query": None,
                "prompt_ids": [],
                "detected_topic": None,
                "detected_major": None,
                "campus_scope": default_scope or "co_so_chinh",
                "duration": time.perf_counter() - started,
                "timing": {"Xử lý ngữ cảnh hội thoại": 0.15, "Truy xuất": 0.22, "Ollama (gồm đọc ngữ cảnh và sinh câu trả lời)": 0.18},
                "generation": {"prompt_tokens": 980, "output_tokens": 35, "tokens_per_second": 28.0, "rag_generation_calls": 1, "quality_review_calls": 0, "generation_retries": 0},
                "retrieval_trace": {
                    "engine": ENGINE_VERSION,
                    "mode": mode,
                    "rrf_k": mock_rrf_k,
                    "candidate_cap": mock_cand_cap,
                    "candidate_count_before_cap": 4,
                    "candidate_count_after_cap": 0,
                    "query_plan": {"topic": None, "major": None, "years": []},
                    "rankings": {"bm25": [], "vector": [], "metadata": []},
                    "final_chunk_ids": [],
                    "mock": True,
                },
                "context_trace": {"budget_chars": cfg.get("max_context_chars", 10000), "used_chars_estimate": 0, "selected_chunk_ids": [], "document_count": 0},
                "mode": mode,
                "model": model_name,
                "timestamp": ts,
                "configuration": config_label,
                "new_topic": True,
            }

        scope = "ca_mau" if "ca mau" in q or default_scope == "ca_mau" else "co_so_chinh"
        scope_name = "Phân hiệu Cà Mau" if scope == "ca_mau" else "Cơ sở chính Bình Dương"
        std_ids = ["daotao/2025/so_tay_sv.txt#5", "daotao/2024/bieu_mau_sv24.txt#0"]
        return {
            "question": question,
            "answer": (
                f"Theo tài liệu công bố của Trường Đại học Bình Dương (**{scope_name}**), đây là thông tin tổng hợp cho câu hỏi của bạn:\n\n"
                "1. **Căn cứ quy định**: Sinh viên thực hiện theo quy chế đào tạo và các thông báo cập nhật mới nhất của Phòng Đào tạo / Bộ phận Một cửa.\n"
                "2. **Biểu mẫu & hồ sơ**: Chuẩn bị đơn theo danh mục biểu mẫu chuẩn (ví dụ mẫu `SV24.007` đối với thủ tục nghỉ học tạm thời / bảo lưu).\n"
                "3. **Lưu ý**: Hiện hệ thống đang chạy ở **Chế độ xem trước (Mock Mode)**. Khi tắt Mock Mode trên VM cùng dữ liệu nền và Ollama, câu trả lời được truy xuất trực tiếp từ lõi **Hybrid Retrieval v1.0** (`v1.0-stable`)."
            ),
            "sources": [
                ("https://daotao.bdu.edu.vn/quy-che-dao-tao", f"Quy chế đào tạo & thủ tục học vụ — {scope_name} (Mẫu)"),
                ("https://daotao.bdu.edu.vn/sinh-vien/van-ban-bieu-mau-cap-nhat-nam-2024-40.html", "Danh mục văn bản và biểu mẫu sinh viên BDU"),
            ],
            "evidence": [
                {"source": 1, "line_id": "1.1", "quote": "Sinh viên liên hệ Phòng Đào tạo hoặc Bộ phận Một cửa để được hướng dẫn thực hiện đúng quy trình và thời hạn thông báo."},
                {"source": 2, "line_id": "2.1", "quote": "Biểu mẫu SV24.007 áp dụng cho thủ tục xin thôi học, nghỉ học tạm thời dành cho sinh viên Trường Đại học Bình Dương."},
            ],
            "status": "answer",
            "action": "direct",
            "method": f"Truy xuất {mode} (Mock v1.0-stable)",
            "query": question,
            "extra_query": None,
            "prompt_ids": std_ids,
            "detected_topic": topic,
            "detected_major": major,
            "campus_scope": scope,
            "duration": time.perf_counter() - started,
            "timing": {
                "Xử lý ngữ cảnh hội thoại": 0.15,
                "Truy xuất": 0.30,
                "Embedding câu hỏi": 0.11,
                "Reranker": 0.21,
                "Ollama (gồm đọc ngữ cảnh và sinh câu trả lời)": 0.26,
            },
            "generation": {
                "prompt_tokens": 1340,
                "output_tokens": 128,
                "tokens_per_second": 25.4,
                "rag_generation_calls": 1,
                "quality_review_calls": 0,
                "generation_retries": 0,
            },
            "retrieval_trace": {
                "engine": ENGINE_VERSION,
                "mode": mode,
                "scope": scope,
                "fusion": "weighted_reciprocal_rank_fusion",
                "rrf_k": mock_rrf_k,
                "candidate_cap": mock_cand_cap,
                "metadata_candidate_count": min(mock_meta_cap, 15),
                "candidate_count_before_cap": 42,
                "candidate_count_after_cap": 16,
                "reranker_weight": mock_rerank_w,
                "query_plan": {"topic": topic, "major": major, "years": ["2025", "2026"]},
                "rankings": {
                    "bm25": [std_ids[0], std_ids[1], "daotao/2025/so_tay_sv.txt#6"],
                    "vector": [std_ids[1], std_ids[0], "daotao/2024/quy_che.txt#12"] if mode != "bm25" else [],
                    "metadata": [std_ids[0], std_ids[1]],
                },
                "top_ranked": [
                    {"chunk_id": std_ids[0], "score": 0.9325, "rerank": 0.95, "rrf": 0.87},
                    {"chunk_id": std_ids[1], "score": 0.8840, "rerank": 0.90, "rrf": 0.81},
                ],
                "final_chunk_ids": std_ids,
                "mock": True,
            },
            "context_trace": {
                "scope": scope,
                "budget_chars": cfg.get("max_context_chars", 10000),
                "used_chars_estimate": 3120,
                "selected_chunk_ids": std_ids,
                "document_count": 2,
            },
            "mode": mode,
            "model": model_name,
            "timestamp": ts,
            "configuration": config_label,
            "new_topic": True,
        }


engine_adapter = RagEngineAdapter()
