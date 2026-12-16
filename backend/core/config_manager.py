"""
Tệp: backend/core/config_manager.py
Phân hệ: Hạ tầng Backend — Quản lý Cấu hình bất biến theo lượt (Biện pháp 6.4)
Mục đích:
    - Phân nhóm rõ ràng mọi tham số cấu hình (`per_turn`, `rebuild_retriever`, `capacity`, `ui_only`).
    - Sinh `RuntimeConfigSnapshot` bất biến gắn `revision`, `retriever_fingerprint`,
      `corpus_generation` và `prompt_versions` cho mỗi lượt hỏi đáp.
    - Che thông tin nhạy cảm trước khi ghi vào nhật ký kiểm toán.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from dataclasses import dataclass
from typing import Any, Dict, FrozenSet, Optional

from backend.core.app_settings import get_settings
from backend.core.model_catalog import DEFAULT_OLLAMA_MODEL
from rag_engine import dialogue_planner, rag_pipeline

# Phân nhóm các khóa cấu hình hiển thị tại trang Admin
PER_TURN_KEYS: FrozenSet[str] = frozenset({
    "model",
    "ollama_url",
    "num_ctx",
    "num_predict",
    "num_predict_max",
    "max_context_chars",
    "temperature_rag",
    "temperature_social",
    "presence_penalty",
    "keep_alive",
    "output_repair",
    "history_turns",
    "retrieval_mode",
    "mock_mode",
    "max_message_chars",
    "max_history_turns",
})

# Mọi khóa làm thay đổi chỉ mục, trọng số Hybrid Retrieval hoặc thiết bị nạp mô hình của HybridRetriever
REBUILD_RETRIEVER_KEYS: FrozenSet[str] = frozenset({
    "candidate_cap",
    "meta_candidate_cap",
    "expansion_weight",
    "decomposition_weight",
    "metadata_list_weight",
    "rrf_k",
    "reranker_weight",
    "rrf_weight",
    "metadata_weight",
    "metadata_cache",
    "embed_device",
    "rerank_device",
})

CAPACITY_KEYS: FrozenSet[str] = frozenset({"max_concurrency"})

UI_ONLY_KEYS: FrozenSet[str] = frozenset({
    "chatbot_title",
    "bot_avatar_url",
    "welcome_notice",
    "announcement_banner",
    "announcement_enabled",
    "allow_guest_chat",
    "allow_registration",
    "allow_google_login",
    "show_starter_prompts",
    "quick_links",
})

CONFIG_GROUPS_METADATA: Dict[str, Any] = {
    "per_turn": sorted(PER_TURN_KEYS),
    "rebuild_retriever": sorted(REBUILD_RETRIEVER_KEYS),
    "capacity": sorted(CAPACITY_KEYS),
    "ui_only": sorted(UI_ONLY_KEYS),
    "policy": "snapshot_at_job_start",
}

_SENSITIVE_AUDIT_TOKENS = ("token", "secret", "password", "api_key", "passwd")


def sanitize_for_audit(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Che giấu giá trị nhạy cảm trước khi lưu `admin_audit_logs`."""
    cleaned: Dict[str, Any] = {}
    for k, v in (payload or {}).items():
        low = str(k).lower()
        if any(tok in low for tok in _SENSITIVE_AUDIT_TOKENS):
            cleaned[k] = "***"
        else:
            cleaned[k] = v
    return cleaned


def compute_retriever_fingerprint(cfg: Dict[str, Any], corpus_generation: str) -> str:
    """Tính dấu vân tay cấu hình cho cache HybridRetriever."""
    payload = {k: cfg.get(k) for k in sorted(REBUILD_RETRIEVER_KEYS)}
    payload["corpus_generation"] = corpus_generation or "base_v750"
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class RuntimeConfigSnapshot:
    """Bản chụp bất biến của toàn bộ cấu hình & prompt áp dụng cho một lượt xử lý."""

    revision: int
    reload_nonce: int
    values: Dict[str, Any]
    rag_system_prompt: str
    rag_system_prompt_version: int
    dialogue_planner_prompt: str
    dialogue_planner_version: int
    corpus_version_tag: str
    corpus_generation: str
    retriever_fingerprint: str

    def get(self, key: str, default: Any = None) -> Any:
        return self.values.get(key, default)

    @property
    def prompt_versions(self) -> Dict[str, int]:
        return {
            "rag_system_prompt": self.rag_system_prompt_version,
            "dialogue_planner": self.dialogue_planner_version,
        }


class ConfigManager:
    """Quản lý `revision` cấu hình đơn điệu và đồng bộ biến môi trường tại ranh giới job."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._revision = 1
        self._reload_nonce = 0

    @property
    def revision(self) -> int:
        with self._lock:
            return self._revision

    @property
    def reload_nonce(self) -> int:
        with self._lock:
            return self._reload_nonce

    def bump_revision(self, *, bump_reload_nonce: bool = False) -> int:
        """Tăng số phiên bản cấu hình (và nonce nạp lại Retriever nếu có)."""
        with self._lock:
            self._revision += 1
            if bump_reload_nonce:
                self._reload_nonce += 1
            return self._revision

    def get_revision_state(self) -> tuple[int, int]:
        """Lấy cặp `(revision, reload_nonce)` hiện hành để phục vụ rollback nếu reload thất bại."""
        with self._lock:
            return self._revision, self._reload_nonce

    def restore_revision_state(self, revision: int, reload_nonce: int) -> None:
        """Khôi phục cặp `(revision, reload_nonce)` về trạng thái an toàn trước đó."""
        with self._lock:
            self._revision = revision
            self._reload_nonce = reload_nonce

    def build_snapshot(
        self,
        *,
        cfg: Optional[Dict[str, Any]] = None,
        corpus_generation: Optional[str] = None,
        corpus_version_tag: Optional[str] = None,
    ) -> RuntimeConfigSnapshot:
        """Dựng bản chụp bất biến tại thời điểm hiện hành từ SQLite và active manifest."""
        from backend.database.repositories.admin_repository import get_all_configs
        from backend.database.repositories.knowledge_repository import get_active_version_tag
        from backend.database.sqlite_connection import db_session

        with self._lock:
            cfg_values = dict(cfg) if cfg is not None else get_all_configs()

            # Đọc Prompt active kèm version_no để ghi trace kiểm toán
            sys_prompt = rag_pipeline.LOCAL_SYSTEM_PROMPT
            sys_ver = 1
            plan_prompt = dialogue_planner.PLANNER
            plan_ver = 1
            with db_session() as conn:
                rows = conn.execute(
                    "SELECT prompt_key, version_no, content FROM prompt_templates WHERE is_active = 1"
                ).fetchall()
                for r in rows:
                    if r["prompt_key"] == "rag_system_prompt" and r["content"]:
                        sys_prompt = r["content"]
                        sys_ver = int(r["version_no"] or 1)
                    elif r["prompt_key"] == "dialogue_planner" and r["content"]:
                        plan_prompt = r["content"]
                        plan_ver = int(r["version_no"] or 1)

            ver_tag = corpus_version_tag or get_active_version_tag()
            gen_id = corpus_generation
            if gen_id is None:
                from backend.services.corpus_snapshot_service import corpus_snapshot_service
                gen_id = corpus_snapshot_service.get_active_generation_id(ver_tag)

            fp = compute_retriever_fingerprint(cfg_values, gen_id)
            return RuntimeConfigSnapshot(
                revision=self._revision,
                reload_nonce=self._reload_nonce,
                values=cfg_values,
                rag_system_prompt=sys_prompt,
                rag_system_prompt_version=sys_ver,
                dialogue_planner_prompt=plan_prompt,
                dialogue_planner_version=plan_ver,
                corpus_version_tag=ver_tag,
                corpus_generation=gen_id,
                retriever_fingerprint=fp,
            )

    def apply_snapshot_to_process(self, snapshot: RuntimeConfigSnapshot) -> None:
        """
        Áp dụng `RuntimeConfigSnapshot` vào biến môi trường và biến module của `rag_engine`.
        Chỉ gọi ở ranh giới khởi đầu job GPU hoặc trong bước bảo trì được đồng bộ.
        """
        settings = get_settings()
        cfg = snapshot.values
        with self._lock:
            os.environ["BDU_DATA_ROOT"] = str(settings.data_root)
            os.environ["BDU_MODEL"] = str(cfg.get("model", DEFAULT_OLLAMA_MODEL))
            os.environ["BDU_DIALOGUE_OLLAMA_URL"] = str(cfg.get("ollama_url", "http://127.0.0.1:11434")).rstrip("/")
            os.environ["BDU_NUM_CTX"] = str(cfg.get("num_ctx", 8192))
            os.environ["BDU_NUM_PREDICT"] = str(cfg.get("num_predict", 1500))
            os.environ["BDU_NUM_PREDICT_MAX"] = str(cfg.get("num_predict_max", 2400))
            os.environ["BDU_MAX_CONTEXT_CHARS"] = str(cfg.get("max_context_chars", 10000))
            os.environ["BDU_RAG_TEMPERATURE"] = str(cfg.get("temperature_rag", 0.0))
            os.environ["BDU_SOCIAL_TEMPERATURE"] = str(cfg.get("temperature_social", 0.2))
            os.environ["BDU_PRESENCE_PENALTY"] = str(cfg.get("presence_penalty", 0.0))
            os.environ["BDU_RAG_KEEP_ALIVE"] = str(cfg.get("keep_alive", "10m"))
            os.environ["BDU_OUTPUT_REPAIR"] = "1" if cfg.get("output_repair", True) else "0"
            os.environ["BDU_PLANNER_HISTORY_TURNS"] = str(cfg.get("history_turns", 5))
            os.environ["BDU_QUERY_EMBED_DEVICE"] = str(cfg.get("embed_device", "cpu"))
            os.environ["BDU_EMBED_DEVICE"] = str(cfg.get("rerank_device", "cuda"))

            r7521_map = {
                "BDU_R7521_CANDIDATE_CAP": cfg.get("candidate_cap", 60),
                "BDU_R7521_META_CANDIDATE_CAP": cfg.get("meta_candidate_cap", 50),
                "BDU_R7521_EXPANSION_WEIGHT": cfg.get("expansion_weight", 0.38),
                "BDU_R7521_DECOMPOSITION_WEIGHT": cfg.get("decomposition_weight", 0.82),
                "BDU_R7521_METADATA_LIST_WEIGHT": cfg.get("metadata_list_weight", 0.85),
                "BDU_R7521_RRF_K": cfg.get("rrf_k", 60),
                "BDU_R7521_RERANKER_WEIGHT": cfg.get("reranker_weight", 0.72),
                "BDU_R7521_RRF_WEIGHT": cfg.get("rrf_weight", 0.18),
                "BDU_R7521_METADATA_WEIGHT": cfg.get("metadata_weight", 0.10),
                "BDU_R7521_METADATA_CACHE": cfg.get("metadata_cache", "auto"),
            }
            for env_key, val in r7521_map.items():
                os.environ[env_key] = str(val)

            rag_pipeline.LOCAL_SYSTEM_PROMPT = snapshot.rag_system_prompt
            dialogue_planner.PLANNER = snapshot.dialogue_planner_prompt


config_manager = ConfigManager()
