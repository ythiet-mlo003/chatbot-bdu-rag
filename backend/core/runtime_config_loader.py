"""
Tệp: backend/core/runtime_config_loader.py
Phân hệ: Hạ tầng Backend
Mục đích:
    Đồng bộ cấu hình nóng từ bảng `system_configs` và `prompt_templates` (bản active)
    vào biến môi trường (`BDU_*`, 10 biến `BDU_R7521_*`) và vào trực tiếp các biến module
    của `rag_engine` thông qua `RuntimeConfigSnapshot` của `ConfigManager`.
"""
from typing import Any, Dict

from backend.core.config_manager import RuntimeConfigSnapshot, config_manager


def apply_runtime_config(cfg: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """
    Nạp cấu hình hiện hành từ CSDL thông qua `ConfigManager.build_snapshot` và áp dụng vào tiến trình.
    """
    snapshot = config_manager.build_snapshot(cfg=cfg)
    config_manager.apply_snapshot_to_process(snapshot)
    return dict(snapshot.values)


def get_runtime_snapshot(cfg: Dict[str, Any] | None = None) -> RuntimeConfigSnapshot:
    """Trả về bản chụp bất biến hiện hành cho tác vụ đang thực thi."""
    return config_manager.build_snapshot(cfg=cfg)
