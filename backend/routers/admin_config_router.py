"""
Tệp: backend/routers/admin_config_router.py
Phân hệ: Quản trị Admin — Cấu hình RAG, Tùy biến UI, Prompt Versioning & Starter Prompts (Biện pháp 6.4)
Mục đích:
    Cung cấp API cho phép Admin chỉnh nóng 10 trọng số Hybrid Retrieval v1.0, thông số Ollama,
    tùy biến giao diện, quản lý phiên bản Prompt và trả rõ trạng thái áp dụng (`applied`,
    `pending_apply`, `failed`) cùng `config_revision` và kiểm tra điều kiện ràng buộc.
"""
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from backend.core.config_manager import (
    CONFIG_GROUPS_METADATA,
    REBUILD_RETRIEVER_KEYS,
    config_manager,
    sanitize_for_audit,
)
from backend.core.exceptions import ConfigurationApplyError
from backend.core.model_catalog import (
    DEFAULT_OLLAMA_MODEL,
    build_allowed_models_payload,
    is_allowed_model,
    is_model_installed,
)
from backend.core.runtime_config_loader import apply_runtime_config
from backend.core.security_auth import require_admin
from backend.database.migrations import (
    DEFAULT_SYSTEM_CONFIGS,
    get_pending_model_migration_notice,
    mark_default_model_migration_superseded,
)
from backend.database.repositories import admin_repository
from backend.schemas.admin_schemas import (
    AdminConfigUpdateRequest,
    PromptCreateRequest,
    StarterPromptsReplaceRequest,
)
from backend.services.rag_engine_adapter import engine_adapter
from rag_engine.dialogue_planner import PLANNER as DEFAULT_PLANNER_PROMPT
from rag_engine.rag_pipeline import LOCAL_SYSTEM_PROMPT as DEFAULT_SYSTEM_PROMPT

router = APIRouter(prefix="/api/v1/admin", tags=["admin-config"])


def _apply_after_mutation(raw_keys: set[str], *, new_concurrency: int | None = None) -> Dict[str, Any]:
    """Tăng revision cấu hình và áp dụng an toàn nếu scheduler rảnh hoặc đánh dấu chờ áp dụng."""
    rebuild_needed = bool(REBUILD_RETRIEVER_KEYS.intersection(raw_keys))
    new_rev = config_manager.bump_revision(bump_reload_nonce=rebuild_needed)
    busy = engine_adapter.scheduler.has_inflight_or_queued()
    capacity_status = (
        engine_adapter.update_concurrency(new_concurrency)
        if new_concurrency is not None
        else "applied"
    )
    if not busy:
        apply_runtime_config()
        apply_status = "applied"
    else:
        apply_status = "pending_apply"
    return {
        "apply_status": apply_status,
        "config_revision": new_rev,
        "reload_required": rebuild_needed,
        "capacity_status": capacity_status,
    }


@router.get("/config")
def get_admin_config(_: Dict[str, Any] = Depends(require_admin)):
    """Lấy toàn bộ cấu hình hiện hành, danh mục 2 model hợp lệ, câu hỏi chủ đề và Prompt mặc định."""
    cfg = admin_repository.get_all_configs()
    mock_mode = bool(cfg.get("mock_mode", False))
    active_model = str(cfg.get("model") or DEFAULT_OLLAMA_MODEL)
    ollama_info = (
        {"available": None, "models": []}
        if mock_mode
        else engine_adapter.check_ollama(str(cfg.get("ollama_url", "http://127.0.0.1:11434")))
    )
    allowed_models = build_allowed_models_payload(
        installed_models=ollama_info.get("models"),
        active_model=active_model,
        ollama_available=ollama_info.get("available"),
        mock_mode=mock_mode,
    )
    return {
        "config": cfg,
        "config_groups": CONFIG_GROUPS_METADATA,
        "config_revision": config_manager.revision,
        "default_model": DEFAULT_OLLAMA_MODEL,
        "allowed_models": allowed_models,
        "pending_model_migration": get_pending_model_migration_notice(cfg, ollama_info),
        "starter_prompts": admin_repository.list_starter_prompts(),
        "active_prompts": admin_repository.get_active_prompts(),
        "defaults": {
            "system_prompt": DEFAULT_SYSTEM_PROMPT,
            "planner_prompt": DEFAULT_PLANNER_PROMPT,
        },
    }


@router.put("/config")
def update_admin_config(
    payload: AdminConfigUpdateRequest,
    request: Request,
    admin_user: Dict[str, Any] = Depends(require_admin),
):
    """Lưu cấu hình mới, kiểm tra allowlist & `/api/tags`, áp dụng theo ranh giới job và ghi Audit Log."""
    raw = payload.model_dump(exclude_none=True)
    current = admin_repository.get_all_configs()
    if raw.get("allow_google_login") is True:
        raise HTTPException(400, "Google Login chưa có xác thực chính thức; không thể bật.")

    if "model" in raw and not is_allowed_model(raw["model"]):
        raise HTTPException(
            status_code=400,
            detail=f"Model '{raw['model']}' không nằm trong danh sách 2 model được phép.",
        )

    effective_mock_mode = bool(raw.get("mock_mode", current.get("mock_mode", False)))
    effective_model = str(raw.get("model", current.get("model", DEFAULT_OLLAMA_MODEL))).strip()
    effective_ollama_url = str(raw.get("ollama_url", current.get("ollama_url", "http://127.0.0.1:11434"))).rstrip("/")

    if not effective_mock_mode and (
        "model" in raw
        or ("mock_mode" in raw and not effective_mock_mode and bool(current.get("mock_mode", False)))
        or "ollama_url" in raw
    ):
        if not is_allowed_model(effective_model):
            raise HTTPException(
                status_code=400,
                detail=f"Model '{effective_model}' không hợp lệ. Vui lòng chọn một trong 2 model chính thức.",
            )
        ollama_info = engine_adapter.check_ollama(effective_ollama_url)
        if not ollama_info.get("available"):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Không thể kết nối tới Ollama ({effective_ollama_url}) để xác nhận model '{effective_model}'. "
                    f"Vui lòng bật dịch vụ Ollama và kiểm tra lệnh: ollama pull {effective_model}"
                ),
            )
        if not is_model_installed(effective_model, ollama_info.get("models", [])):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Model '{effective_model}' chưa được cài trên Ollama nên chưa thể kích hoạt. "
                    f"Hãy chạy trên máy chủ: ollama pull {effective_model}"
                ),
            )
    else:
        ollama_info = {"available": None, "models": []}

    eff_predict = int(raw.get("num_predict", current.get("num_predict", 1500)))
    eff_predict_max = int(raw.get("num_predict_max", current.get("num_predict_max", 2400)))
    if eff_predict_max < eff_predict:
        raise HTTPException(
            status_code=400,
            detail=f"num_predict_max ({eff_predict_max}) phải lớn hơn hoặc bằng num_predict ({eff_predict}).",
        )

    updated = admin_repository.update_configs(raw, admin_id=admin_user["id"])
    if "model" in raw:
        mark_default_model_migration_superseded(effective_model)

    apply_meta = _apply_after_mutation(
        set(raw.keys()),
        new_concurrency=int(updated.get("max_concurrency", 1)) if "max_concurrency" in raw else None,
    )

    audit_diff = sanitize_for_audit({**raw, "config_revision": apply_meta["config_revision"], "apply_status": apply_meta["apply_status"]})
    admin_repository.log_admin_action(
        admin_user["id"],
        "update_config",
        "system_configs",
        ",".join(sorted(raw.keys())),
        audit_diff,
        request.client.host if request.client else "",
    )
    allowed_models = build_allowed_models_payload(
        installed_models=ollama_info.get("models"),
        active_model=str(updated.get("model") or DEFAULT_OLLAMA_MODEL),
        ollama_available=ollama_info.get("available"),
        mock_mode=bool(updated.get("mock_mode", False)),
    )
    return {
        "config": updated,
        "default_model": DEFAULT_OLLAMA_MODEL,
        "allowed_models": allowed_models,
        "effective_values": {k: updated.get(k) for k in raw},
        **apply_meta,
    }


@router.post("/config/reset-retrieval")
def reset_retrieval_defaults(
    request: Request,
    admin_user: Dict[str, Any] = Depends(require_admin),
):
    """Khôi phục 10 tham số Hybrid Retrieval v1.0 về giá trị chuẩn benchmark."""
    defaults = {
        item["key"]: item["value"]
        for item in DEFAULT_SYSTEM_CONFIGS
        if item["group"] == "retrieval_7521"
    }
    updated = admin_repository.update_configs(defaults, admin_id=admin_user["id"])
    apply_meta = _apply_after_mutation(set(defaults.keys()))

    admin_repository.log_admin_action(
        admin_user["id"],
        "reset_retrieval_defaults",
        "system_configs",
        "retrieval_7521",
        sanitize_for_audit({**defaults, **apply_meta}),
        request.client.host if request.client else "",
    )
    return {"config": updated, "effective_values": defaults, **apply_meta}


@router.post("/config/reset-llm")
def reset_llm_defaults(
    request: Request,
    admin_user: Dict[str, Any] = Depends(require_admin),
):
    """
    Khôi phục toàn bộ thông số Model & Môi trường thực thi LLM về giá trị chuẩn ban đầu
    (giữ nguyên trạng thái `mock_mode` hiện tại để tránh làm gián đoạn môi trường đang chạy).
    """
    current = admin_repository.get_all_configs()
    mock_mode = bool(current.get("mock_mode", False))
    defaults: Dict[str, Any] = {
        "model": DEFAULT_OLLAMA_MODEL,
        "ollama_url": "http://127.0.0.1:11434",
        "retrieval_mode": "hybrid",
        "max_concurrency": 1,
        "num_ctx": 8192,
        "num_predict": 1500,
        "num_predict_max": 2400,
        "max_context_chars": 10000,
        "embed_device": "cpu",
        "rerank_device": "cuda",
        "temperature_rag": 0.0,
        "temperature_social": 0.2,
        "presence_penalty": 0.0,
        "keep_alive": "10m",
        "output_repair": True,
        "history_turns": 5,
    }

    if not mock_mode:
        ollama_info = engine_adapter.check_ollama(defaults["ollama_url"])
        if not ollama_info.get("available"):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Không thể kết nối tới Ollama ({defaults['ollama_url']}) để xác nhận model mặc định "
                    f"'{DEFAULT_OLLAMA_MODEL}'. Vui lòng bật Ollama hoặc giữ chế độ Mock Mode."
                ),
            )
        if not is_model_installed(DEFAULT_OLLAMA_MODEL, ollama_info.get("models", [])):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Model mặc định '{DEFAULT_OLLAMA_MODEL}' chưa được cài trên Ollama. "
                    f"Hãy chạy trên máy chủ: ollama pull {DEFAULT_OLLAMA_MODEL}"
                ),
            )
    else:
        ollama_info = {"available": None, "models": []}

    updated = admin_repository.update_configs(defaults, admin_id=admin_user["id"])
    mark_default_model_migration_superseded(DEFAULT_OLLAMA_MODEL)
    apply_meta = _apply_after_mutation(set(defaults.keys()), new_concurrency=1)

    admin_repository.log_admin_action(
        admin_user["id"],
        "reset_llm_defaults",
        "system_configs",
        "llm_runtime",
        sanitize_for_audit({**defaults, **apply_meta}),
        request.client.host if request.client else "",
    )
    allowed_models = build_allowed_models_payload(
        installed_models=ollama_info.get("models"),
        active_model=DEFAULT_OLLAMA_MODEL,
        ollama_available=ollama_info.get("available"),
        mock_mode=mock_mode,
    )
    return {
        "config": updated,
        "default_model": DEFAULT_OLLAMA_MODEL,
        "allowed_models": allowed_models,
        "effective_values": defaults,
        **apply_meta,
    }


@router.post("/reload-retriever")
def reload_retriever(request: Request, admin_user: Dict[str, Any] = Depends(require_admin)):
    """
    Nạp lại chỉ mục HybridRetriever trong maintenance boundary;
    nếu nạp thất bại sẽ tự rollback về phiên bản Retriever an toàn trước đó.
    """
    try:
        res = engine_adapter.reload_retriever(verify_reload=True)
    except ConfigurationApplyError as exc:
        admin_repository.log_admin_action(
            admin_user["id"],
            "reload_retriever_failed",
            "rag_engine",
            "HybridRetriever",
            {"error": str(exc)},
            request.client.host if request.client else "",
        )
        raise HTTPException(
            status_code=500,
            detail={"message": str(exc), "apply_status": "failed"},
        )

    admin_repository.log_admin_action(
        admin_user["id"],
        "reload_retriever",
        "rag_engine",
        "HybridRetriever",
        res,
        request.client.host if request.client else "",
    )
    return {
        "ok": True,
        **res,
        "message": "Đã nạp lại chỉ mục Hybrid Retrieval v1.0 an toàn.",
    }


# ---------- Prompt Versioning & Rollback ----------

@router.get("/prompts")
def list_prompts(
    prompt_key: str = Query(default=""),
    _: Dict[str, Any] = Depends(require_admin),
):
    """Liệt kê lịch sử các phiên bản Prompt để theo dõi và Rollback."""
    return {"prompts": admin_repository.list_prompt_versions(prompt_key or None)}


@router.post("/prompts")
def create_prompt_version(
    payload: PromptCreateRequest,
    request: Request,
    admin_user: Dict[str, Any] = Depends(require_admin),
):
    """Lưu một phiên bản Prompt mới và áp dụng theo ranh giới job an toàn."""
    try:
        created = admin_repository.create_and_activate_prompt(
            payload.prompt_key,
            payload.content,
            payload.change_note,
            admin_user["id"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    apply_meta = _apply_after_mutation(set())
    admin_repository.log_admin_action(
        admin_user["id"],
        "edit_prompt",
        "prompt_templates",
        f"{payload.prompt_key}:v{created['version_no']}",
        {"change_note": created["change_note"], **apply_meta},
        request.client.host if request.client else "",
    )
    return {"prompt": created, **apply_meta}


@router.post("/prompts/{prompt_id}/activate")
def rollback_prompt_version(
    prompt_id: int,
    request: Request,
    admin_user: Dict[str, Any] = Depends(require_admin),
):
    """Khôi phục (Rollback) một phiên bản Prompt cũ thành bản đang sử dụng."""
    try:
        activated = admin_repository.activate_prompt_version(prompt_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    apply_meta = _apply_after_mutation(set())
    admin_repository.log_admin_action(
        admin_user["id"],
        "activate_prompt",
        "prompt_templates",
        f"{activated['prompt_key']}:v{activated['version_no']}",
        {"prompt_id": prompt_id, **apply_meta},
        request.client.host if request.client else "",
    )
    return {"prompt": activated, **apply_meta}


@router.post("/prompts/reset")
def reset_prompts_default(request: Request, admin_user: Dict[str, Any] = Depends(require_admin)):
    """Tạo phiên bản mới khôi phục nguyên bản System Prompt & Planner Prompt chuẩn v1.0-stable."""
    p1 = admin_repository.create_and_activate_prompt(
        "rag_system_prompt",
        DEFAULT_SYSTEM_PROMPT,
        "Khôi phục nguyên bản chuẩn v1.0-stable",
        admin_user["id"],
    )
    p2 = admin_repository.create_and_activate_prompt(
        "dialogue_planner",
        DEFAULT_PLANNER_PROMPT,
        "Khôi phục nguyên bản chuẩn v1.0-stable",
        admin_user["id"],
    )
    apply_meta = _apply_after_mutation(set())
    admin_repository.log_admin_action(
        admin_user["id"],
        "reset_prompts",
        "prompt_templates",
        "all",
        apply_meta,
        request.client.host if request.client else "",
    )
    return {"rag_system_prompt": p1, "dialogue_planner": p2, **apply_meta}


# ---------- Starter Prompts (Câu hỏi chủ đề) ----------

@router.put("/starter-prompts")
def replace_starters(
    payload: StarterPromptsReplaceRequest,
    request: Request,
    admin_user: Dict[str, Any] = Depends(require_admin),
):
    """Lưu danh sách câu hỏi chủ đề khởi đầu hiển thị trên màn hình chào."""
    saved = admin_repository.replace_starter_prompts([item.model_dump() for item in payload.items])
    admin_repository.log_admin_action(
        admin_user["id"],
        "update_starter_prompts",
        "starter_prompts",
        str(len(saved)),
        {},
        request.client.host if request.client else "",
    )
    return {"starter_prompts": saved}


@router.post("/starter-prompts/reset")
def reset_starters(request: Request, admin_user: Dict[str, Any] = Depends(require_admin)):
    """Khôi phục 6 câu hỏi chủ đề mặc định."""
    saved = admin_repository.reset_starter_prompts_default()
    admin_repository.log_admin_action(
        admin_user["id"],
        "reset_starter_prompts",
        "starter_prompts",
        "default",
        {},
        request.client.host if request.client else "",
    )
    return {"starter_prompts": saved}
